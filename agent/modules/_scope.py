"""Shared scope checks for low-impact public-surface inspection.

Use these modules only on systems/domains you own or are explicitly
authorized to assess. Private, loopback, link-local and reserved targets
are rejected to prevent accidental internal-network probing.
"""
import ipaddress
import socket


def normalize_public_host(value: str) -> str:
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
        if any(not label or len(label) > 63 or label.startswith("-")
               or label.endswith("-") or not all(c.isalnum() or c == "-" for c in label)
               for label in labels):
            raise ValueError("invalid hostname")
        try:
            records = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError("hostname did not resolve") from exc
        addresses = {ipaddress.ip_address(item[4][0]) for item in records}
        if not addresses or any(not addr.is_global for addr in addresses):
            raise ValueError("target resolves to a non-public address")
        return host

    if not address.is_global:
        raise ValueError("target must be a public IP address")
    return str(address)
