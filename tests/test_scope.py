import socket

import pytest

from agent.modules._scope import normalize_public_host, resolve_public_addresses


def test_normalize_public_host_rejects_url_and_private_ip():
    with pytest.raises(ValueError):
        normalize_public_host("https://example.com/path")
    with pytest.raises(ValueError):
        normalize_public_host("127.0.0.1")


def test_normalize_public_host_converts_idna():
    assert normalize_public_host("BÜCHER.example") == "xn--bcher-kva.example"


def test_resolve_public_addresses_returns_pinned_public_ip(monkeypatch):
    def fake_getaddrinfo(host, port, type):
        assert host == "example.test"
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    assert resolve_public_addresses("example.test") == ("93.184.216.34",)


def test_resolve_public_addresses_rejects_mixed_public_and_private(monkeypatch):
    def fake_getaddrinfo(host, port, type):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 0)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ValueError, match="non-public"):
        resolve_public_addresses("example.test")
