import socket
import threading

import pytest

from agent.modules import _scope
from agent.modules.http_check import module_http_check


def test_public_http_rejects_private_targets_and_nonstandard_ports():
    with pytest.raises(ValueError, match="public"):
        _scope.request_public_http("http://127.0.0.1/")
    with pytest.raises(ValueError, match="non-standard"):
        _scope.request_public_http("https://example.test:8443/")
    with pytest.raises(ValueError, match="credentials"):
        _scope.request_public_http("https://user:pass@example.test/")


def test_request_uses_resolved_ip_and_does_not_follow_redirects(monkeypatch):
    client_sock, server_sock = socket.socketpair()
    requested = {}

    def fake_connect(address, timeout):
        requested["address"] = address
        requested["timeout"] = timeout
        return client_sock

    def send_response():
        # Wait until the HTTP client has written its request before replying.
        server_sock.recv(4096)
        server_sock.sendall(
            b"HTTP/1.1 302 Found\r\n"
            b"Location: http://127.0.0.1/private\r\n"
            b"Content-Length: 0\r\n"
            b"Connection: close\r\n\r\n"
        )
        server_sock.close()

    monkeypatch.setattr(
        _scope,
        "resolve_public_addresses",
        lambda host: ("93.184.216.34",),
    )
    monkeypatch.setattr(_scope.socket, "create_connection", fake_connect)
    sender = threading.Thread(target=send_response, daemon=True)
    sender.start()

    response = _scope.request_public_http(
        "http://example.test/profile",
        method="GET",
        timeout=1,
    )
    sender.join(timeout=1)

    assert requested["address"] == ("93.184.216.34", 80)
    assert response["status_code"] == 302
    assert response["headers"]["location"] == "http://127.0.0.1/private"


def test_http_check_reports_redirect_as_unknown_without_following(monkeypatch):
    monkeypatch.setattr(
        "agent.modules.http_check.request_public_http",
        lambda *_args, **_kwargs: {
            "status_code": 302,
            "headers": {"location": "http://127.0.0.1/"},
            "body": b"",
            "too_large": False,
        },
    )
    result = module_http_check({
        "site": "test",
        "url": "https://example.test/profile",
        "found_codes": [200],
        "not_found_codes": [404],
    })
    assert result["status"] == "unknown"
    assert result["http_code"] == 302
    assert result["redirect"] == "http://127.0.0.1/"


def test_domain_module_rejects_private_targets_before_network_calls():
    from agent.modules.domain import module_domain

    result = module_domain("127.0.0.1")
    assert result["error"] == "target must be a public IP address"


def test_public_http_enforces_url_and_response_size_limits(monkeypatch):
    monkeypatch.setattr(
        _scope,
        "resolve_public_addresses",
        lambda host: (_ for _ in ()).throw(AssertionError("DNS must not run")),
    )
    with pytest.raises(ValueError, match="1-4096"):
        _scope.request_public_http("http://example.test/" + "a" * 4090)
    with pytest.raises(ValueError, match="20 MiB"):
        _scope.request_public_http("http://example.test/", max_bytes=20 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="non-standard"):
        _scope.request_public_http("http://example.test:0/")
