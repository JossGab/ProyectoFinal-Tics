from datetime import date
from flask import Blueprint, redirect, render_template, request, session, url_for

from db import get_db
from services.auth_service import login_required, roles_required
from services.gym_service import (
    get_dashboard_metrics,
    list_recent_checkins,
    list_socios_with_status,
)

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    if "user" not in session:
        return redirect(url_for("auth.login"))
    if session["user"]["rol"] == "ADMIN":
        return redirect(url_for("main.dashboard_page"))
    return redirect(url_for("main.checkin_page"))


@main_bp.route("/kiosco")
def kiosco_page():
    """Terminal pública de auto-check-in para la entrada del gimnasio."""
    return render_template("kiosco.html")


@main_bp.route("/checkin")
@login_required
def checkin_page():
    with get_db() as db:
        recientes = list_recent_checkins(db, limit=15)
        planes = db.query_all(
            "SELECT * FROM planes_membresia WHERE activo = 1 ORDER BY precio ASC"
        )
    return render_template("checkin.html", recientes=recientes, planes=planes)


@main_bp.route("/dashboard")
@login_required
def dashboard_page():
    fecha_desde = request.args.get("desde") or date.today().replace(day=1).isoformat()
    fecha_hasta = request.args.get("hasta") or date.today().isoformat()
    with get_db() as db:
        metrics = get_dashboard_metrics(db, fecha_desde, fecha_hasta)
        planes = db.query_all(
            "SELECT * FROM planes_membresia WHERE activo = 1 ORDER BY precio ASC"
        )
    return render_template("dashboard.html", metrics=metrics, planes=planes)


@main_bp.route("/socios")
@login_required
def socios_page():
    q = request.args.get("q", "")
    vigencia = request.args.get("vigencia", "")
    with get_db() as db:
        socios = list_socios_with_status(db, search=q, vigencia_filter=vigencia)
        planes = db.query_all(
            "SELECT * FROM planes_membresia WHERE activo = 1 ORDER BY precio ASC"
        )
    return render_template(
        "socios.html",
        socios=socios,
        planes=planes,
        q=q,
        vigencia=vigencia,
        hoy=date.today().isoformat(),
    )


@main_bp.route("/pagos")
@login_required
def pagos_page():
    metodo = request.args.get("metodo", "")
    desde = request.args.get("desde", "")
    hasta = request.args.get("hasta", "")
    with get_db() as db:
        sql = """
            SELECT p.*, COALESCE(u.nombre_completo, 'Usuario eliminado') AS cajero,
                   s.dni, s.nombres, s.apellidos,
                   pl.nombre_plan, sub.fecha_inicio, sub.fecha_fin
            FROM pagos p
            JOIN suscripciones sub ON sub.id_suscripcion = p.id_suscripcion
            JOIN socios s ON s.id_socio = sub.id_socio
            JOIN planes_membresia pl ON pl.id_plan = sub.id_plan
            LEFT JOIN usuarios u ON u.id_usuario = p.id_usuario
            WHERE 1 = 1
        """
        params = []
        if metodo in ("EFECTIVO", "YAPE", "PLIN", "TARJETA"):
            sql += " AND p.metodo_pago = ?"
            params.append(metodo)
        if desde:
            sql += " AND substr(p.fecha_pago, 1, 10) >= ?" if db.engine == "sqlite" else " AND DATE(p.fecha_pago) >= ?"
            params.append(desde)
        if hasta:
            sql += " AND substr(p.fecha_pago, 1, 10) <= ?" if db.engine == "sqlite" else " AND DATE(p.fecha_pago) <= ?"
            params.append(hasta)
        sql += " ORDER BY p.fecha_pago DESC, p.id_pago DESC LIMIT 200"
        pagos = db.query_all(sql, tuple(params))

    total_filtrado = round(sum(float(p["monto"]) for p in pagos), 2)
    return render_template(
        "pagos.html",
        pagos=pagos,
        total_filtrado=total_filtrado,
        metodo=metodo,
        desde=desde,
        hasta=hasta,
    )


@main_bp.route("/pagos/<int:id_pago>/ticket")
@login_required
def pago_ticket_page(id_pago: int):
    with get_db() as db:
        pago = db.query_one(
            """
            SELECT p.*, COALESCE(u.nombre_completo, 'Usuario eliminado') AS cajero,
                   s.dni, s.nombres, s.apellidos,
                   pl.nombre_plan, pl.duracion_dias, sub.fecha_inicio, sub.fecha_fin
            FROM pagos p
            JOIN suscripciones sub ON sub.id_suscripcion = p.id_suscripcion
            JOIN socios s ON s.id_socio = sub.id_socio
            JOIN planes_membresia pl ON pl.id_plan = sub.id_plan
            LEFT JOIN usuarios u ON u.id_usuario = p.id_usuario
            WHERE p.id_pago = ?
            """,
            (id_pago,),
        )
    if not pago:
        return "Comprobante no encontrado.", 404
    return render_template("ticket.html", pago=pago)


@main_bp.route("/planes")
@login_required
def planes_page():
    with get_db() as db:
        planes = db.query_all("SELECT * FROM planes_membresia ORDER BY activo DESC, precio ASC")
    return render_template("planes.html", planes=planes)


@main_bp.route("/usuarios")
@roles_required("ADMIN")
def usuarios_page():
    with get_db() as db:
        usuarios = db.query_all(
            """
            SELECT id_usuario, nombre_completo, correo, rol, activo, fecha_creacion
            FROM usuarios
            ORDER BY id_usuario ASC
            """
        )
    return render_template("usuarios.html", usuarios=usuarios)
