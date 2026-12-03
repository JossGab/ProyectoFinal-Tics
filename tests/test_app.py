import os
from datetime import date, timedelta
import pytest

from app import create_app
from config import Config
from db import get_db


@pytest.fixture()
def test_app(tmp_path):
    db_file = tmp_path / "test_gimnasio.db"

    class TestConfig(Config):
        TESTING = True
        SECRET_KEY = "test-secret-key"
        DB_ENGINE = "sqlite"
        SQLITE_PATH = str(db_file)

    app = create_app(config_obj=TestConfig, seed_db=True)
    app.test_config = TestConfig
    return app


def _login(client, correo, password):
    return client.post(
        "/login",
        data={"correo": correo, "password": password},
        follow_redirects=False,
    )


def test_login_and_role_permissions(test_app):
    client = test_app.test_client()

    # Acceso anónimo redirige a /login
    r = client.get("/checkin")
    assert r.status_code == 302

    # Login RECEPCION
    r_login = _login(client, "recepcion@imperium.pe", "Recepcion123!")
    assert r_login.status_code == 302
    assert "/checkin" in r_login.headers["Location"]

    # RECEPCION no puede acceder a /usuarios ni crear planes ni exportar CSV
    assert client.get("/usuarios").status_code == 302
    assert client.post("/api/planes", json={"nombre_plan": "Test", "duracion_dias": 10, "precio": 50}).status_code == 403
    assert client.get("/api/reportes/pagos.csv").status_code == 403

    # Login ADMIN sí puede acceder
    client.get("/logout")
    r_admin = _login(client, "admin@imperium.pe", "Admin123!")
    assert r_admin.status_code == 302
    assert "/dashboard" in r_admin.headers["Location"]
    assert client.get("/usuarios").status_code == 200
    assert client.get("/api/reportes/pagos.csv").status_code == 200


def test_checkin_active_expired_sync_frozen_and_unknown(test_app):
    client = test_app.test_client()
    _login(client, "recepcion@imperium.pe", "Recepcion123!")

    # 1. Socio vigente (Mateo - 71234561)
    r_ok = client.post("/api/checkin", json={"dni": "71234561"})
    assert r_ok.status_code == 200
    d_ok = r_ok.get_json()
    assert d_ok["resultado"]["acceso_permitido"] is True

    # 2. Socio vencido aún marcado VIGENTE en seed (Diego - 73456783) -> debe sincronizar a VENCIDA y denegar
    r_exp = client.post("/api/checkin", json={"dni": "73456783"})
    assert r_exp.status_code == 200
    d_exp = r_exp.get_json()
    assert d_exp["resultado"]["acceso_permitido"] is False
    assert "vencida" in d_exp["resultado"]["motivo"].lower()

    with get_db(test_app.test_config) as db:
        sub = db.query_one(
            """
            SELECT s.estado_vigencia
            FROM suscripciones s
            JOIN socios so ON so.id_socio = s.id_socio
            WHERE so.dni = '73456783'
            """
        )
        assert sub["estado_vigencia"] == "VENCIDA"

    # 3. Socio congelado (Andrea - 76789016)
    r_frz = client.post("/api/checkin", json={"dni": "76789016"})
    assert r_frz.status_code == 200
    assert r_frz.get_json()["resultado"]["acceso_permitido"] is False

    # 4. DNI inexistente
    r_unk = client.post("/api/checkin", json={"dni": "99999999"})
    assert r_unk.status_code == 200
    assert r_unk.get_json()["resultado"]["encontrado"] is False
    assert r_unk.get_json()["resultado"]["acceso_permitido"] is False

    # 5. DNI formato inválido
    r_bad = client.post("/api/checkin", json={"dni": "123"})
    assert r_bad.status_code == 400


def test_subscription_payment_validations_and_freeze_extension(test_app):
    client = test_app.test_client()
    _login(client, "recepcion@imperium.pe", "Recepcion123!")

    # Crear socio nuevo
    r_socio = client.post(
        "/api/socios",
        json={
            "dni": "70112233",
            "nombres": "Bruno",
            "apellidos": "Quispe Flores",
            "telefono": "999111222",
        },
    )
    assert r_socio.status_code == 201
    id_socio = r_socio.get_json()["id_socio"]

    # Yape sin numero_operacion debe fallar
    r_fail = client.post(
        "/api/suscripciones",
        json={
            "id_socio": id_socio,
            "id_plan": 1,
            "metodo_pago": "YAPE",
            "numero_operacion": "",
        },
    )
    assert r_fail.status_code == 400

    # Efectivo sin numero_operacion debe funcionar y calcular fecha_fin (+30 días)
    hoy = date.today()
    r_ok = client.post(
        "/api/suscripciones",
        json={
            "id_socio": id_socio,
            "id_plan": 1,
            "fecha_inicio": hoy.isoformat(),
            "metodo_pago": "EFECTIVO",
        },
    )
    assert r_ok.status_code == 201
    res = r_ok.get_json()["resultado"]
    assert res["fecha_fin"] == (hoy + timedelta(days=30)).isoformat()

    # Congelar y descongelar
    sub_id = res["id_suscripcion"]
    r_freeze = client.post(f"/api/suscripciones/{sub_id}/toggle-freeze")
    assert r_freeze.status_code == 200
    assert r_freeze.get_json()["resultado"]["estado_vigencia"] == "CONGELADA"

    r_unfreeze = client.post(f"/api/suscripciones/{sub_id}/toggle-freeze")
    assert r_unfreeze.status_code == 200
    assert r_unfreeze.get_json()["resultado"]["estado_vigencia"] == "VIGENTE"


