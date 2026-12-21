"""Проверки клиентской отправки результатов и импорта агента без побочных эффектов."""

import importlib.util
import sys
from pathlib import Path

import pytest
import requests
import secrets


ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
_AGENT_MODULE_NAMES = ("client", "modules", "sysinfo")


@pytest.fixture
def client_module(monkeypatch):
    monkeypatch.setenv("GERYON_API_TOKEN", "agent-client-test-token-0123456789abcdef")
    previous = {
        name: module
        for name, module in sys.modules.items()
        if name in _AGENT_MODULE_NAMES or name.startswith("modules.")
    }
    monkeypatch.syspath_prepend(str(AGENT_DIR))
    spec = importlib.util.spec_from_file_location("geryon_test_agent_client", AGENT_DIR / "client.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        yield module
    finally:
        for name in tuple(sys.modules):
            if name in _AGENT_MODULE_NAMES or name.startswith("modules."):
                sys.modules.pop(name, None)
        sys.modules.update(previous)


def test_result_retry_reuses_identical_envelope(monkeypatch, client_module):
    monkeypatch.setenv("GERYON_API_TOKEN", "agent-client-test-token-0123456789abcdef")
    monkeypatch.setattr(client_module.time, "sleep", lambda _seconds: None)
    sent_payloads = []

    class Response:
        status_code = 200
        text = ""

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {"ok": True}

    def fake_post(_url, *, json, headers, timeout):
        sent_payloads.append(json.copy())
        assert headers["X-API-Key"] == "agent-client-test-token-0123456789abcdef"
        assert timeout == 15
        if len(sent_payloads) == 1:
            raise requests.ConnectionError("temporary network interruption")
        return Response()

    monkeypatch.setattr(client_module.requests, "post", fake_post)
    client = client_module.ServerClient("http://localhost:5555/", ["domain"])
    client.bot_id = "agent-1"

    accepted = client.send_result_v2(
        {
            "_v2": {
                "task_id": "task-1",
                "module": "domain",
                "module_version": "legacy-1.x",
                "attempt": 2,
                "target": {"type": "legacy", "value": "example.org"},
            },
            "_module_warnings": ["limited response"],
        },
        "success",
        {"records": []},
    )

    assert accepted is True
    assert len(sent_payloads) == 2
    assert sent_payloads[0] == sent_payloads[1]
    assert sent_payloads[0]["result_id"] == sent_payloads[1]["result_id"]
    assert sent_payloads[0]["attempt"] == 2
    assert sent_payloads[0]["warnings"] == ["limited response"]


def test_legacy_result_requires_explicit_acknowledgement(monkeypatch, client_module):
    class Response:
        status_code = 200
        text = '{"ok": false, "error": "task already completed"}'

        @staticmethod
        def json():
            return {"ok": False}

    monkeypatch.setattr(client_module.requests, "post", lambda *_args, **_kwargs: Response())
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    client.bot_id = "agent-1"

    assert client.send_result("task-1", "done", {"ok": True}) is False


def test_legacy_result_accepts_positive_acknowledgement(monkeypatch, client_module):
    class Response:
        status_code = 200
        text = '{"ok": true}'

        @staticmethod
        def json():
            return {"ok": True}

    monkeypatch.setattr(client_module.requests, "post", lambda *_args, **_kwargs: Response())
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    client.bot_id = "agent-1"

    assert client.send_result("task-1", "done", {"ok": True}) is True


def test_registration_does_not_retry_permanent_auth_error(monkeypatch, client_module):
    response = requests.Response()
    response.status_code = 401
    error = requests.HTTPError("unauthorized", response=response)

    class FailedResponse:
        def raise_for_status(self):
            raise error

    monkeypatch.setattr(client_module.requests, "post", lambda *_args, **_kwargs: FailedResponse())
    monkeypatch.setattr(client_module.ServerClient, "get_info", lambda _self: {})

    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    with pytest.raises(RuntimeError, match="registration rejected"):
        client.register()


def test_heartbeat_detects_agent_removed_from_server(monkeypatch, client_module):
    class Response:
        status_code = 200
        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {"ok": False, "error": "unknown bot"}

    monkeypatch.setattr(client_module.sysinfo, "collect", lambda: {})
    monkeypatch.setattr(client_module.requests, "post", lambda *_args, **_kwargs: Response())
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    client.bot_id = "old-agent"

    with pytest.raises(client_module.AgentRegistrationError):
        client.heartbeat()


def test_hardware_telemetry_is_throttled_to_thirty_seconds(monkeypatch, client_module):
    calls = []
    posts = []
    clock = {"now": 100.0}

    monkeypatch.setattr(client_module.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(client_module.sysinfo, "collect", lambda: calls.append("collect") or {"cpu": 1})

    class Response:
        status_code = 200

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {"ok": True}

    monkeypatch.setattr(
        client_module.requests,
        "post",
        lambda *_args, **kwargs: posts.append(kwargs) or Response(),
    )
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    client.bot_id = "agent-1"
    client.get_info()

    clock["now"] = 102.0
    client.heartbeat()
    clock["now"] = 131.0
    client.heartbeat()

    assert calls == ["collect", "collect"]
    assert posts[0]["json"] is None
    assert posts[1]["json"] == {"hardware": {"cpu": 1}}


def test_agent_does_not_share_local_username_by_default(monkeypatch, client_module):
    monkeypatch.setattr(client_module.sysinfo, "collect", lambda: {})
    monkeypatch.delenv("GERYON_AGENT_SHARE_USERNAME", raising=False)
    monkeypatch.setattr(client_module.getpass, "getuser", lambda: "local-user")
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    assert client.get_info()["user"] == ""


def test_agent_username_sharing_requires_explicit_opt_in(monkeypatch, client_module):
    monkeypatch.setattr(client_module.sysinfo, "collect", lambda: {})
    monkeypatch.setenv("GERYON_AGENT_SHARE_USERNAME", "true")
    monkeypatch.setattr(client_module.getpass, "getuser", lambda: "local-user")
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    assert client.get_info()["user"] == "local-user"


def test_v2_result_authentication_error_is_not_retried(monkeypatch, client_module):
    class Response:
        status_code = 401
        text = "unauthorized"

    monkeypatch.setattr(
        client_module.requests,
        "post",
        lambda *_args, **_kwargs: Response(),
    )
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    client.bot_id = "agent-1"
    task = {
        "_v2": {
            "task_id": "task-auth",
            "module": "domain",
            "module_version": "legacy-1.x",
            "attempt": 1,
            "target": {"type": "domain", "value": "example.org"},
        }
    }

    with pytest.raises(client_module.AgentAuthenticationError):
        client.send_result_v2(task, "success", {})



def test_v2_result_for_deleted_task_does_not_reregister_agent(monkeypatch, client_module):
    class Response:
        status_code = 404
        text = '{"detail":"Unknown task"}'

        @staticmethod
        def json():
            return {"detail": "Unknown task"}

    monkeypatch.setattr(client_module.requests, "post", lambda *_args, **_kwargs: Response())
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    client.bot_id = "agent-1"
    task = {
        "_v2": {
            "task_id": "deleted-task",
            "module": "domain",
            "module_version": "legacy-1.x",
            "attempt": 1,
            "target": {"type": "legacy", "value": "example.org"},
        }
    }

    assert client.send_result_v2(task, "success", {"ok": True}) is True


def test_v2_result_unknown_agent_404_requests_reregistration(monkeypatch, client_module):
    class Response:
        status_code = 404
        text = '{"detail":"Unknown agent"}'

        @staticmethod
        def json():
            return {"detail": "Unknown agent"}

    monkeypatch.setattr(client_module.requests, "post", lambda *_args, **_kwargs: Response())
    client = client_module.ServerClient("http://localhost:5555", ["domain"])
    client.bot_id = "forgotten-agent"
    task = {
        "_v2": {
            "task_id": "task-1",
            "module": "domain",
            "module_version": "legacy-1.x",
            "attempt": 1,
            "target": {"type": "legacy", "value": "example.org"},
        }
    }

    with pytest.raises(client_module.AgentRegistrationError):
        client.send_result_v2(task, "success", {"ok": True})



def test_agent_client_uses_same_low_entropy_token_policy(client_module):
    assert client_module._is_strong_api_token(secrets.token_hex(32)) is True
    assert client_module._is_strong_api_token("a" * 64) is False
    assert client_module._is_strong_api_token("abc123" * 8) is False
    assert client_module._is_strong_api_token("0123456789abcdef" * 4) is False
    assert client_module._is_strong_api_token(" " * 64) is False



def test_registration_switches_to_issued_agent_token(monkeypatch, client_module):
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        @staticmethod
        def json():
            return {
                "bot_id": "agent-issued",
                "agent_name": "Meepo 1",
                "meepo_num": 1,
                "agent_protocol_version": "2",
                "agent_token": "per-agent-secret",
            }

    monkeypatch.setattr(client_module.ServerClient, "get_info", lambda _self: {})
    monkeypatch.setattr(
        client_module.requests,
        "post",
        lambda url, **kwargs: calls.append((url, kwargs["headers"])) or Response(),
    )
    client = client_module.ServerClient("http://localhost:5555", ["domain"])

    client.register()

    assert calls[0][1] == {"X-API-Key": "agent-client-test-token-0123456789abcdef"}
    assert client.headers == {"X-API-Key": "per-agent-secret"}
    assert client.registration_headers == {"X-API-Key": "agent-client-test-token-0123456789abcdef"}
