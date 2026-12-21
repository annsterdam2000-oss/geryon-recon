"""Сквозные HTTP-проверки протокола 2.0."""

import asyncio
import importlib
import importlib.util
import hashlib
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi import HTTPException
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
from routes import agent as agent_routes  # noqa: E402
from models import RegisterReq, ResultReq  # noqa: E402
from geryon_core.legacy import legacy_result_to_envelope  # noqa: E402
from uuid import NAMESPACE_URL, uuid5  # noqa: E402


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

    def size_results(self, **_filters):
        return sum(len(item.model_dump_json().encode("utf-8")) for item in self.items.values())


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
    monkeypatch.setattr(server_module.result_store, "delete_orphaned_results", lambda: 0)
    monkeypatch.setattr(server_module, "load_from_db", lambda: None)

    agent_secret = "agent-http-secret-issued-once"
    BOTS["agent-http"] = {
        "api_token_hash": hashlib.sha256(agent_secret.encode("utf-8")).hexdigest(),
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

    headers = {"X-API-Key": agent_secret}
    shared_headers = {"X-API-Key": "protocol-test-token-0123456789abcdef"}
    with TestClient(server_module.app) as client:
        unauthorized = client.post("/api/v2/agents/agent-http/tasks/next")
        assert unauthorized.status_code == 401
        shared_key_rejected = client.post(
            "/api/v2/agents/agent-http/tasks/next", headers=shared_headers,
        )
        assert shared_key_rejected.status_code == 401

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



def _patch_legacy_result_route(monkeypatch, store):
    monkeypatch.setattr(agent_routes, "result_store", store)
    monkeypatch.setattr(agent_routes.db, "save_task", lambda _task: None)
    monkeypatch.setattr(agent_routes, "recompute_parents", lambda: None)
    monkeypatch.setattr(agent_routes, "notify_task_done", lambda _task: None)
    monkeypatch.setattr(agent_routes, "bots_snapshot", lambda: [])
    monkeypatch.setattr(agent_routes, "tasks_snapshot", lambda: [])

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(agent_routes, "broadcast", no_broadcast)


def test_legacy_result_duplicate_gets_positive_acknowledgement(monkeypatch):
    BOTS.clear()
    TASKS.clear()
    store = MemoryResultStore()
    _patch_legacy_result_route(monkeypatch, store)
    BOTS["legacy-agent"] = {"current_task": "legacy-task"}
    TASKS["legacy-task"] = {
        "task_id": "legacy-task",
        "task_type": "domain",
        "target": "example.org",
        "status": "running",
        "bot_id": "legacy-agent",
        "attempt": 1,
    }
    request = ResultReq(
        task_id="legacy-task",
        bot_id="legacy-agent",
        status="done",
        result={"records": [{"type": "A", "value": "93.184.216.34"}]},
    )

    first = asyncio.run(agent_routes.result(request))
    second = asyncio.run(agent_routes.result(request))

    assert first == {"ok": True, "duplicate": False}
    assert second == {"ok": True, "duplicate": True}
    assert len(store.items) == 1
    assert TASKS["legacy-task"]["status"] == "done"


def test_legacy_result_recovers_canonical_row_after_restart(monkeypatch):
    BOTS.clear()
    TASKS.clear()
    store = MemoryResultStore()
    _patch_legacy_result_route(monkeypatch, store)

    stable_id = uuid5(NAMESPACE_URL, "geryon-result:recovered-task")
    prior = legacy_result_to_envelope(
        task_id="recovered-task",
        bot_id="previous-agent",
        task_type="domain",
        target="example.org",
        status="done",
        result={"recovered": True},
        result_id=stable_id,
    )
    store.items[str(stable_id)] = prior
    BOTS["replacement-agent"] = {"current_task": "recovered-task"}
    TASKS["recovered-task"] = {
        "task_id": "recovered-task",
        "task_type": "domain",
        "target": "example.org",
        "status": "running",
        "bot_id": "replacement-agent",
        "attempt": 1,
    }

    response = asyncio.run(agent_routes.result(ResultReq(
        task_id="recovered-task",
        bot_id="replacement-agent",
        status="done",
        result={"second_execution": True},
    )))

    assert response == {"ok": True, "duplicate": True}
    assert TASKS["recovered-task"]["status"] == "done"
    assert TASKS["recovered-task"]["result"] == {"recovered": True}
    assert store.items[str(stable_id)].agent_id == "previous-agent"
    assert len(store.items) == 1


def test_legacy_retry_uses_a_new_result_identity_for_each_attempt(monkeypatch):
    BOTS.clear()
    TASKS.clear()
    store = MemoryResultStore()
    _patch_legacy_result_route(monkeypatch, store)

    first_id = uuid5(NAMESPACE_URL, "geryon-result:retry-task")
    first_attempt = legacy_result_to_envelope(
        task_id="retry-task",
        bot_id="previous-agent",
        task_type="domain",
        target="example.org",
        status="failed",
        error="temporary DNS failure",
        result_id=first_id,
    )
    store.items[str(first_id)] = first_attempt

    BOTS["retry-agent"] = {"current_task": "retry-task"}
    TASKS["retry-task"] = {
        "task_id": "retry-task",
        "task_type": "domain",
        "target": "example.org",
        "status": "running",
        "bot_id": "retry-agent",
        "attempt": 2,
    }

    response = asyncio.run(agent_routes.result(ResultReq(
        task_id="retry-task",
        bot_id="retry-agent",
        status="done",
        result={"retry_succeeded": True},
    )))

    second_id = uuid5(NAMESPACE_URL, "geryon-result:retry-task:attempt:2")
    assert response == {"ok": True, "duplicate": False}
    assert TASKS["retry-task"]["status"] == "done"
    assert TASKS["retry-task"]["result"] == {"retry_succeeded": True}
    assert str(second_id) in store.items
    assert str(first_id) in store.items
    assert len(store.items) == 2



def test_result_listing_rejects_pages_over_the_response_byte_budget(monkeypatch):
    store = MemoryResultStore()
    monkeypatch.setattr(v2, "result_store", store)
    monkeypatch.setattr(v2, "MAX_RESULT_PAGE_BYTES", 1)
    monkeypatch.setattr(store, "size_results", lambda **_filters: 2)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(v2.list_results(limit=100, offset=0))

    assert getattr(exc.value, "status_code", None) == 413



def test_legacy_agent_cannot_claim_a_task_already_pinned_to_protocol_v2():
    BOTS.clear()
    TASKS.clear()
    BOTS["legacy-agent"] = {
        "protocol_version": "1",
        "modules": ["domain"],
        "module_versions": {"domain": "legacy-1.x"},
        "current_task": None,
    }
    TASKS["v2-task"] = {
        "task_id": "v2-task",
        "task_type": "domain",
        "target": "example.org",
        "status": "pending",
        "protocol_version": "2",
    }

    assert agent_routes._find_task_for_bot("legacy-agent") is None
    assert TASKS["v2-task"]["status"] == "pending"


def test_v2_task_cannot_be_completed_through_legacy_result_endpoint():
    BOTS.clear()
    TASKS.clear()
    BOTS["v2-agent"] = {"protocol_version": "2", "current_task": "v2-task"}
    TASKS["v2-task"] = {
        "task_id": "v2-task",
        "task_type": "domain",
        "target": "example.org",
        "status": "running",
        "protocol_version": "2",
        "bot_id": "v2-agent",
        "attempt": 1,
    }

    response = asyncio.run(agent_routes.result(ResultReq(
        task_id="v2-task",
        bot_id="v2-agent",
        status="done",
        result={"forged_legacy_result": True},
    )))

    assert response["ok"] is False
    assert "v2 result endpoint" in response["error"]
    assert TASKS["v2-task"]["status"] == "running"



def test_v2_registration_issues_unique_token_and_persists_only_hash(monkeypatch):
    BOTS.clear()
    TASKS.clear()
    monkeypatch.setattr(agent_routes, "next_meepo_num", lambda: 7)
    monkeypatch.setattr(agent_routes.db, "save_bot", lambda _bot: None)
    monkeypatch.setattr(agent_routes, "bots_snapshot", lambda: [])

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(agent_routes, "broadcast", no_broadcast)
    response = asyncio.run(agent_routes.register(RegisterReq(
        hostname="test-host",
        os="Linux",
        user="",
        modules=["domain"],
        protocol_version="2",
        agent_version="2.0.0-dev",
        module_versions={"domain": "legacy-1.x"},
        capabilities=["task-envelope-v2"],
    )))

    agent_id = response["bot_id"]
    issued_token = response["agent_token"]
    assert isinstance(issued_token, str) and len(issued_token) >= 40
    assert BOTS[agent_id]["api_token_hash"] == hashlib.sha256(issued_token.encode("utf-8")).hexdigest()
    assert issued_token not in str(BOTS[agent_id])
    assert "api_token_hash" not in str(agent_routes.bots_snapshot())


def test_v2_heartbeat_rejects_shared_key_and_accepts_agent_key(monkeypatch):
    BOTS.clear()
    TASKS.clear()
    agent_secret = "heartbeat-agent-secret-issued-once"
    BOTS["heartbeat-agent"] = {
        "api_token_hash": hashlib.sha256(agent_secret.encode("utf-8")).hexdigest(),
        "protocol_version": "2",
        "hostname": "test-host",
        "info": {},
        "modules": ["domain"],
        "module_versions": {"domain": "legacy-1.x"},
        "current_task": None,
        "last_seen": time.time(),
    }
    monkeypatch.setattr(agent_routes.db, "save_bot", lambda _bot: None)
    monkeypatch.setattr(agent_routes, "bots_snapshot", lambda: [])
    monkeypatch.setattr(agent_routes, "tasks_snapshot", lambda: [])

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(agent_routes, "broadcast", no_broadcast)
    shared_headers = {"X-API-Key": "protocol-test-token-0123456789abcdef"}
    agent_headers = {"X-API-Key": agent_secret}

    with TestClient(server_module.app) as client:
        rejected = client.post("/heartbeat/heartbeat-agent", headers=shared_headers)
        assert rejected.status_code == 401
        accepted = client.post("/heartbeat/heartbeat-agent", headers=agent_headers)
        assert accepted.status_code == 200
        assert accepted.json()["ok"] is True
