"""Shared validation and DNS pinning for public-surface inspection.

Use these modules only on systems/domains you own or are explicitly
authorized to assess. Connections must use the exact public IP addresses
validated for the hostname, rather than resolving the hostname again.
"""
import ipaddress
import socket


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