def test_soft_delete_user_prevents_login(test_app):
    client = test_app.test_client()
    _login(client, "admin@imperium.pe", "Admin123!")

    # Desactivar recepcionista (id 2)
    r_toggle = client.post("/api/usuarios/2/toggle-activo")
    assert r_toggle.status_code == 200
    assert r_toggle.get_json()["activo"] is False

    client.get("/logout")
    r_login = _login(client, "recepcion@imperium.pe", "Recepcion123!")
    assert r_login.status_code == 200  # Se queda en /login con error
    assert b"incorrectos" in r_login.data


def test_dashboard_metrics_endpoint(test_app):
    client = test_app.test_client()
    _login(client, "admin@imperium.pe", "Admin123!")
    # Registrar un pago hoy para que ingresos_mes > 0 incluso el día 1 del mes
    client.post(
        "/api/suscripciones",
        json={"id_socio": 1, "id_plan": 1, "metodo_pago": "EFECTIVO"},
    )
    r = client.get("/api/reportes/dashboard")
    assert r.status_code == 200
    metrics = r.get_json()["metrics"]
    assert metrics["kpis"]["ingresos_mes"] > 0
    assert len(metrics["horas_punta"]) == 17  # 06:00 a 22:00


def test_phone_nine_digits_and_socio_update(test_app):
    client = test_app.test_client()
    _login(client, "recepcion@imperium.pe", "Recepcion123!")

    # Teléfono con más de 9 dígitos debe rechazarse
    r_bad = client.post(
        "/api/socios",
        json={
            "dni": "70998877",
            "nombres": "Elena",
            "apellidos": "Torres",
            "telefono": "9876543210",
        },
    )
    assert r_bad.status_code == 400
    assert "9 dígitos" in r_bad.get_json()["error"]

    # Teléfono de 9 dígitos funciona al crear y editar
    r_ok = client.post(
        "/api/socios",
        json={
            "dni": "70998877",
            "nombres": "Elena",
            "apellidos": "Torres",
            "telefono": "987654321",
        },
    )
    assert r_ok.status_code == 201
    sid = r_ok.get_json()["id_socio"]

    r_put = client.put(
        f"/api/socios/{sid}",
        json={
            "dni": "70998877",
            "nombres": "Elena",
            "apellidos": "Torres Vega",
            "telefono": "912345678",
            "estado": "ACTIVO",
        },
    )
    assert r_put.status_code == 200


def test_stale_session_user_returns_401_instead_of_fk_500(test_app):
    client = test_app.test_client()
    with client.session_transaction() as sess:
        sess["user"] = {
            "id_usuario": 9999,
            "nombre_completo": "Fantasma",
            "correo": "ghost@imperium.pe",
            "rol": "ADMIN",
        }
    r = client.post(
        "/api/suscripciones",
        json={"id_socio": 1, "id_plan": 1, "metodo_pago": "EFECTIVO"},
    )
    assert r.status_code == 401
    assert r.get_json()["ok"] is False


def test_create_socio_with_initial_plan_yape(test_app):
    client = test_app.test_client()
    _login(client, "recepcion@imperium.pe", "Recepcion123!")

    r = client.post(
        "/api/socios",
        json={
            "dni": "70665544",
            "nombres": "Marco",
            "apellidos": "Salazar",
            "telefono": "988776655",
            "estado": "ACTIVO",
            "id_plan": 1,
            "metodo_pago": "YAPE",
            "numero_operacion": "YAP-445566",
        },
    )
    assert r.status_code == 201
    data = r.get_json()
    assert data["ok"] is True
    assert data["suscripcion"]["metodo_pago"] == "YAPE"


