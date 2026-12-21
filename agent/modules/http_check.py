"""Bounded HTTP status inspection for explicitly authorized public URLs."""

from ._scope import request_public_http


HTTP_TIMEOUT = 5


def module_http_check(task: dict) -> dict:
    url = task.get("url")
    site = task.get("site", "")
    found_codes = task.get("found_codes", [200])
    not_found_codes = task.get("not_found_codes", [404])

    if not isinstance(url, str) or not url.strip():
        return {"site": site, "url": "", "status": "unknown", "error": "empty URL"}

    try:
        response = request_public_http(
            url.strip(),
            method="GET",
            timeout=HTTP_TIMEOUT,
            max_bytes=0,
        )
        code = response.status_code
        if code in found_codes:
            status = "found"
        elif code in not_found_codes:
            status = "not_found"
        else:
            status = "unknown"
        return {
            "site": site,
            "url": url.strip(),
            "status": status,
            "http_code": code,
            "redirect": response.headers.get("Location"),
            "note": "Redirects are reported but never followed.",
        }
    except (OSError, TimeoutError):
        return {"site": site, "url": url.strip(), "status": "unknown", "error": "connection failed"}
    except Exception as exc:
        return {
            "site": site,
            "url": url.strip(),
            "status": "unknown",
            "error": str(exc),
        }
