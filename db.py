import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from flask import current_app, has_app_context
from werkzeug.security import generate_password_hash

from config import BASE_DIR, Config


def _cfg_get(cfg, key: str, default=None):
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)


def _resolve_config(config_obj=None):
    if config_obj is not None:
        return config_obj
    if has_app_context():
        return current_app.config
    return Config


class DBConnection:
    """Wrapper uniforme sobre SQLite y MySQL para mantener consultas limpias y portables."""

    def __init__(self, conn, engine: str):
        self.conn = conn
        self.engine = engine

    def _adapt_sql(self, sql: str) -> str:
        if self.engine == "mysql":
            return sql.replace("?", "%s")
        return sql

    def query_all(self, sql: str, params=()):
        cur = self.conn.cursor()
        cur.execute(self._adapt_sql(sql), params)
        rows = cur.fetchall()
        cur.close()
        return [dict(r) for r in rows]

    def query_one(self, sql: str, params=()):
        cur = self.conn.cursor()
        cur.execute(self._adapt_sql(sql), params)
        row = cur.fetchone()
        cur.close()
        return dict(row) if row is not None else None

    def execute(self, sql: str, params=()):
        cur = self.conn.cursor()
        cur.execute(self._adapt_sql(sql), params)
        last_id = cur.lastrowid
        cur.close()
        return last_id

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()


