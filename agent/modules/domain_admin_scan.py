"""Low-impact HTTP surface inventory for an explicitly authorized domain.

The module checks a small fixed port/path set, does not authenticate, does
not follow redirects, and never reads response bodies or file contents.
A 200 response is only a candidate signal, not proof of an exposed panel/file.
Target DNS is resolved once per host; all target connections use those
validated public IPs while preserving the hostname for HTTP Host and TLS SNI.
"""
import http.client
import ipaddress
import json
import socket
import ssl
import time

import requests

from ._scope import normalize_public_host, resolve_public_addresses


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
            headers={"User-Agent": "Geryon-Recon/2.0"},
            allow_redirects=False,
            stream=True,
        )
        response.raise_for_status()
        chunks = []
        size = 0
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
            size += len(chunk)
            if size > 5 * 1024 * 1024:
                return []
            chunks.append(chunk)
        payload = json.loads(b"".join(chunks))
        if not isinstance(payload, list):
            return []
        names = set()
        for item in payload:
            for candidate in item.get("name_value", "").splitlines():
                candidate = candidate.strip().lower().lstrip("*.")
                if not candidate:
                    continue
                try:
                    normalized = normalize_public_host(candidate)
                except ValueError:
                    continue
                if _in_scope(normalized, root):
                    names.add(normalized)
        return sorted(names)[:MAX_HOSTS]
    except Exception:
        return []
    finally:
        if "response" in locals():
            response.close()


def _check_port(addresses: tuple, port: int):
    """Return the validated IP that accepted the TCP connection, if any."""
    for address in addresses:
        try:
            with socket.create_connection((address, port), timeout=CONNECT_TIMEOUT):
                return address
        except OSError:
            continue
    return None


def _head_request(host: str, address: str, port: int, path: str) -> dict:
    """Send one HEAD request to a pinned IP, retaining hostname-based TLS SNI."""
    sock = None
    response = None
    try:
        sock = socket.create_connection((address, port), timeout=HTTP_TIMEOUT)
        sock.settimeout(HTTP_TIMEOUT)
        if WEB_PORTS[port] == "https":
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=host)

        host_header = host if port in (80, 443) else f"{host}:{port}"
        request = (
            f"HEAD {path} HTTP/1.1\r\n"
            f"Host: {host_header}\r\n"
            "User-Agent: Geryon-Recon/1.0\r\n"
            "Accept: */*\r\n"
            "Connection: close\r\n\r\n"
        )
        sock.sendall(request.encode("ascii"))
        response = http.client.HTTPResponse(sock)
        response.begin()
        return {
            "path": path,
            "status_code": response.status,
            "candidate": response.status == 200,
            "location": response.getheader("Location"),
            "content_type": response.getheader("Content-Type"),
        }
    finally:
        if response is not None:
            response.close()
        if sock is not None:
            sock.close()


def _check_web_paths(host: str, address: str, port: int) -> list:
    findings = []
    for path in PATHS:
        try:
            findings.append(_head_request(host, address, port, path))
        except (OSError, ssl.SSLError, http.client.HTTPException, UnicodeError) as exc:
            findings.append({"path": path, "error": type(exc).__name__})
        time.sleep(0.15)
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
            if not _in_scope(host, root):
                continue
            try:
                addresses = resolve_public_addresses(host)
            except ValueError:
                continue

            host_result = {"host": host, "open_ports": [], "http": {}}
            for port in PORTS:
                connected_ip = _check_port(addresses, port)
                if connected_ip is not None:
                    host_result["open_ports"].append(port)
                    if port in WEB_PORTS:
                        host_result["http"][str(port)] = _check_web_paths(
                            host, connected_ip, port
                        )
            result["hosts_checked"].append(host_result)
        result["hosts_count"] = len(result["hosts_checked"])
        result["note"] = (
            "HTTP 200 results are candidates only. HEAD response metadata is recorded; "
            "redirects are not followed and response bodies/file contents are not read."
        )
    except Exception as exc:
        result["error"] = str(exc)
    return result
