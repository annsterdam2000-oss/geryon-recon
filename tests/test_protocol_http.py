"""Сквозные HTTP-проверки протокола 2.0."""

import importlib
import importlib.util
import os
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = ROOT / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

server_spec = importlib.util.spec_from_file_location(
    "geryon_server_app",
    SERVER_DIR / "server.py",
)
server_module = importlib.util.module_from_spec(server_spec)
server_spec.loader.exec_module(server_module)
from state import BOTS, TASKS  # noqa: E402
from routes import v2  # noqa: E402


class MemoryResultStore:
    def __init__(self):
        self.items = {}

    def get(self, result_id):
        return self.items.get(result_id)

    def save(self, result):
        key = str(result.result_id)
        existing = self.items.get(key)
        if existing is not None and existing != result:
            raise ValueError("result conflict")
        self.items[key] = result
        return existing is None

    def count_results(self, **_filters):
        return len(self.items)

    def list_results(self, **_filters):
        return list(self.items.values())


def test_http_protocol_v2_task_to_canonical_result(monkeypatch):
    """Проверяет реальный HTTP-маршрут от выдачи задачи до сохранения результата."""
    BOTS.clear()
    TASKS.clear()
    store = MemoryResultStore()
    monkeypatch.setattr(v2, "result_store", store)
    monkeypatch.setattr(v2.db, "save_task", lambda _task: None)
    monkeypatch.setattr(v2, "recompute_parents", lambda: None)
    monkeypatch.setattr(v2, "notify_task_done", lambda _task: None)

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(v2, "broadcast", no_broadcast)
    monkeypatch.setattr(server_module.db, "init_db", lambda: None)
    monkeypatch.setattr(server_module.result_store, "initialize", lambda: None)
    monkeypatch.setattr(server_module, "load_from_db", lambda: None)

    BOTS["agent-http"] = {
        "protocol_version": "2",
        "agent_version": "2.0.0-dev",
        "modules": ["domain"],
        "module_versions": {"domain": "legacy-1.x"},
        "capabilities": ["task-envelope-v2", "result-envelope-v2"],
        "current_task": None,
        "last_seen": time.time(),
        "hostname": "test-host",
        "info": {},
    }
    TASKS["http-task"] = {
        "task_id": "http-task",
        "task_type": "domain",
        "target": "example.org",
        "status": "pending",
        "bot_id": None,
    }

    headers = {"X-API-Key": "protocol-test-token-0123456789abcdef"}
    with TestClient(server_module.app) as client:
        unauthorized = client.post("/api/v2/agents/agent-http/tasks/next")
        assert unauthorized.status_code == 401

        leased = client.post(
            "/api/v2/agents/agent-http/tasks/next",
            headers=headers,
        )
        assert leased.status_code == 200
        task = leased.json()["task"]
        assert task["task_id"] == "http-task"
        assert task["protocol_version"] == "2"
        assert task["target"]["value"] == "example.org"

        payload = {
            "schema_version": "1",
            "result_id": "f1e8c66c-48d4-4c32-97ce-1f6ec0f7a9f1",
            "task_id": "http-task",
            "agent_id": "agent-http",
            "module": "domain",
            "module_version": "legacy-1.x",
            "status": "success",
            "created_at": "2026-12-17T12:00:00Z",
            "attempt": task["attempt"],
            "target": task["target"],
            "data": {"records": [{"name": "example.org"}]},
            "sources": [],
            "errors": [],
            "warnings": [],
        }
        wrong_target = {**payload, "target": {"type": "person", "value": "example.org"}}
        rejected_target = client.post(
            "/api/v2/agents/agent-http/results",
            json=wrong_target,
            headers=headers,
        )
        assert rejected_target.status_code == 422

        submitted = client.post(
            "/api/v2/agents/agent-http/results",
            json=payload,
            headers=headers,
        )
        assert submitted.status_code == 200
        assert submitted.json() == {"ok": True, "duplicate": False}
        assert TASKS["http-task"]["status"] == "done"
        assert len(store.items) == 1

        duplicate = client.post(
            "/api/v2/agents/agent-http/results",
            json=payload,
            headers=headers,
        )
        assert duplicate.status_code == 200
        assert duplicate.json() == {"ok": True, "duplicate": True}

        oversized = client.post(
            "/task",
            content=b"x" * (server_module.MAX_REQUEST_BODY_BYTES + 1),
            headers=headers,
        )
        assert oversized.status_code == 413