def test_delete_users_roles_and_preserves_payments(test_app):
    client = test_app.test_client()
    _login(client, "admin@imperium.pe", "Admin123!")

    # Admin General (id 1) crea otro ADMIN (id 3)
    r_new_admin = client.post(
        "/api/usuarios",
        json={
            "nombre_completo": "Segundo Admin",
            "correo": "admin2@imperium.pe",
            "rol": "ADMIN",
            "password": "Password123!",
        },
    )
    assert r_new_admin.status_code == 201
    id_admin2 = r_new_admin.get_json()["id_usuario"]

    # Admin secundario NO puede eliminar al Admin General ni a otro ADMIN
    client.get("/logout")
    _login(client, "admin2@imperium.pe", "Password123!")
    r_denied = client.delete("/api/usuarios/1")
    assert r_denied.status_code == 400

    # Admin General SÍ puede eliminar al usuario de RECEPCION (id 2, que tiene pagos) y al otro ADMIN (id 3)
    client.get("/logout")
    _login(client, "admin@imperium.pe", "Admin123!")

    r_del_recep = client.delete("/api/usuarios/2")
    assert r_del_recep.status_code == 200

    r_del_admin2 = client.delete(f"/api/usuarios/{id_admin2}")
    assert r_del_admin2.status_code == 200

    # Los pagos registrados por recepción siguen visibles en /pagos y CSV
    assert client.get("/pagos").status_code == 200
    assert b"Usuario eliminado" in client.get("/pagos").data
    assert client.get("/api/reportes/pagos.csv").status_code == 200

    # No puede eliminarse a sí mismo
    assert client.delete("/api/usuarios/1").status_code == 400


def test_delete_socio_cascades_cleanly_for_admin_only(test_app):
    client = test_app.test_client()

    # Recepción NO puede eliminar socios
    _login(client, "recepcion@imperium.pe", "Recepcion123!")
    assert client.delete("/api/socios/1").status_code == 403

    # Admin sí puede eliminar un socio con suscripciones, pagos y asistencias
    client.get("/logout")
    _login(client, "admin@imperium.pe", "Admin123!")
    r_del = client.delete("/api/socios/1")
    assert r_del.status_code == 200
    assert client.get("/api/socios/1").status_code == 404


def test_kiosco_public_checkin_dedup_and_dashboard_live_count(test_app):
    client = test_app.test_client()

    # Pantalla pública de kiosco accesible sin login
    assert client.get("/kiosco").status_code == 200

    # Verificar conteo inicial en dashboard (con admin)
    _login(client, "admin@imperium.pe", "Admin123!")
    antes = client.get("/api/reportes/dashboard").get_json()["metrics"]["kpis"]["asistencias_hoy_permitidas"]
    client.get("/logout")

    # Socio Camila (74567894) o Mateo (71234561) marca en el kiosco sin sesión
    # Usamos un DNI nuevo con suscripción para no chocar con seed de hoy
    _login(client, "admin@imperium.pe", "Admin123!")
    r_s = client.post(
        "/api/socios",
        json={
            "dni": "70778899",
            "nombres": "Luciana",
            "apellidos": "Mendoza",
            "telefono": "987112233",
            "id_plan": 1,
            "metodo_pago": "EFECTIVO",
        },
    )
    assert r_s.status_code == 201
    client.get("/logout")

    r_k1 = client.post("/api/kiosco/checkin", json={"dni": "70778899"})
    assert r_k1.status_code == 200
    res1 = r_k1.get_json()["resultado"]
    assert res1["acceso_permitido"] is True
    assert res1["duplicado_reciente"] is False
    assert "telefono" not in res1

    # Segundo intento inmediato (< 2 min) no duplica asistencia
    r_k2 = client.post("/api/kiosco/checkin", json={"dni": "70778899"})
    assert r_k2.status_code == 200
    res2 = r_k2.get_json()["resultado"]
    assert res2["acceso_permitido"] is True
    assert res2["duplicado_reciente"] is True

    # Dashboard refleja exactamente +1 asistencia hoy
    _login(client, "admin@imperium.pe", "Admin123!")
    despues = client.get("/api/reportes/dashboard").get_json()["metrics"]["kpis"]["asistencias_hoy_permitidas"]
    assert despues == antes + 1


def test_ticket_imprimible_y_vencidos_recientes(test_app):
    client = test_app.test_client()
    _login(client, "recepcion@imperium.pe", "Recepcion123!")

    r_ticket = client.get("/pagos/1/ticket")
    assert r_ticket.status_code == 200
    assert b"COMPROBANTE INTERNO DE PAGO" in r_ticket.data

    r_dash = client.get("/api/reportes/dashboard")
    assert r_dash.status_code == 200
    assert "socios_vencidos_recientes" in r_dash.get_json()["metrics"]


def test_socios_vigencia_filters(test_app):
    client = test_app.test_client()
    _login(client, "recepcion@imperium.pe", "Recepcion123!")

    for vf in ("VIGENTE", "POR_VENCER", "VENCIDA", "CONGELADA", "SIN_PLAN"):
        r_page = client.get(f"/socios?vigencia={vf}")
        assert r_page.status_code == 200
        r_api = client.get(f"/api/socios?vigencia={vf}")
        assert r_api.status_code == 200
        assert r_api.get_json()["ok"] is True
