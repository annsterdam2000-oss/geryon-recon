"""Shared validation and DNS pinning for public-surface inspection.

Use these modules only on systems/domains you own or are explicitly
authorized to assess. Connections must use the exact public IP addresses
validated for the hostname, rather than resolving the hostname again.
"""
import http.client
import ipaddress
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit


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


def resolve_public_addresses(host: str) -> tuple:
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


# Network requests to user-supplied URLs must use the exact addresses validated
# above. http.client is used deliberately: it does not follow redirects and lets
# us connect to an IP while preserving the original Host header and TLS SNI.
@dataclass(frozen=True)
class PublicHTTPResponse:
    status_code: int
    headers: dict
    content: bytes
    url: str


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port=port, timeout=timeout)
        self._validated_address = address

    def connect(self):
        self.sock = socket.create_connection(
            (self._validated_address, self.port), self.timeout, self.source_address
        )


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(
        self, host: str, port: int, address: str, timeout: float,
        context: ssl.SSLContext,
    ):
        super().__init__(host, port=port, timeout=timeout, context=context)
        self._validated_address = address

    def connect(self):
        raw = socket.create_connection(
            (self._validated_address, self.port), self.timeout, self.source_address
        )
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def request_public_http(
    url: str,
    *,
    method: str = "GET",
    timeout: float = 5,
    max_bytes: int = 65536,
    headers: dict | None = None,
) -> PublicHTTPResponse:
    """Make one bounded HTTP request to a validated public IP.

    Redirects are returned to the caller, never followed automatically.
    Only HTTP(S) on the standard web ports (80/443/8080) is accepted.
    """
    if method not in {"GET", "HEAD"}:
        raise ValueError("only GET and HEAD are allowed")
    if max_bytes < 0 or max_bytes > 20 * 1024 * 1024:
        raise ValueError("invalid response size limit")

    if not isinstance(url, str) or len(url) > 4096:
        raise ValueError("URL must be a string no longer than 4096 characters")
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL must be absolute HTTP or HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL credentials are not allowed")
    if parsed.fragment:
        raise ValueError("URL fragments are not allowed")

    try:
        host = normalize_public_host(parsed.hostname)
        explicit_port = parsed.port
        port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("invalid public HTTP target") from exc
    if port not in {80, 443, 8080}:
        raise ValueError("HTTP target port is not allowed")
    if (scheme == "https" and port == 80) or (scheme == "http" and port == 443):
        raise ValueError("URL scheme and port do not match")

    addresses = resolve_public_addresses(host)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    if any(ord(char) < 32 or ord(char) == 127 for char in path):
        raise ValueError("URL path contains control characters")
    request_headers = {
        "Host": f"[{host}]" if ":" in host else host,
        "Connection": "close",
        "User-Agent": "Geryon-Recon/2.0",
    }
    if port not in {80, 443}:
        request_headers["Host"] += f":{port}"
    for key, value in (headers or {}).items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("HTTP headers must be strings")
        if (
            not key
            or any(not (char.isascii() and (char.isalnum() or char in "-_")) for char in key)
            or key.casefold() in {"host", "connection", "content-length", "transfer-encoding"}
            or any(c in value for c in "\\r\\n")
        ):
            raise ValueError("invalid custom HTTP header")
        request_headers[key] = value

    last_error = None
    for address in addresses:
        connection = None
        try:
            if scheme == "https":
                connection = _PinnedHTTPSConnection(
                    host, port, address, timeout, ssl.create_default_context()
                )
            else:
                connection = _PinnedHTTPConnection(host, port, address, timeout)
            connection.request(method, path, headers=request_headers)
            response = connection.getresponse()
            declared = response.getheader("Content-Length")
            if declared and method != "HEAD" and max_bytes > 0:
                try:
                    if int(declared) > max_bytes:
                        raise ValueError("HTTP response exceeds configured size limit")
                except ValueError as exc:
                    if str(exc).startswith("HTTP response"):
                        raise
            body = response.read(max_bytes + 1) if method != "HEAD" and max_bytes else b""
            if len(body) > max_bytes:
                raise ValueError("HTTP response exceeds configured size limit")
            return PublicHTTPResponse(
                status_code=response.status,
                headers={key.casefold(): value for key, value in response.getheaders()},
                content=body,
                url=url,
            )
        except ValueError:
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            last_error = exc
        finally:
            if connection is not None:
                connection.close()
    raise ValueError("no validated public address could be reached") from last_error
