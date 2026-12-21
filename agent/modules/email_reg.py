# agent/modules/email_reg.py
"""Check public email-registration signals through the Holehe CLI."""
import re
import shutil
import subprocess
import sysconfig
import time
from pathlib import Path


IGNORE_SITES = {"Email", "Rate", "Mail", "Email used"}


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
    return None


def module_email_reg(target: str) -> dict:
    target = target.strip()
    if len(target) > 254 or not re.fullmatch(r"[^@\\s]+@[^@\\s]+\\.[^@\\s]+", target):
        return {"error": "invalid email syntax"}

    result = {
        "target": target,
        "registered": [],
        "not_registered": [],
        "unknown": [],
        "rate_limited": [],
    }

    holehe = _find_holehe()
    if not holehe:
        return {"error": "holehe executable not found; install the project dependencies"}

    started = time.time()
    try:
        proc = subprocess.run(
            [holehe, target, "--only-used"],
            capture_output=True,
            text=True,
            timeout=300,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"error": "holehe timed out (300s)"}
    except Exception as exc:
        return {"error": f"holehe call failed: {type(exc).__name__}"}

    output = (proc.stdout or "") + "\\n" + (proc.stderr or "")
    line_re = re.compile(r"^\\s*\\[([+\\-x])\\]\\s+([a-zA-Z0-9._\\-]+)", re.MULTILINE)

    def add_unique(key: str, site: str) -> None:
        if site in IGNORE_SITES or "." not in site:
            return
        if site not in result[key]:
            result[key].append(site)

    for match in line_re.finditer(output):
        marker, site = match.group(1), match.group(2).strip()
        if marker == "+":
            add_unique("registered", site)
        elif marker == "-":
            add_unique("not_registered", site)
        elif marker == "x":
            add_unique("rate_limited", site)

    checked = re.search(r"(\\d+)\\s+websites?\\s+checked", output, re.IGNORECASE)
    result["total_checked"] = int(checked.group(1)) if checked else sum(
        len(result[key]) for key in ("registered", "not_registered", "rate_limited")
    )
    result["registered_count"] = len(result["registered"])
    result["_timings"] = {"holehe": round(time.time() - started, 2)}

    for key in ("registered", "not_registered", "unknown", "rate_limited"):
        result[key].sort()

    if result["registered_count"] == 0 and result["total_checked"] == 0:
        result["_raw_output"] = output[:3000]
    if proc.returncode:
        result["process_exit_code"] = proc.returncode
    return result
