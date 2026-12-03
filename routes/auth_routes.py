from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from db import get_db
from services.auth_service import verify_user_credentials

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("main.checkin_page"))

    if request.method == "POST":
        correo = request.form.get("correo", "")
        password = request.form.get("password", "")
        with get_db() as db:
            user = verify_user_credentials(db, correo, password)

        if user:
            session["user"] = user
            flash(f"Bienvenido, {user['nombre_completo']}.", "success")
            if user["rol"] == "ADMIN":
                return redirect(url_for("main.dashboard_page"))
            return redirect(url_for("main.checkin_page"))

        flash("Correo o contraseña incorrectos, o cuenta desactivada.", "error")

    return render_template("login.html")


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    session.pop("user", None)
    flash("Sesión cerrada correctamente.", "info")
    return redirect(url_for("auth.login"))
