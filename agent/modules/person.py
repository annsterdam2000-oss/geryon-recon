# agent/modules/person.py
"""Search public web indexes for mentions of a supplied name."""
import json
import re
import time
import urllib.parse

import requests

MAX_SEARCH_RESPONSE_BYTES = 2 * 1024 * 1024


def _bounded_response_text(response) -> str:
    chunks = []
    size = 0
    try:
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_SEARCH_RESPONSE_BYTES:
                raise ValueError("search response exceeds the 2 MB limit")
            chunks.append(chunk)
        return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
    finally:
        response.close()


def module_person(target: str) -> dict:
    target = target.strip()
    if not target or len(target) < 3 or len(target) > 256:
        return {"error": "name must contain 3-256 characters"}

    result = {
        "target": target,
        "mentions": [],
        "sources": {},
        "_timings": {},
    }

    translit = _translit(target)
    variants = _generate_variants(target, translit)
    result["variants"] = variants

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Geryon-Recon/2.0",
        "Accept-Language": "ru,en;q=0.9",
    })

    # --- 1. DuckDuckGo HTML ---
    t0 = time.time()
    try:
        q = urllib.parse.quote_plus(target)
        response = session.get(
            f"https://html.duckduckgo.com/html/?q={q}",
            timeout=15,
            stream=True,
            allow_redirects=False,
        )
        if response.status_code == 429:
            response.close()
            result["sources"]["duckduckgo_error"] = "rate limit (429)"
        elif response.status_code != 200:
            status = response.status_code
            response.close()
            result["sources"]["duckduckgo_error"] = f"HTTP {status}"
        else:
            html = _bounded_response_text(response)
            links = re.findall(
                r'<a rel="nofollow" class="result__a" href="([^"]+)"[^>]*>([^<]+)</a>',
                html,
            )
            for href, title in links[:20]:
                if "uddg=" in href:
                    href = urllib.parse.unquote(href.split("uddg=")[1].split("&")[0])
                result["mentions"].append({
                    "source": "DuckDuckGo",
                    "title": _clean_html(title),
                    "url": href,
                })
    except Exception as exc:
        result["sources"]["duckduckgo_error"] = type(exc).__name__
    result["_timings"]["duckduckgo"] = round(time.time() - t0, 2)

    # --- 2. Wikipedia ---
    t0 = time.time()
    try:
        response = session.get(
            "https://ru.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": target,
                "format": "json",
                "srlimit": 10,
            },
            timeout=10,
            stream=True,
            allow_redirects=False,
        )
        if response.status_code != 200:
            status = response.status_code
            response.close()
            result["sources"]["wikipedia_error"] = f"HTTP {status}"
        else:
            try:
                data = json.loads(_bounded_response_text(response))
                for item in data.get("query", {}).get("search", []):
                    title = item.get("title", "")
                    result["mentions"].append({
                        "source": "Wikipedia",
                        "title": _clean_html(title),
                        "url": "https://ru.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                        "snippet": _clean_html(item.get("snippet", "")),
                    })
            except (ValueError, TypeError):
                result["sources"]["wikipedia_error"] = "invalid or oversized JSON"
    except Exception as exc:
        result["sources"]["wikipedia_error"] = type(exc).__name__
    result["_timings"]["wikipedia"] = round(time.time() - t0, 2)

    # --- 3. GitHub users ---
    t0 = time.time()
    try:
        for variant in variants[:4]:
            response = session.get(
                f"https://api.github.com/search/users?q={urllib.parse.quote(variant)}",
                timeout=10,
                headers={"Accept": "application/vnd.github+json"},
                stream=True,
                allow_redirects=False,
            )
            body = _bounded_response_text(response)
            if response.status_code == 403 and "rate limit" in body.lower():
                result["sources"]["github_error"] = "rate limit (403)"
                break
            if response.status_code != 200:
                continue
            try:
                items = json.loads(body).get("items", [])
                for item in items[:5]:
                    result["mentions"].append({
                        "source": "GitHub",
                        "title": item.get("login"),
                        "url": item.get("html_url"),
                    })
            except (ValueError, TypeError):
                continue
    except Exception as exc:
        result["sources"]["github_error"] = type(exc).__name__
    result["_timings"]["github"] = round(time.time() - t0, 2)

    # --- 4. Habr ---
    t0 = time.time()
    try:
        q = urllib.parse.quote_plus(target)
        response = session.get(
            f"https://habr.com/ru/search/?q={q}&target_type=posts&order=relevance",
            timeout=10,
            stream=True,
            allow_redirects=False,
        )
        if response.status_code == 200:
            html = _bounded_response_text(response)
            users = set(re.findall(r'href="(/ru/users/[^/"]+)', html))
            for user_path in sorted(users)[:10]:
                result["mentions"].append({
                    "source": "Habr",
                    "title": user_path.split("/")[-1],
                    "url": f"https://habr.com{user_path}/",
                })
        else:
            status = response.status_code
            response.close()
            result["sources"]["habr_error"] = f"HTTP {status}"
    except Exception as exc:
        result["sources"]["habr_error"] = type(exc).__name__
    result["_timings"]["habr"] = round(time.time() - t0, 2)

    result["mentions_count"] = len(result["mentions"])
    session.close()
    return result


def _translit(value: str) -> str:
    table = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }
    return "".join(table.get(char.lower(), char) for char in value)


def _generate_variants(name: str, translit: str) -> list:
    parts = translit.strip().split()
    variants = set()
    if parts:
        variants.add("".join(parts).lower())
        variants.add(parts[0].lower())
    if len(parts) >= 2:
        variants.add(f"{parts[0]}.{parts[1]}".lower())
        variants.add(f"{parts[0][0]}{parts[1]}".lower())
    return sorted(value for value in variants if len(value) >= 3)


def _clean_html(value: str) -> str:
    return re.sub(r"<[^>]+>", "", value or "").strip()
