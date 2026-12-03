import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "fitperu-tic-utp-dev-key-2026")
    DB_ENGINE = os.environ.get("DB_ENGINE", "sqlite").lower()  # "sqlite" o "mysql"
    SQLITE_PATH = os.environ.get(
        "SQLITE_PATH", os.path.join(BASE_DIR, "database", "gimnasio_tic.db")
    )
    MYSQL_HOST = os.environ.get("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.environ.get("MYSQL_PORT", "3306"))
    MYSQL_USER = os.environ.get("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
    MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "gimnasio_tic")
    GYM_NAME = os.environ.get("GYM_NAME", "Imperium Fitness")
