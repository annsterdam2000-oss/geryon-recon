# server/config.py
# ☄ Zeus' thunder — timeouts, retries, the laws of the server.
import os
import math
from collections import Counter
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
# По умолчанию сервер доступен только с этого компьютера.
# Для LAN-доступа явно задай GERYON_HOST=0.0.0.0 и настрой firewall.
HOST = os.getenv("GERYON_HOST", "127.0.0.1")
try:
    PORT = int(os.getenv("GERYON_PORT", "5555"))
except ValueError as exc:
    raise RuntimeError("GERYON_PORT должен быть числом") from exc
if not 1 <= PORT <= 65535:
    raise RuntimeError("GERYON_PORT должен быть в диапазоне 1..65535")

# --- Секретный ключ для API ---
_PLACEHOLDER_API_TOKENS = {
    "change_this_to_a_long_random_secret",
    "replace_with_a_random_secret_at_least_32_characters",
    "changeme",
    "change-me",
    "secret",
    "password",
    "your_api_token_here",
}


def _is_strong_api_token(value: str | None) -> bool:
    if not value or len(value) < 32 or value.casefold() in _PLACEHOLDER_API_TOKENS:
        return False
    if any(character.isspace() for character in value):
        return False
    frequencies = Counter(value)
    if len(frequencies) < 12:
        return False
    if any(
        len(value) % period == 0 and value == value[:period] * (len(value) // period)
        for period in range(1, min(16, len(value) // 2) + 1)
    ):
        return False
    entropy = -sum(
        (count / len(value)) * math.log2(count / len(value))
        for count in frequencies.values()
    )
    return entropy >= 3.5


API_TOKEN = os.getenv("GERYON_API_TOKEN")
if not _is_strong_api_token(API_TOKEN):
    raise RuntimeError(
        "Задай случайный GERYON_API_TOKEN длиной не менее 32 символов "
        "без пробелов и с достаточной энтропией в server/.env."
    )