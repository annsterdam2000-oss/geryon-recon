"""Low-impact HTTP surface inventory for an explicitly authorized domain.

The module checks a small fixed port/path set, does not authenticate, does
not follow redirects, and never reads response bodies or file contents.
A 200 response is only a candidate signal, not proof of an exposed panel/file.
"""
import ipaddress
import socket
import time

import requests

from ._scope import normalize_public_host


PORTS = (80, 443, 8080, 22, 3306)
WEB_PORTS = {80: "http", 443: "https", 8080: "http"}
MAX_HOSTS = 20
CONNECT_TIMEOUT = 2
HTTP_TIMEOUT = 4
PATHS = (
    "/admin",
    "/login",
    "/dashboard",
    "/.env",
    "/.git/config",
)


def _in_scope(host: str, root: str) -> bool:
    return host == root or host.endswith("." + root)


def _discover_subdomains(root: str) -> list:
    """Read certificate-transparency names, then strictly constrain scope."""
    try:
        response = requests.get(
            "https://crt.sh/",
            params={"q": f"%.{root}", "output": "json"},
            timeout=10,
            headers={"User-Agent": "Geryon-Recon/1.0"},
        )
        response.raise_for_status()
        names = set()
        for item in response.json():
            for candidate in item.get("name_value", "").splitlines():
                candidate = candidate.strip().lower().lstrip("*.")
                if candidate and _in_scope(candidate, root):
                    names.add(candidate)
        return sorted(names)[:MAX_HOSTS]
    except Exception:
        return []


def _public_host(host: str) -> bool:
    try:
        records = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        addresses = {ipaddress.ip_address(item[4][0]) for item in records}
        return bool(addresses) and all(addr.is_global for addr in addresses)
    except (OSError, ValueError):
        return False


def _check_port(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT):
            return True
    except OSError:
        return False


def _check_web_paths(host: str, port: int) -> list:
    scheme = WEB_PORTS[port]
    findings = []
    session = requests.Session()
    session.headers.update({"User-Agent": "Geryon-Recon/1.0"})
    try:
        for path in PATHS:
            try:
                response = session.head(
                    f"{scheme}://{host}:{port}{path}",
                    timeout=HTTP_TIMEOUT,
                    allow_redirects=False,
                )
                code = response.status_code
                findings.append({
                    "path": path,
                    "status_code": code,
                    "candidate": code == 200,
                    "location": response.headers.get("Location"),
                    "content_type": response.headers.get("Content-Type"),
                })
            except requests.RequestException as exc:
                findings.append({"path": path, "error": type(exc).__name__})
            time.sleep(0.15)
    finally:
        session.close()
    return findings


def module_domain_admin_scan(target: str) -> dict:
    """Inventory limited public ports and HTTP response metadata for a domain."""
    result = {"target": target, "hosts_checked": [], "scope": "public-domain-only"}
    try:
        root = normalize_public_host(target)
        try:
            ipaddress.ip_address(root)
        except ValueError:
            pass
        else:
            raise ValueError("domain_admin_scan requires a hostname, not an IP address")

        candidates = sorted(set([root] + _discover_subdomains(root)))[:MAX_HOSTS]
        for host in candidates:
            if not _in_scope(host, root) or not _public_host(host):
                continue
            host_result = {"host": host, "open_ports": [], "http": {}}
            for port in PORTS:
                if _check_port(host, port):
                    host_result["open_ports"].append(port)
                    if port in WEB_PORTS:
                        host_result["http"][str(port)] = _check_web_paths(host, port)
            result["hosts_checked"].append(host_result)
        result["hosts_count"] = len(result["hosts_checked"])
        result["note"] = (
            "HTTP 200 results are candidates only. HEAD response metadata is recorded; "
            "redirects are not followed and response bodies/file contents are not read."
        )
    except Exception as exc:
        result["error"] = str(exc)
    return result
