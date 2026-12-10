"""Read-only SSH banner and negotiated host-key fingerprint inspection."""
import base64
import hashlib
import socket

import paramiko

from ._scope import normalize_public_host, resolve_public_addresses


SSH_PORT = 22
SSH_TIMEOUT = 6


def module_ssh_check(target: str) -> dict:
    """Inspect the SSH service on a public host; no authentication is attempted."""
    result = {"target": target, "port": SSH_PORT, "service": "ssh"}
    transport = None
    sock = None
    try:
        host = normalize_public_host(target)
        result["target"] = host
        addresses = resolve_public_addresses(host)

        last_error = None
        for address in addresses:
            try:
                sock = socket.create_connection((address, SSH_PORT), timeout=SSH_TIMEOUT)
                break
            except OSError as exc:
                last_error = exc
        if sock is None:
            raise last_error or OSError("no validated address could be reached")

        transport = paramiko.Transport(sock)
        transport.start_client(timeout=SSH_TIMEOUT)

        result["banner"] = transport.remote_version or None
        key = transport.get_remote_server_key()
        key_bytes = key.asbytes()
        digest = base64.b64encode(hashlib.sha256(key_bytes).digest()).decode("ascii").rstrip("=")
        result["host_key"] = {
            "type": key.get_name(),
            "fingerprint_sha256": f"SHA256:{digest}",
        }
        result["status"] = "reachable"
        result["note"] = (
            "Fingerprint is for the host key negotiated during this connection; "
            "it is not a list of every key or algorithm supported by the server."
        )
    except (OSError, socket.timeout) as exc:
        result["status"] = "unreachable"
        result["error"] = str(exc) or "connection failed"
    except Exception as exc:
        result["status"] = "error"
        result["error"] = str(exc)
    finally:
        if transport is not None:
            transport.close()
        elif sock is not None:
            sock.close()
    return result
