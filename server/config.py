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
HOST = "0.0.0.0"
PORT = 5555

# --- Секретный ключ для API ---
# Ключ обязателен: не принимаем пример из .env.example и короткие секреты.
API_TOKEN = (os.getenv("GERYON_API_TOKEN") or "").strip()
_PLACEHOLDER_API_TOKENS = {
    "change_this_to_a_long_random_secret",
    "changeme",
    "your_api_token_here",
}

if len(API_TOKEN) < 32 or API_TOKEN.casefold() in _PLACEHOLDER_API_TOKENS:
    raise RuntimeError(
        "GERYON_API_TOKEN должен быть собственным случайным секретом "
        "длиной не менее 32 символов. Сгенерируй его и укажи в server/.env."
    )