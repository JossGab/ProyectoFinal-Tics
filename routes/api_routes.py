import csv
import io
from datetime import date
from flask import Blueprint, Response, jsonify, request, session

from db import get_db
from services.auth_service import hash_password, login_required, roles_required
from services.gym_service import (
    create_socio,
    create_subscription_and_payment,
    delete_socio,
    delete_usuario,
    get_dashboard_metrics,
    list_recent_checkins,
    list_socios_with_status,
    perform_checkin,
    toggle_freeze_subscription,
    update_socio,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/kiosco/checkin", methods=["POST"])
def api_kiosco_checkin():
    """Endpoint público para la tablet/PC de puerta: solo devuelve datos mínimos de acceso."""
    data = request.get_json(silent=True) or {}
    dni = data.get("dni", "")
    try:
        with get_db() as db:
            res = perform_checkin(db, dni=dni, usuario_id=None)
        sub = res.get("suscripcion") or {}
        return jsonify(
            {
                "ok": True,
                "resultado": {
                    "encontrado": res.get("encontrado", False),
                    "acceso_permitido": res.get("acceso_permitido", False),
                    "duplicado_reciente": res.get("duplicado_reciente", False),
                    "nombre_completo": res.get("nombre_completo"),
                    "nombre_plan": sub.get("nombre_plan"),
                    "fecha_fin": sub.get("fecha_fin"),
                    "dias_restantes": res.get("dias_restantes"),
                    "alerta_por_vencer": res.get("alerta_por_vencer", False),
                    "motivo": res.get("motivo"),
                    "fecha_hora": res.get("fecha_hora"),
                },
            }
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/checkin", methods=["POST"])
@login_required
def api_checkin():
    data = request.get_json(silent=True) or {}
    dni = data.get("dni", "")
    usuario_id = session["user"]["id_usuario"]
    try:
        with get_db() as db:
            result = perform_checkin(db, dni=dni, usuario_id=usuario_id)
            recientes = list_recent_checkins(db, limit=15)
        return jsonify({"ok": True, "resultado": result, "recientes": recientes})
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/socios", methods=["GET", "POST"])
@login_required
def api_socios():
    if request.method == "GET":
        q = request.args.get("q", "")
        estado = request.args.get("estado", "")
        vigencia = request.args.get("vigencia", "")
        with get_db() as db:
            rows = list_socios_with_status(
                db, search=q, estado_filter=estado, vigencia_filter=vigencia
            )
        return jsonify({"ok": True, "socios": rows})

    data = request.get_json(silent=True) or {}
    try:
        with get_db() as db:
            socio_id = create_socio(db, data)
            # Opcional: si se envía id_plan y metodo_pago en el alta, crear suscripción y pago
            if data.get("id_plan"):
                sub_info = create_subscription_and_payment(
                    db=db,
                    id_socio=socio_id,
                    id_plan=int(data["id_plan"]),
                    fecha_inicio_str=data.get("fecha_inicio"),
                    metodo_pago=data.get("metodo_pago", "EFECTIVO"),
                    numero_operacion=data.get("numero_operacion"),
                    id_usuario=session["user"]["id_usuario"],
                )
            else:
                sub_info = None
        return jsonify({"ok": True, "id_socio": socio_id, "suscripcion": sub_info}), 201
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/socios/<int:id_socio>", methods=["GET", "PUT", "DELETE"])
@login_required
def api_socio_detail(id_socio: int):
    if request.method == "DELETE":
        if session["user"]["rol"] != "ADMIN":
            return jsonify({"ok": False, "error": "Solo un administrador puede eliminar socios."}), 403
        try:
            with get_db() as db:
                delete_socio(db, id_socio)
            return jsonify({"ok": True})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404

    if request.method == "GET":
        with get_db() as db:
            socio = db.query_one("SELECT * FROM socios WHERE id_socio = ?", (id_socio,))
            if not socio:
                return jsonify({"ok": False, "error": "Socio no encontrado."}), 404
            suscripciones = db.query_all(
                """
                SELECT s.*, p.nombre_plan, p.duracion_dias, p.precio
                FROM suscripciones s
                JOIN planes_membresia p ON p.id_plan = s.id_plan
                WHERE s.id_socio = ?
                ORDER BY s.id_suscripcion DESC
                """,
                (id_socio,),
            )
            pagos = db.query_all(
                """
                SELECT pg.*, pl.nombre_plan, COALESCE(u.nombre_completo, 'Usuario eliminado') AS cajero
                FROM pagos pg
                JOIN suscripciones sub ON sub.id_suscripcion = pg.id_suscripcion
                JOIN planes_membresia pl ON pl.id_plan = sub.id_plan
                LEFT JOIN usuarios u ON u.id_usuario = pg.id_usuario
                WHERE sub.id_socio = ?
                ORDER BY pg.fecha_pago DESC
                """,
                (id_socio,),
            )
            asistencias = db.query_all(
                """
                SELECT * FROM asistencias
                WHERE id_socio = ?
                ORDER BY fecha_hora_ingreso DESC
                LIMIT 20
                """,
                (id_socio,),
            )
        return jsonify(
            {
                "ok": True,
                "socio": socio,
                "suscripciones": suscripciones,
                "pagos": pagos,
                "asistencias": asistencias,
            }
        )

    data = request.get_json(silent=True) or {}
    try:
        with get_db() as db:
            update_socio(db, id_socio, data)
        return jsonify({"ok": True})
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/suscripciones", methods=["POST"])
@login_required
def api_create_subscription():
    data = request.get_json(silent=True) or {}
    try:
        id_socio = int(data.get("id_socio", 0))
        id_plan = int(data.get("id_plan", 0))
        monto_override = data.get("monto")
        monto_val = float(monto_override) if monto_override not in (None, "") else None
        with get_db() as db:
            res = create_subscription_and_payment(
                db=db,
                id_socio=id_socio,
                id_plan=id_plan,
                fecha_inicio_str=data.get("fecha_inicio"),
                metodo_pago=data.get("metodo_pago", "EFECTIVO"),
                numero_operacion=data.get("numero_operacion"),
                id_usuario=session["user"]["id_usuario"],
                monto_override=monto_val,
            )
        return jsonify({"ok": True, "resultado": res}), 201
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/suscripciones/<int:id_suscripcion>/toggle-freeze", methods=["POST"])
@login_required
def api_toggle_freeze(id_suscripcion: int):
    try:
        with get_db() as db:
            res = toggle_freeze_subscription(db, id_suscripcion)
        return jsonify({"ok": True, "resultado": res})
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/planes", methods=["GET", "POST"])
@login_required
def api_planes():
    if request.method == "GET":
        with get_db() as db:
            rows = db.query_all("SELECT * FROM planes_membresia ORDER BY activo DESC, precio ASC")
        return jsonify({"ok": True, "planes": rows})

    if session["user"]["rol"] != "ADMIN":
        return jsonify({"ok": False, "error": "Solo el administrador puede crear planes."}), 403

    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre_plan") or "").strip()
    descripcion = (data.get("descripcion") or "").strip() or None
    try:
        duracion = int(data.get("duracion_dias", 0))
        precio = float(data.get("precio", -1))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Duración y precio deben ser numéricos."}), 400

    if not nombre or duracion <= 0 or precio < 0:
        return jsonify({"ok": False, "error": "Nombre, duración (>0) y precio (>=0) son obligatorios."}), 400

    with get_db() as db:
        pid = db.execute(
            """
            INSERT INTO planes_membresia (nombre_plan, duracion_dias, precio, descripcion, activo)
            VALUES (?, ?, ?, ?, 1)
            """,
            (nombre, duracion, precio, descripcion),
        )
    return jsonify({"ok": True, "id_plan": pid}), 201


@api_bp.route("/planes/<int:id_plan>", methods=["PUT"])
@roles_required("ADMIN")
def api_update_plan(id_plan: int):
    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre_plan") or "").strip()
    descripcion = (data.get("descripcion") or "").strip() or None
    activo = 1 if data.get("activo", True) else 0
    try:
        duracion = int(data.get("duracion_dias", 0))
        precio = float(data.get("precio", -1))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Duración y precio inválidos."}), 400

    if not nombre or duracion <= 0 or precio < 0:
        return jsonify({"ok": False, "error": "Datos del plan inválidos."}), 400

    with get_db() as db:
        plan = db.query_one("SELECT id_plan FROM planes_membresia WHERE id_plan = ?", (id_plan,))
        if not plan:
            return jsonify({"ok": False, "error": "Plan no encontrado."}), 404
        db.execute(
            """
            UPDATE planes_membresia
            SET nombre_plan = ?, duracion_dias = ?, precio = ?, descripcion = ?, activo = ?
            WHERE id_plan = ?
            """,
            (nombre, duracion, precio, descripcion, activo, id_plan),
        )
    return jsonify({"ok": True})


@api_bp.route("/usuarios", methods=["POST"])
@roles_required("ADMIN")
def api_create_usuario():
    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre_completo") or "").strip()
    correo = (data.get("correo") or "").strip().lower()
    password = data.get("password") or ""
    rol = (data.get("rol") or "RECEPCION").strip().upper()

    if not nombre or not correo or len(password) < 6 or rol not in ("ADMIN", "RECEPCION"):
        return jsonify(
            {"ok": False, "error": "Completa todos los campos (contraseña mín. 6 caracteres)."}
        ), 400

    with get_db() as db:
        dup = db.query_one("SELECT id_usuario FROM usuarios WHERE LOWER(correo) = ?", (correo,))
        if dup:
            return jsonify({"ok": False, "error": "Ese correo ya está registrado."}), 400
        uid = db.execute(
            """
            INSERT INTO usuarios (nombre_completo, correo, contrasena_hash, rol, activo)
            VALUES (?, ?, ?, ?, 1)
            """,
            (nombre, correo, hash_password(password), rol),
        )
    return jsonify({"ok": True, "id_usuario": uid}), 201


@api_bp.route("/usuarios/<int:id_usuario>/toggle-activo", methods=["POST"])
@roles_required("ADMIN")
def api_toggle_usuario(id_usuario: int):
    if id_usuario == session["user"]["id_usuario"]:
        return jsonify({"ok": False, "error": "No puedes desactivar tu propia cuenta en sesión."}), 400
    if id_usuario == 1:
        return jsonify({"ok": False, "error": "No se puede desactivar al Administrador General."}), 400

    with get_db() as db:
        u = db.query_one("SELECT rol, activo FROM usuarios WHERE id_usuario = ?", (id_usuario,))
        if not u:
            return jsonify({"ok": False, "error": "Usuario no encontrado."}), 404
        if u["rol"] == "ADMIN" and session["user"]["id_usuario"] != 1:
            return jsonify({"ok": False, "error": "Solo el Administrador General puede gestionar otros administradores."}), 403
        nuevo = 0 if u["activo"] else 1
        db.execute("UPDATE usuarios SET activo = ? WHERE id_usuario = ?", (nuevo, id_usuario))
    return jsonify({"ok": True, "activo": bool(nuevo)})


@api_bp.route("/usuarios/<int:id_usuario>", methods=["DELETE"])
@roles_required("ADMIN")
def api_delete_usuario(id_usuario: int):
    try:
        with get_db() as db:
            delete_usuario(db, target_user_id=id_usuario, acting_user_id=session["user"]["id_usuario"])
        return jsonify({"ok": True})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/reportes/dashboard", methods=["GET"])
@login_required
def api_dashboard():
    desde = request.args.get("desde") or date.today().replace(day=1).isoformat()
    hasta = request.args.get("hasta") or date.today().isoformat()
    with get_db() as db:
        metrics = get_dashboard_metrics(db, desde, hasta)
    return jsonify({"ok": True, "metrics": metrics})


@api_bp.route("/reportes/pagos.csv", methods=["GET"])
@roles_required("ADMIN")
def api_export_pagos_csv():
    desde = request.args.get("desde", "")
    hasta = request.args.get("hasta", "")
    with get_db() as db:
        sql = """
            SELECT p.id_pago, p.fecha_pago, s.dni,
                   s.nombres || ' ' || s.apellidos AS socio,
                   pl.nombre_plan, p.monto, p.metodo_pago,
                   COALESCE(p.numero_operacion, '') AS numero_operacion,
                   COALESCE(u.nombre_completo, 'Usuario eliminado') AS cajero
            FROM pagos p
            JOIN suscripciones sub ON sub.id_suscripcion = p.id_suscripcion
            JOIN socios s ON s.id_socio = sub.id_socio
            JOIN planes_membresia pl ON pl.id_plan = sub.id_plan
            LEFT JOIN usuarios u ON u.id_usuario = p.id_usuario
            WHERE 1 = 1
        """
        if db.engine == "mysql":
            sql = sql.replace("s.nombres || ' ' || s.apellidos", "CONCAT(s.nombres, ' ', s.apellidos)")
        params = []
        if desde:
            sql += " AND substr(p.fecha_pago, 1, 10) >= ?" if db.engine == "sqlite" else " AND DATE(p.fecha_pago) >= ?"
            params.append(desde)
        if hasta:
            sql += " AND substr(p.fecha_pago, 1, 10) <= ?" if db.engine == "sqlite" else " AND DATE(p.fecha_pago) <= ?"
            params.append(hasta)
        sql += " ORDER BY p.fecha_pago DESC"
        rows = db.query_all(sql, tuple(params))

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID Pago", "Fecha Pago", "DNI", "Socio", "Plan", "Monto (S/)", "Método", "Nro. Operación", "Cajero"])
    for r in rows:
        writer.writerow([
            r["id_pago"],
            r["fecha_pago"],
            r["dni"],
            r["socio"],
            r["nombre_plan"],
            f"{float(r['monto']):.2f}",
            r["metodo_pago"],
            r["numero_operacion"],
            r["cajero"],
        ])

    return Response(
        output.getvalue().encode("utf-8-sig"),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=reporte_pagos.csv"},
    )