def _raw_connect(config_obj=None):
    cfg = _resolve_config(config_obj)
    engine = str(_cfg_get(cfg, "DB_ENGINE", "sqlite")).lower()
    if engine == "mysql":
        import pymysql

        conn = pymysql.connect(
            host=_cfg_get(cfg, "MYSQL_HOST", Config.MYSQL_HOST),
            port=int(_cfg_get(cfg, "MYSQL_PORT", Config.MYSQL_PORT)),
            user=_cfg_get(cfg, "MYSQL_USER", Config.MYSQL_USER),
            password=_cfg_get(cfg, "MYSQL_PASSWORD", Config.MYSQL_PASSWORD),
            database=_cfg_get(cfg, "MYSQL_DATABASE", Config.MYSQL_DATABASE),
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=False,
        )
        return DBConnection(conn, "mysql")

    sqlite_path = _cfg_get(cfg, "SQLITE_PATH", Config.SQLITE_PATH)
    os.makedirs(os.path.dirname(sqlite_path), exist_ok=True)
    conn = sqlite3.connect(sqlite_path, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return DBConnection(conn, "sqlite")


@contextmanager
def get_db(config_obj=None):
    db = _raw_connect(config_obj)
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.conn.close()


def _migrate_sqlite_pagos_nullable_user(conn: sqlite3.Connection):
    """Permite id_usuario NULL en pagos (ON DELETE SET NULL) en bases existentes."""
    cols = conn.execute("PRAGMA table_info(pagos)").fetchall()
    id_usuario_col = next((c for c in cols if c[1] == "id_usuario"), None)
    if not id_usuario_col or id_usuario_col[3] == 0:
        return  # Ya permite NULL

    conn.execute("PRAGMA foreign_keys = OFF;")
    conn.executescript(
        """
        BEGIN;
        CREATE TABLE pagos_new (
            id_pago INTEGER PRIMARY KEY AUTOINCREMENT,
            id_suscripcion INTEGER NOT NULL,
            id_usuario INTEGER NULL,
            monto REAL NOT NULL CHECK (monto > 0),
            metodo_pago TEXT NOT NULL CHECK (metodo_pago IN ('EFECTIVO', 'YAPE', 'PLIN', 'TARJETA')),
            numero_operacion TEXT NULL,
            fecha_pago TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (id_suscripcion) REFERENCES suscripciones(id_suscripcion) ON UPDATE CASCADE ON DELETE RESTRICT,
            FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON UPDATE CASCADE ON DELETE SET NULL
        );
        INSERT INTO pagos_new (id_pago, id_suscripcion, id_usuario, monto, metodo_pago, numero_operacion, fecha_pago)
        SELECT id_pago, id_suscripcion, id_usuario, monto, metodo_pago, numero_operacion, fecha_pago FROM pagos;
        DROP TABLE pagos;
        ALTER TABLE pagos_new RENAME TO pagos;
        CREATE INDEX IF NOT EXISTS idx_pagos_fecha_metodo ON pagos (fecha_pago, metodo_pago);
        COMMIT;
        """
    )
    conn.execute("PRAGMA foreign_keys = ON;")


def init_db(config_obj=Config, seed: bool = True):
    """Inicializa el esquema en SQLite (o verifica tablas en MySQL) y carga datos de ejemplo."""
    engine = str(_cfg_get(config_obj, "DB_ENGINE", "sqlite")).lower()
    if engine == "sqlite":
        schema_path = os.path.join(BASE_DIR, "database", "schema_sqlite.sql")
        with open(schema_path, "r", encoding="utf-8") as f:
            schema_sql = f.read()
        sqlite_path = _cfg_get(config_obj, "SQLITE_PATH", Config.SQLITE_PATH)
        os.makedirs(os.path.dirname(sqlite_path), exist_ok=True)
        conn = sqlite3.connect(sqlite_path)
        conn.executescript(schema_sql)
        _migrate_sqlite_pagos_nullable_user(conn)
        conn.commit()
        conn.close()

    if seed:
        with get_db(config_obj) as db:
            _seed_demo_data(db)


def _seed_demo_data(db: DBConnection):
    existing = db.query_one("SELECT COUNT(*) AS total FROM usuarios")
    if existing and existing["total"] > 0:
        return

    hoy = date.today()
    ahora = datetime.now().replace(minute=0, second=0, microsecond=0)

    # 1. Usuarios (Personal del gimnasio)
    admin_id = db.execute(
        """
        INSERT INTO usuarios (nombre_completo, correo, contrasena_hash, rol, activo)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            "Carlos Mendoza Quispe",
            "admin@imperium.pe",
            generate_password_hash("Admin123!"),
            "ADMIN",
            1,
        ),
    )
    recep_id = db.execute(
        """
        INSERT INTO usuarios (nombre_completo, correo, contrasena_hash, rol, activo)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            "Lucía Paredes Torres",
            "recepcion@imperium.pe",
            generate_password_hash("Recepcion123!"),
            "RECEPCION",
            1,
        ),
    )

    # 2. Planes de membresía en Soles (S/) alineados a Imperium Fitness
    planes = [
        ("Plan 1 Mes", 30, 199.00, "Acceso completo por 1 mes a musculación, cardio y clases grupales.", 1),
        ("Plan Mes + Anticipado (2 Meses)", 60, 259.90, "Mes en curso + mes siguiente por adelantado (S/ 129.95/mes).", 1),
        ("Plan 3 Meses", 90, 390.00, "Trimestre completo en sede contratada + evaluación corporal.", 1),
        ("Plan Semestral VIP", 180, 690.00, "6 meses de acceso integral + opción de congelamiento.", 1),
    ]
    plan_ids = []
    for p in planes:
        pid = db.execute(
            """
            INSERT INTO planes_membresia (nombre_plan, duracion_dias, precio, descripcion, activo)
            VALUES (?, ?, ?, ?, ?)
            """,
            p,
        )
        plan_ids.append(pid)

    # 3. Socios de demostración (contexto peruano)
    socios_demo = [
        ("71234561", "Mateo", "Rojas Salazar", "987654321", "mateo.rojas@gmail.com", -45, "ACTIVO"),
        ("72345672", "Valeria", "Castro Huamán", "986543210", "valeria.castro@gmail.com", -27, "ACTIVO"),
        ("73456783", "Diego", "Vargas Flores", "985432109", None, -35, "ACTIVO"),
        ("74567894", "Camila", "Fernández Díaz", "984321098", "camila.fd@outlook.com", -60, "ACTIVO"),
        ("75678905", "Sebastián", "Chávez Ramos", "983210987", None, -15, "ACTIVO"),
        ("76789016", "Andrea", "Morales Vega", "982109876", "andrea.m@gmail.com", -90, "ACTIVO"),
        ("77890127", "Luis", "Gutiérrez Silva", "981098765", None, -40, "ACTIVO"),
        ("78901238", "Sofía", "Alarcón Pérez", "980987654", "sofia.alarcon@gmail.com", -100, "INACTIVO"),
    ]
    socio_ids = []
    for dni, nom, ape, tel, mail, offset_reg, est in socios_demo:
        sid = db.execute(
            """
            INSERT INTO socios (dni, nombres, apellidos, telefono, correo, fecha_registro, estado)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (dni, nom, ape, tel, mail, (hoy + timedelta(days=offset_reg)).isoformat(), est),
        )
        socio_ids.append(sid)

    # 4. Suscripciones (vigentes, por vencer, vencidas, congelada)
    suscripciones_demo = [
        # Mateo: Trimestral vigente (+70 días)
        (socio_ids[0], plan_ids[2], -20, 70, "VIGENTE", None, 390.00, "YAPE", "YAP-849201", recep_id),
        # Valeria: Mensual por vencer (vence en 3 días)
        (socio_ids[1], plan_ids[0], -27, 3, "VIGENTE", None, 199.00, "PLIN", "PLN-330192", recep_id),
        # Diego: Mensual vencida hace 5 días (aún marcado VIGENTE para demostrar auto-sync!)
        (socio_ids[2], plan_ids[0], -35, -5, "VIGENTE", None, 199.00, "EFECTIVO", None, admin_id),
        # Camila: Semestral VIP vigente (+120 días)
        (socio_ids[3], plan_ids[3], -60, 120, "VIGENTE", None, 690.00, "TARJETA", "POS-774120", admin_id),
        # Sebastián: Mes + Anticipado por vencer mañana (+1 día)
        (socio_ids[4], plan_ids[1], -59, 1, "VIGENTE", None, 259.90, "YAPE", "YAP-992104", recep_id),
        # Andrea: Congelada temporalmente
        (socio_ids[5], plan_ids[2], -40, 50, "CONGELADA", (hoy - timedelta(days=5)).isoformat(), 390.00, "YAPE", "YAP-551029", admin_id),
        # Luis: Vencida hace 10 días
        (socio_ids[6], plan_ids[0], -40, -10, "VENCIDA", None, 199.00, "EFECTIVO", None, recep_id),
    ]

    sub_ids = []
    for s_id, p_id, d_ini, d_fin, est_vig, f_cong, monto, metodo, num_op, u_id in suscripciones_demo:
        f_ini = (hoy + timedelta(days=d_ini)).isoformat()
        f_fin = (hoy + timedelta(days=d_fin)).isoformat()
        sub_id = db.execute(
            """
            INSERT INTO suscripciones (id_socio, id_plan, fecha_inicio, fecha_fin, estado_vigencia, fecha_congelacion)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (s_id, p_id, f_ini, f_fin, est_vig, f_cong),
        )
        sub_ids.append(sub_id)
        f_pago = (ahora + timedelta(days=max(d_ini, -25), hours=-2)).strftime("%Y-%m-%d %H:%M:%S")
        db.execute(
            """
            INSERT INTO pagos (id_suscripcion, id_usuario, monto, metodo_pago, numero_operacion, fecha_pago)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (sub_id, u_id, monto, metodo, num_op, f_pago),
        )

    # 5. Asistencias históricas para analítica realista de horas punta (últimos 5 días + hoy)
    horas_pico = [
        (socio_ids[0], sub_ids[0], 0, 7, 1, "Ingreso regular"),
        (socio_ids[1], sub_ids[1], 0, 8, 1, "Ingreso regular (por vencer en 3 días)"),
        (socio_ids[3], sub_ids[3], 0, 18, 1, "Ingreso regular"),
        (socio_ids[4], sub_ids[4], 0, 19, 1, "Ingreso regular (por vencer mañana)"),
        (socio_ids[2], sub_ids[2], 0, 19, 0, "Membresía vencida hace 5 días"),
        (socio_ids[0], sub_ids[0], -1, 18, 1, "Ingreso regular"),
        (socio_ids[1], sub_ids[1], -1, 19, 1, "Ingreso regular"),
        (socio_ids[3], sub_ids[3], -1, 19, 1, "Ingreso regular"),
        (socio_ids[4], sub_ids[4], -1, 20, 1, "Ingreso regular"),
        (socio_ids[0], sub_ids[0], -2, 7, 1, "Ingreso regular"),
        (socio_ids[3], sub_ids[3], -2, 18, 1, "Ingreso regular"),
        (socio_ids[1], sub_ids[1], -2, 19, 1, "Ingreso regular"),
        (socio_ids[6], sub_ids[6], -2, 20, 0, "Membresía vencida hace 8 días"),
        (socio_ids[0], sub_ids[0], -3, 12, 1, "Ingreso regular"),
        (socio_ids[4], sub_ids[4], -3, 18, 1, "Ingreso regular"),
        (socio_ids[3], sub_ids[3], -3, 19, 1, "Ingreso regular"),
    ]
    for s_id, sub_id, d_off, hora, permitido, obs in horas_pico:
        dt = datetime.combine(hoy + timedelta(days=d_off), datetime.min.time()).replace(hour=hora, minute=15)
        # Evitar registrar horas futuras respecto a la hora actual en el día de hoy
        if d_off == 0 and dt > datetime.now():
            dt = datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
        db.execute(
            """
            INSERT INTO asistencias (id_socio, id_suscripcion, id_usuario, fecha_hora_ingreso, acceso_permitido, observacion)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (s_id, sub_id, recep_id, dt.strftime("%Y-%m-%d %H:%M:%S"), permitido, obs),
        )
