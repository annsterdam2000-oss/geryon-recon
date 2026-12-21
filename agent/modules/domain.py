"""Public domain metadata inspection with bounded, pinned HTTP requests."""
import ipaddress
import json
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import urlencode

import dns.resolver
import whois as whois_lib

from ._scope import normalize_public_host, resolve_public_addresses, request_public_http


MAX_SUBDOMAINS_TO_CHECK = 50
SUBDOMAIN_WORKERS = 8
SUBDOMAIN_TIMEOUT = 5
MAX_CT_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_HTTP_RESPONSE_BYTES = 64 * 1024


def _in_scope(host: str, root: str) -> bool:
    return host == root or host.endswith("." + root)


def module_domain(target: str) -> dict:
    result = {"target": target, "_timings": {}}
    try:
        target = normalize_public_host(target)
        try:
            ipaddress.ip_address(target)
        except ValueError:
            pass
        else:
            raise ValueError("domain module requires a hostname, not an IP address")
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
    for rtype in ("A", "AAAA", "MX", "NS", "TXT", "CNAME", "SOA"):
        try:
            answers = dns.resolver.resolve(target, rtype, lifetime=5)
            if rtype == "MX":
                dns_data[rtype] = sorted(
                    f"{record.preference} {str(record.exchange).rstrip('.')}"
                    for record in answers
                )
            elif rtype == "SOA":
                dns_data[rtype] = [str(answers[0])]
            else:
                dns_data[rtype] = sorted(str(record).rstrip(".") for record in answers)
        except Exception:
            dns_data[rtype] = []
    result["dns"] = dns_data
    result["_timings"]["dns"] = round(time.time() - t0, 2)

    # --- Certificate Transparency names ---
    t0 = time.time()
    subdomains = []
    try:
        query = urlencode({"q": f"%.{target}", "output": "json"})
        response = request_public_http(
            f"https://crt.sh/?{query}",
            timeout=10,
            max_bytes=MAX_CT_RESPONSE_BYTES,
        )
        if response.status_code == 200:
            entries = json.loads(response.content.decode("utf-8"))
            names = set()
            if isinstance(entries, list):
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    for candidate in str(entry.get("name_value", "")).splitlines():
                        candidate = candidate.strip().lower().lstrip("*.")
                        try:
                            candidate = normalize_public_host(candidate)
                        except ValueError:
                            continue
                        if _in_scope(candidate, target):
                            names.add(candidate)
            subdomains = sorted(names)[:200]
            result["subdomains"] = subdomains
            result["subdomains_count"] = len(names)
        else:
            result["subdomains"] = []
            result["subdomains_error"] = f"crt.sh HTTP {response.status_code}"
    except Exception as exc:
        result["subdomains"] = []
        result["subdomains_error"] = str(exc)
    result["_timings"]["crt.sh"] = round(time.time() - t0, 2)

    # --- Check a bounded number of in-scope names; never follow redirects ---
    t0 = time.time()
    subs_to_check = subdomains[:MAX_SUBDOMAINS_TO_CHECK]
    if subs_to_check:
        live_subs = _check_subdomains_alive(subs_to_check, target)
        result["subdomains_live"] = live_subs
        result["subdomains_live_count"] = sum(1 for item in live_subs if item["alive"])
    else:
        result["subdomains_live"] = []
        result["subdomains_live_count"] = 0
    result["_timings"]["subdomains_check"] = round(time.time() - t0, 2)

    # --- HTTP metadata for the root host; redirect is reported, not followed ---
    t0 = time.time()
    try:
        response = request_public_http(
            f"http://{target}",
            timeout=10,
            max_bytes=MAX_HTTP_RESPONSE_BYTES,
        )
        if response.status_code >= 400:
            result["http"] = {"status": response.status_code, "error": f"HTTP {response.status_code}"}
        else:
            result["http"] = {
                "status": response.status_code,
                "server": response.headers.get("server"),
                "powered_by": response.headers.get("x-powered-by"),
                "redirect": response.headers.get("location"),
            }
    except Exception as exc:
        result["http"] = {"error": str(exc)}
    result["_timings"]["http"] = round(time.time() - t0, 2)

    # --- TLS certificate; connect to the already validated address set ---
    t0 = time.time()
    try:
        addresses = resolve_public_addresses(target)
        result["ssl"] = _get_ssl_info(target, addresses)
    except ValueError as exc:
        result["ssl"] = {"error": str(exc)}
    result["_timings"]["ssl"] = round(time.time() - t0, 2)

    result["scope"] = "public-domain-only"
    result["network_policy"] = (
        "HTTP requests connect to validated public IPs, have bounded response sizes, "
        "and do not follow redirects."
    )
    return result


def _check_subdomains_alive(subdomains: list, root: str) -> list:
    results = []
    with ThreadPoolExecutor(max_workers=SUBDOMAIN_WORKERS) as executor:
        futures = {
            executor.submit(_check_one_subdomain, subdomain, root): subdomain
            for subdomain in subdomains
        }
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception:
                results.append({
                    "host": futures[future],
                    "alive": False,
                    "error": "check failed",
                })
    results.sort(key=lambda item: (not item.get("alive"), item.get("host", "")))
    return results


def _check_one_subdomain(host: str, root: str) -> dict:
    info = {
        "host": host,
        "alive": False,
        "http_status": None,
        "ip": None,
        "redirect": None,
    }
    try:
        host = normalize_public_host(host)
        if not _in_scope(host, root):
            info["error"] = "out of scope"
            return info
        addresses = resolve_public_addresses(host)
        info["ip"] = addresses[0]
    except ValueError:
        info["error"] = "target is not a validated public in-scope host"
        return info

    for scheme in ("https", "http"):
        try:
            response = request_public_http(
                f"{scheme}://{host}",
                timeout=SUBDOMAIN_TIMEOUT,
                max_bytes=0,
                method="GET",
            )
            info["alive"] = True
            info["http_status"] = response.status_code
            info["scheme"] = scheme
            info["redirect"] = response.headers.get("location")
            break
        except (OSError, ssl.SSLError, ValueError):
            continue
        except Exception:
            continue
    return info


def _get_ssl_info(host: str, addresses: tuple) -> dict:
    info = {}
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    for address in addresses:
        try:
            with socket.create_connection((address, 443), timeout=10) as raw:
                with context.wrap_socket(raw, server_hostname=host) as connection:
                    cert = connection.getpeercert()
                    if not cert:
                        info["error"] = "certificate details unavailable"
                        return info
                    issuer = dict(item[0] for item in cert.get("issuer", []))
                    subject = dict(item[0] for item in cert.get("subject", []))
                    info["issuer"] = {
                        "commonName": issuer.get("commonName"),
                        "organizationName": issuer.get("organizationName"),
                        "countryName": issuer.get("countryName"),
                    }
                    info["subject"] = {
                        "commonName": subject.get("commonName"),
                        "organizationName": subject.get("organizationName"),
                    }
                    info["not_before"] = cert.get("notBefore")
                    info["not_after"] = cert.get("notAfter")
                    san = [
                        f"{kind}:{value}"
                        for kind, value in cert.get("subjectAltName", [])
                    ]
                    info["san"] = san[:50]
                    info["san_count"] = len(san)
                    return info
        except (OSError, ssl.SSLError, socket.timeout):
            continue
    info["error"] = "no validated address accepted a TLS connection"
    return info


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
    return sorted(str(name).lower().rstrip(".") for name in nameservers)
