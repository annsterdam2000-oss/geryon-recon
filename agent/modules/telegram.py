# agent/modules/telegram.py
"""Read public Telegram profile metadata without following redirects."""
import re

from ._scope import request_public_http

TELEGRAM_TIMEOUT = 8
TELEGRAM_MAX_HTML_BYTES = 1 * 1024 * 1024


def module_telegram(target: str) -> dict:
    result = {"target": target}

    username = target.strip()
    username = re.sub(r"^https?://t\\.me/", "", username, flags=re.IGNORECASE)
    username = username.lstrip("@").strip().split("?")[0].split("/")[0]

    if not re.fullmatch(r"[a-zA-Z0-9_]{5,32}", username):
        return {
            "error": "invalid telegram username "
                     "(5-32 chars, allowed: a-z A-Z 0-9 _)"
        }

    result["username"] = username
    result["url"] = f"https://t.me/{username}"

    try:
        response = request_public_http(
            result["url"],
            method="GET",
            timeout=TELEGRAM_TIMEOUT,
            max_bytes=TELEGRAM_MAX_HTML_BYTES,
        )
    except Exception as exc:
        return {**result, "error": f"public Telegram request failed: {type(exc).__name__}"}

    result["http_status"] = response["status_code"]
    result["final_url"] = result["url"]
    if response["too_large"]:
        return {**result, "error": "Telegram profile page exceeds the 1 MB limit"}
    if 300 <= response["status_code"] < 400:
        result["exists"] = None
        return {**result, "error": "redirect not followed"}
    if response["status_code"] == 404:
        result["exists"] = False
        return result
    if response["status_code"] != 200:
        return {**result, "error": f"Telegram HTTP {response['status_code']}"}

    html = response["body"].decode("utf-8", errors="replace")

    def _meta(prop: str):
        match = re.search(
            rf'<meta[^>]+property="{re.escape(prop)}"[^>]+content="([^"]*)"',
            html,
            re.IGNORECASE,
        )
        return match.group(1).strip() if match else None

    title = _meta("og:title")
    description = _meta("og:description")
    image = _meta("og:image")

    if not title and "If you have Telegram" in html:
        result["exists"] = False
        return result

    result["exists"] = True
    result["title"] = title
    result["description"] = description
    result["image"] = image

    desc_lower = (description or "").lower()
    if "channel" in desc_lower or "канал" in desc_lower:
        result["kind"] = "channel"
    elif "bot" in desc_lower or "бот" in desc_lower:
        result["kind"] = "bot"
    elif "group" in desc_lower or "группа" in desc_lower or "чат" in desc_lower:
        result["kind"] = "group"
    else:
        result["kind"] = "user"

    return result
