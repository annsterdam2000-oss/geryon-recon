# server/config.py
# ☄ Zeus' thunder — timeouts, retries, the laws of the server.
import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

# Таймауты (в секундах)
BOT_TIMEOUT = 30
BOT_REMOVE_AFTER = 120
TASK_TIMEOUT = 300
SUBTASK_TIMEOUT = 60
TASK_MAX_RETRIES = 3

# Простые модули — задача выполняется одним агентом целиком
SIMPLE_MODULES = [
    "email",
    "email_reg",
    "domain",
    "domain_admin_scan",
    "ssh_check",
    "ip",
    "phone",
    "person",
    "telegram",
    "geo",
    "exif",
]

# Путь к БД
DB_PATH = Path(__file__).resolve().parent / "osint.db"

# --- хост и порт сервера ---
# 127.0.0.1 — только локально (безопасно везде)
# 0.0.0.0   — доступен в локальной сети (дома, для панели с телефона)
# Локальный bind по умолчанию. Для LAN-доступа явно задай GERYON_HOST=0.0.0.0
# и ограничь подключение сетевым экраном.
HOST = os.getenv("GERYON_HOST", "127.0.0.1")
try:
    PORT = int(os.getenv("GERYON_PORT", "5555"))
except ValueError as exc:
    raise RuntimeError("GERYON_PORT должен быть числом") from exc
if not 1 <= PORT <= 65535:
    raise RuntimeError("GERYON_PORT должен быть в диапазоне 1..65535")

# --- Секретный ключ для API ---
API_TOKEN = os.getenv("GERYON_API_TOKEN")
if (
    not API_TOKEN
    or API_TOKEN in {
    "change_this_to_a_long_random_secret",
    "REPLACE_WITH_A_RANDOM_SECRET_AT_LEAST_32_CHARACTERS",
    "changeme",
    "change-me",
    "secret",
    "password",
}
    or len(API_TOKEN) < 32
):
    raise RuntimeError(
        "Задай GERYON_API_TOKEN длиной не менее 32 символов "
        "в переменных окружения или файле server/.env."
    )