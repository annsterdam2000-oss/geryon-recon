"""Shared target validation and pinned HTTP transport for public inspection.

Only use these helpers for systems you own or are explicitly authorized to
assess. DNS is resolved once, all returned addresses must be globally routable,
and the actual socket connects to one of those validated IPs. Redirects are
never followed automatically.
"""
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import quote, urlsplit

HTTP_USER_AGENT = "Geryon-Recon/2.0"


def normalize_public_host(value: str) -> str:
    """Validate and normalize a hostname or public IP without connecting."""
    raw = (value or "").strip()
    if not raw or "://" in raw or any(ch in raw for ch in "/?#@"):
        raise ValueError("target must be a hostname or IP address, without URL/path")
    raw = raw.rstrip(".")
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        try:
            host = raw.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise ValueError("invalid hostname") from exc
        if len(host) > 253 or "." not in host:
            raise ValueError("target must be a fully-qualified public hostname")
        labels = host.split(".")
        if any(
            not label
            or len(label) > 63
            or label.startswith("-")
            or label.endswith("-")
            or not all(c.isalnum() or c == "-" for c in label)
            for label in labels
        ):
            raise ValueError("invalid hostname")
        return host

    if not address.is_global:
        raise ValueError("target must be a public IP address")
    return str(address)


def resolve_public_addresses(host: str) -> tuple[str, ...]:
    """Resolve once, reject mixed/private answers, and return pinned IPs."""
    try:
        address = ipaddress.ip_address(host)
        addresses = {str(address)}
    except ValueError:
        try:
            records = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError("hostname did not resolve") from exc
        addresses = {
            str(ipaddress.ip_address(item[4][0]))
            for item in records
        }

    parsed = [ipaddress.ip_address(address) for address in addresses]
    if not parsed or any(not address.is_global for address in parsed):
        raise ValueError("target resolves to a non-public address")
    return tuple(
        str(address)
        for address in sorted(parsed, key=lambda item: (item.version, int(item)))
    )


def request_public_http(
    url: str,
    *,
    method: str = "GET",
    timeout: float = 10,
    max_bytes: int = 0,
) -> dict:
    """Make one bounded HTTP request to a validated public URL, without redirects.

    The socket is opened against a validated IP address, while HTTP Host and
    TLS SNI retain the original hostname. A response body is read only when a
    positive max_bytes limit is supplied.
    """
    if method not in {"GET", "HEAD"}:
        raise ValueError("only GET and HEAD are supported")
    if not isinstance(max_bytes, int) or max_bytes < 0 or max_bytes > 20 * 1024 * 1024:
        raise ValueError("max_bytes must be between 0 and 20 MiB")
    if not isinstance(url, str) or not url.strip() or len(url) > 4096:
        raise ValueError("URL must contain 1-4096 characters")

    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL must use http or https and include a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL credentials are not allowed")
    if parsed.fragment:
        raise ValueError("URL fragments are not allowed")

    host = normalize_public_host(parsed.hostname)
    default_port = 443 if scheme == "https" else 80
    try:
        explicit_port = parsed.port
        port = explicit_port if explicit_port is not None else default_port
    except ValueError as exc:
        raise ValueError("invalid URL port") from exc
    if port != default_port:
        raise ValueError("non-standard URL ports are not allowed")

    path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parsed.query, safe="=&;%:@!$'()*+,-._~/?")
    request_target = path + (f"?{query}" if query else "")
    addresses = resolve_public_addresses(host)
    last_error = None

    for address in addresses:
        sock = None
        response = None
        try:
            sock = socket.create_connection((address, port), timeout=timeout)
            sock.settimeout(timeout)
            if scheme == "https":
                context = ssl.create_default_context()
                sock = context.wrap_socket(sock, server_hostname=host)

            host_header = f"[{host}]" if ":" in host else host
            request = (
                f"{method} {request_target} HTTP/1.1\r\n"
                f"Host: {host_header}\r\n"
                f"User-Agent: {HTTP_USER_AGENT}\r\n"
                "Accept: */*\r\n"
                "Connection: close\r\n\r\n"
            )
            sock.sendall(request.encode("ascii"))
            response = http.client.HTTPResponse(sock)
            response.begin()
            headers = {key.lower(): value for key, value in response.getheaders()}
            content_length = headers.get("content-length")
            too_large = bool(
                max_bytes
                and content_length
                and content_length.isdigit()
                and int(content_length) > max_bytes
            )
            body = b""
            if max_bytes and not too_large:
                body = response.read(max_bytes + 1)
                too_large = len(body) > max_bytes
                if too_large:
                    body = b""
            return {
                "status_code": response.status,
                "headers": headers,
                "body": body,
                "too_large": too_large,
                "address": address,
                "url": url,
            }
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            last_error = exc
        finally:
            if response is not None:
                response.close()
            if sock is not None:
                sock.close()

    raise last_error or OSError("no validated public address could be reached")
