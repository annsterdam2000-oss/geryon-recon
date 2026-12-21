# agent/modules/email.py
"""Public email-domain metadata lookup, compatible with the 1.x and 2.x SDK."""

import hashlib
import re

import dns.resolver
import requests

from geryon_core import ModuleContext


def _target_value(target: str | ModuleContext) -> str:
    """Extract the target without changing legacy string-call semantics."""
    return target.target.value if isinstance(target, ModuleContext) else target


def module_email(target: str | ModuleContext) -> dict:
    target = _target_value(target).strip().lower()
    result = {"target": target}

    if len(target) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", target):
        return {"error": "invalid email syntax"}

    local, domain = target.split("@", 1)
    result["local"] = local
    result["domain"] = domain

    # --- MX-записи ---
    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=5)
        result["mx"] = sorted([str(r.exchange).rstrip(".") for r in answers])
    except Exception as e:
        result["mx"] = []
        result["mx_error"] = str(e)

    # --- A-записи ---
    try:
        answers = dns.resolver.resolve(domain, "A", lifetime=5)
        result["a_records"] = [str(r) for r in answers]
    except Exception:
        result["a_records"] = []

    # --- Gravatar ---
    try:
        h = hashlib.md5(target.encode()).hexdigest()
        r = requests.get(
            f"https://www.gravatar.com/avatar/{h}?d=404",
            timeout=8,
            headers={"User-Agent": "Geryon-Recon/2.0"},
            stream=True,
            allow_redirects=False,
        )
        status_code = r.status_code
        r.close()

        if status_code == 200:
            result["gravatar"] = True
        elif status_code == 404:
            result["gravatar"] = False
        else:
            result["gravatar"] = None
            result["gravatar_http"] = status_code
            result["gravatar_error"] = f"unexpected HTTP {status_code}"

    except requests.exceptions.Timeout:
        result["gravatar"] = None
        result["gravatar_error"] = "timeout"
    except Exception as e:
        result["gravatar"] = None
        result["gravatar_error"] = str(e)

    return result


# The registry passes ModuleContext on the v2 path; legacy callers may pass str.
module_email.__geryon_context_api__ = True
