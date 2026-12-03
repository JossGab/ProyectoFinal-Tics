from flask import Flask, jsonify, request, session
from werkzeug.exceptions import HTTPException

from config import Config
from db import init_db
from routes.api_routes import api_bp
from routes.auth_routes import auth_bp
from routes.main_routes import main_bp


def create_app(config_obj=Config, seed_db: bool = True) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_obj)

    init_db(config_obj=config_obj, seed=seed_db)

    @app.context_processor
    def inject_globals():
        return {
            "current_user": session.get("user"),
            "gym_name": app.config.get("GYM_NAME", Config.GYM_NAME),
            "db_engine": app.config.get("DB_ENGINE", "sqlite").upper(),
        }

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc):
        if isinstance(exc, HTTPException):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": exc.description}), exc.code
            return exc
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": f"Error en el servidor: {exc}"}), 500
        raise exc

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=False)
