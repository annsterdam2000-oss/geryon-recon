# agent/modules/email_reg.py
"""
Модуль проверки регистраций email через holehe (вызов .exe напрямую).
"""
import re
import shutil
import subprocess
import sysconfig
import time
from pathlib import Path


# Мусорные "сайты", которые regex ловит ошибочно — игнорируем
IGNORE_SITES = {
    "Email",       # из строки "[+] Email used"
    "Rate",        # на всякий случай
    "Mail",
    "Email used",
}


def _find_holehe():
    """Find the installed Holehe console script on Windows, Linux or macOS."""
    executable = shutil.which("holehe")
    if executable:
        return executable

    scripts_dir = Path(sysconfig.get_path("scripts"))
    for name in ("holehe", "holehe.exe"):
        candidate = scripts_dir / name
        if candidate.is_file():
            return str(candidate)
    return Nonet