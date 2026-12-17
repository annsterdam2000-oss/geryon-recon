"""Проверки клиентской отправки канонических результатов."""

import importlib
import sys
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"


def test_result_retry_reuses_identical_envelope(monkeypatch):
    monkeypatch.setenv("GERYON_API_TOKEN", "agent-client-test-token")
    sys.path.insert(0, str(AGENT_DIR))
    try:
        client_module = importlib.import_module("client")
    finally:
        sys.path.remove(str(AGENT_DIR))

    monkeypatch.setattr(client_module.time, "sleep", lambda _seconds: None)
    sent_payloads = []

    class Response:
        status_code = 200
        text = ""

        @staticmethod
        def raise_for_status():
            return None

    def fake_post(_url, *, json, headers, timeout):
        sent_payloads.append(json.copy())
        assert headers["X-API-Key"] == "agent-client-test-token"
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
