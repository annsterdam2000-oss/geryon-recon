import pytest

from agent.modules import _scope


class FakeResponse:
    status = 302

    def __init__(self, body=b"redirect body", location="http://127.0.0.1/private"):
        self.body = body
        self.location = location
        self.read_calls = []

    def getheader(self, name):
        if name.casefold() == "content-length":
            return str(len(self.body))
        return None

    def getheaders(self):
        return [("Location", self.location), ("Content-Length", str(len(self.body)))]

    def read(self, size):
        self.read_calls.append(size)
        return self.body[:size]


class FakeConnection:
    instances = []

    def __init__(self, host, port, address, timeout, *args):
        self.host = host
        self.port = port
        self.address = address
        self.timeout = timeout
        self.request_args = None
        self.response = FakeResponse()
        self.closed = False
        self.instances.append(self)

    def request(self, method, path, headers):
        self.request_args = (method, path, headers)

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def setup_fake_transport(monkeypatch, response=None):
    FakeConnection.instances = []
    monkeypatch.setattr(_scope, "resolve_public_addresses", lambda host: ("93.184.216.34",))
    monkeypatch.setattr(_scope, "_PinnedHTTPConnection", FakeConnection)
    if response is not None:
        original = FakeConnection.__init__

        def init(self, host, port, address, timeout, *args):
            original(self, host, port, address, timeout, *args)
            self.response = response

        monkeypatch.setattr(FakeConnection, "__init__", init)


def test_public_http_pins_resolved_ip_and_does_not_follow_redirects(monkeypatch):
    setup_fake_transport(monkeypatch)

    result = _scope.request_public_http(
        "http://example.test/a?b=1",
        timeout=3,
        max_bytes=32,
    )

    connection = FakeConnection.instances[0]
    method, path, headers = connection.request_args
    assert connection.address == "93.184.216.34"
    assert method == "GET"
    assert path == "/a?b=1"
    assert headers["Host"] == "example.test"
    assert result.status_code == 302
    assert result.headers["location"] == "http://127.0.0.1/private"
    assert result.content == b"redirect body"
    assert connection.closed


def test_public_http_rejects_oversized_response(monkeypatch):
    setup_fake_transport(monkeypatch, FakeResponse(body=b"12345"))

    with pytest.raises(ValueError, match="size limit"):
        _scope.request_public_http("http://example.test/", max_bytes=4)


def test_public_http_status_only_does_not_reject_large_content_length(monkeypatch):
    setup_fake_transport(monkeypatch, FakeResponse(body=b"x" * 10000))

    result = _scope.request_public_http("http://example.test/", max_bytes=0)

    assert result.status_code == 302
    assert result.content == b""
    assert FakeConnection.instances[0].response.read_calls == []


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://user:pass@example.test/",
        "http://127.0.0.1/",
        "http://example.test:9000/",
        "https://example.test:80/",
    ],
)
def test_public_http_rejects_unsafe_url_shapes(monkeypatch, url):
    monkeypatch.setattr(
        _scope,
        "resolve_public_addresses",
        lambda host: (_ for _ in ()).throw(AssertionError("DNS must not run")),
    )
    with pytest.raises(ValueError):
        _scope.request_public_http(url)


def test_custom_headers_cannot_override_host_or_inject_new_lines(monkeypatch):
    setup_fake_transport(monkeypatch)
    with pytest.raises(ValueError, match="invalid custom HTTP header"):
        _scope.request_public_http(
            "http://example.test/",
            headers={"X-Test": "safe\r\nHost: 127.0.0.1"},
        )


def test_domain_subdomain_check_rejects_out_of_scope_before_dns(monkeypatch):
    from agent.modules import domain

    monkeypatch.setattr(
        domain,
        "resolve_public_addresses",
        lambda host: (_ for _ in ()).throw(AssertionError("DNS must not run")),
    )

    result = domain._check_one_subdomain("example.org", "example.com")

    assert result["alive"] is False
    assert result["error"] == "out of scope"
