from functools import wraps
from flask import jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_db


def verify_user_credentials(db, correo: str, password: str):
    correo_clean = (correo or "").strip().lower()
    if not correo_clean or not password:
        return None
    user = db.query_one(
        """
        SELECT id_usuario, nombre_completo, correo, contrasena_hash, rol, activo
        FROM usuarios
        WHERE LOWER(correo) = ?
        """,
        (correo_clean,),
    )
    if not user or not user["activo"]:
        return None
    if not check_password_hash(user["contrasena_hash"], password):
        return None
    return {
        "id_usuario": user["id_usuario"],
        "nombre_completo": user["nombre_completo"],
        "correo": user["correo"],
        "rol": user["rol"],
    }


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def _ensure_active_session_user():
    user = session.get("user")
    if not user:
        return None
    with get_db() as db:
        row = db.query_one(
            "SELECT id_usuario, nombre_completo, correo, rol, activo FROM usuarios WHERE id_usuario = ?",
            (user.get("id_usuario"),),
        )
    if not row or not row["activo"]:
        session.pop("user", None)
        return None
    session["user"] = {
        "id_usuario": row["id_usuario"],
        "nombre_completo": row["nombre_completo"],
        "correo": row["correo"],
        "rol": row["rol"],
    }
    return session["user"]


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not _ensure_active_session_user():
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Sesión expirada o inválida. Vuelve a iniciar sesión."}), 401
            return redirect(url_for("auth.login"))
        return view_func(*args, **kwargs)

    return wrapped


def roles_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user = _ensure_active_session_user()
            if not user:
                if request.path.startswith("/api/"):
                    return jsonify({"ok": False, "error": "Sesión expirada o inválida. Vuelve a iniciar sesión."}), 401
                return redirect(url_for("auth.login"))
            if user.get("rol") not in allowed_roles:
                if request.path.startswith("/api/"):
                    return jsonify({"ok": False, "error": "No tienes permisos para esta acción."}), 403
                return redirect(url_for("main.checkin_page"))
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
