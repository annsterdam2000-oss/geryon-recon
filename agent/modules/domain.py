# agent/modules/domain.py
"""Public-domain inventory with DNS-pinned, bounded HTTP checks."""
import json
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import dns.resolver
import requests
import whois as whois_lib

from ._scope import normalize_public_host, resolve_public_addresses, request_public_http


MAX_SUBDOMAINS_TO_CHECK = 50
SUBDOMAIN_WORKERS = 10
SUBDOMAIN_TIMEOUT = 5


def module_domain(target: str) -> dict:
    result = {"target": target, "_timings": {}}
    try:
        target = normalize_public_host(target)
        addresses = resolve_public_addresses(target)
    except ValueError as exc:
        return {**result, "error": str(exc)}

    result["target"] = target

    # --- WHOIS ---
    t0 = time.time()
    try:
        w = whois_lib.whois(target)
        result["whois"] = {
            "registrar": w.registrar,
            "creation_date": _date_to_str(w.creation_date),
            "expiration_date": _date_to_str(w.expiration_date),
            "updated_date": _date_to_str(w.updated_date),
            "name_servers": _ns_to_list(w.name_servers),
            "status": w.status if isinstance(w.status, list) else ([w.status] if w.status else []),
            "emails": w.emails if isinstance(w.emails, list) else ([w.emails] if w.emails else []),
            "org": w.org,
            "country": w.country,
        }
    except Exception as exc:
        result["whois_error"] = str(exc)
    result["_timings"]["whois"] = round(time.time() - t0, 2)

    # --- DNS ---
    t0 = time.time()
    dns_data = {}
    for rtype in ["A", "AAAA", "MX", "NS", "TXT", "CNAME", "SOA"]:
        try:
            answers = dns.resolver.resolve(target, rtype, lifetime=5)
            if rtype == "MX":
                dns_data[rtype] = sorted(
                    [f"{record.preference} {str(record.exchange).rstrip('.')}" for record in answers]
                )
            elif rtype == "SOA":
                dns_data[rtype] = [str(answers[0])]
            else:
                dns_data[rtype] = sorted([str(record).rstrip(".") for record in answers])
        except Exception:
            dns_data[rtype] = []
    result["dns"] = dns_data
    result["_timings"]["dns"] = round(time.time() - t0, 2)

    # --- Certificate-transparency subdomains ---
    t0 = time.time()
    subdomains = []
    try:
        response = requests.get(
            "https://crt.sh/",
            params={"q": f"%.{target}", "output": "json"},
            timeout=15,
            headers={"User-Agent": "Geryon-Recon/2.0"},
            allow_redirects=False,
            stream=True,
        )
        if response.status_code == 200:
            names = set()
            chunks = []
            size = 0
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                size += len(chunk)
                if size > 5 * 1024 * 1024:
                    raise ValueError("crt.sh response exceeds the 5 MB limit")
                chunks.append(chunk)
            payload = json.loads(b"".join(chunks))
            if isinstance(payload, list):
                for entry in payload:
                    if not isinstance(entry, dict):
                        continue
                    for line in str(entry.get("name_value", "")).splitlines():
                        candidate = line.strip().lower().lstrip("*.")
                        if not candidate:
                            continue
                        try:
                            normalized = normalize_public_host(candidate)
                        except ValueError:
                            continue
                        if _in_scope(normalized, target):
                            names.add(normalized)
            subdomains = sorted(names)[:200]
            result["subdomains"] = subdomains
            result["subdomains_count"] = len(names)
        else:
            result["subdomains"] = []
            result["subdomains_error"] = f"crt.sh HTTP {response.status_code}"
    except Exception as exc:
        result["subdomains"] = []
        result["subdomains_error"] = str(exc)
    finally:
        if "response" in locals():
            response.close()
    result["_timings"]["crt.sh"] = round(time.time() - t0, 2)

    # --- Public subdomain liveness ---
    t0 = time.time()
    subs_to_check = subdomains[:MAX_SUBDOMAINS_TO_CHECK]
    if subs_to_check:
        live_subs = _check_subdomains_alive(subs_to_check)
        result["subdomains_live"] = live_subs
        result["subdomains_live_count"] = sum(1 for item in live_subs if item["alive"])
    else:
        result["subdomains_live"] = []
        result["subdomains_live_count"] = 0
    result["_timings"]["subdomains_check"] = round(time.time() - t0, 2)

    # --- HTTP metadata for the root host ---
    t0 = time.time()
    try:
        response = request_public_http(
            f"http://{target}/", method="HEAD", timeout=10,
        )
        headers = response["headers"]
        result["http"] = {
            "status": response["status_code"],
            "server": headers.get("server"),
            "powered_by": headers.get("x-powered-by"),
            "final_url": f"http://{target}/",
            "redirect": headers.get("location"),
        }
    except Exception as exc:
        result["http"] = {"error": str(exc)}
    result["_timings"]["http"] = round(time.time() - t0, 2)

    # --- TLS certificate ---
    t0 = time.time()
    result["ssl"] = _get_ssl_info(target, addresses)
    result["_timings"]["ssl"] = round(time.time() - t0, 2)

    return result


def _in_scope(host: str, root: str) -> bool:
    return host == root or host.endswith("." + root)


def _check_subdomains_alive(subdomains: list) -> list:
    """Check only names below the requested root, using pinned public IPs."""
    results = []
    with ThreadPoolExecutor(max_workers=SUBDOMAIN_WORKERS) as executor:
        future_map = {
            executor.submit(_check_one_subdomain, subdomain): subdomain
            for subdomain in subdomains
        }
        for future in as_completed(future_map):
            try:
                results.append(future.result())
            except Exception:
                results.append({
                    "host": future_map[future],
                    "alive": False,
                    "error": "public HTTP check failed",
                })
    results.sort(key=lambda item: (not item.get("alive"), item.get("host", "")))
    return results


def _check_one_subdomain(host: str) -> dict:
    info = {
        "host": host,
        "alive": False,
        "http_status": None,
        "ip": None,
        "redirect": None,
    }
    try:
        normalized = normalize_public_host(host)
        addresses = resolve_public_addresses(normalized)
        info["ip"] = addresses[0]
    except ValueError:
        info["error"] = "target is not a public hostname"
        return info

    for scheme in ("https", "http"):
        try:
            response = request_public_http(
                f"{scheme}://{normalized}/",
                method="HEAD",
                timeout=SUBDOMAIN_TIMEOUT,
            )
            info["alive"] = True
            info["http_status"] = response["status_code"]
            info["scheme"] = scheme
            if response["status_code"] in (301, 302, 303, 307, 308):
                info["redirect"] = response["headers"].get("location")
            if response["status_code"] >= 500:
                info["error"] = f"server error {response['status_code']}"
            break
        except (OSError, ssl.SSLError, ValueError):
            continue
    return info


def _get_ssl_info(host: str, addresses: tuple[str, ...]) -> dict:
    """Read a verified certificate from one of the already validated IPs."""
    last_error = None
    for address in addresses:
        sock = None
        try:
            context = ssl.create_default_context()
            sock = socket.create_connection((address, 443), timeout=10)
            with context.wrap_socket(sock, server_hostname=host) as wrapped:
                sock = None
                cert = wrapped.getpeercert()
                if not cert:
                    return {"error": "certificate metadata unavailable"}

                issuer = dict(item[0] for item in cert.get("issuer", []))
                subject = dict(item[0] for item in cert.get("subject", []))
                san = [
                    f"{kind}:{value}"
                    for kind, value in cert.get("subjectAltName", [])
                ]
                return {
                    "issuer": {
                        "commonName": issuer.get("commonName"),
                        "organizationName": issuer.get("organizationName"),
                        "countryName": issuer.get("countryName"),
                    },
                    "subject": {
                        "commonName": subject.get("commonName"),
                        "organizationName": subject.get("organizationName"),
                    },
                    "not_before": cert.get("notBefore"),
                    "not_after": cert.get("notAfter"),
                    "san": san[:50],
                    "san_count": len(san),
                }
        except Exception as exc:
            last_error = exc
        finally:
            if sock is not None:
                sock.close()
    return {"error": str(last_error) if last_error else "TLS connection failed"}


def _date_to_str(value):
    if not value:
        return None
    if isinstance(value, list):
        value = value[0]
    try:
        return value.isoformat()
    except AttributeError:
        return str(value)


def _ns_to_list(nameservers):
    if not nameservers:
        return []
    if isinstance(nameservers, str):
        return [nameservers.lower()]
    return sorted([str(item).lower().rstrip(".") for item in nameservers])
