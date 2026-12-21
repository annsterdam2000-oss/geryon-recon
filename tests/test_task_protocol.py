"""Protocol-v2 task lease and result endpoint tests."""

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi import HTTPException

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
sys.path.insert(0, str(SERVER_DIR))

from routes import v2 as protocol_routes  # noqa: E402
from routes import agent as agent_routes  # noqa: E402
from state import BOTS, TASKS  # noqa: E402
from geryon_core.contracts import ResultEnvelope, TargetRef  # noqa: E402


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


def setup_function():
    BOTS.clear()
    TASKS.clear()


def test_v2_agent_receives_a_leased_task(monkeypatch):
    monkeypatch.setattr(protocol_routes.db, "save_task", lambda task: None)

    async def no_broadcast(message):
        return None

    monkeypatch.setattr(protocol_routes, "broadcast", no_broadcast)
    monkeypatch.setattr(protocol_routes, "tasks_snapshot", lambda: [])

    BOTS["agent-v2"] = {
        "protocol_version": "2",
        "modules": ["domain"],
        "module_versions": {"domain": "legacy-1.x"},
        "current_task": None,
    }
    TASKS["task-1"] = {
        "task_id": "task-1",
        "task_type": "domain",
        "target": "example.org",
        "status": "pending",
        "bot_id": None,
    }

    response = asyncio.run(protocol_routes.next_agent_task("agent-v2"))
    task = response["task"]

    assert task["protocol_version"] == "2"
    assert task["task_id"] == "task-1"
    assert task["agent_id"] == "agent-v2"
    assert task["module"] == "domain"
    assert task["target"]["value"] == "example.org"
    assert task["attempt"] == 1
    assert TASKS["task-1"]["status"] == "running"


def test_v2_result_is_stored_and_duplicate_retry_is_idempotent(monkeypatch):
    store = MemoryResultStore()
    monkeypatch.setattr(protocol_routes, "result_store", store)
    monkeypatch.setattr(protocol_routes.db, "save_task", lambda task: None)
    monkeypatch.setattr(protocol_routes, "recompute_parents", lambda: None)
    monkeypatch.setattr(protocol_routes, "notify_task_done", lambda task: None)

    async def no_broadcast(message):
        return None

    monkeypatch.setattr(protocol_routes, "broadcast", no_broadcast)

    BOTS["agent-v2"] = {
        "protocol_version": "2",
        "agent_name": "Meepo 2",
        "hostname": "test-host",
        "info": {},
        "modules": ["domain"],
        "module_versions": {"domain": "legacy-1.x"},
        "last_seen": time.time(),
        "current_task": "task-2",
    }
    TASKS["task-2"] = {
        "task_id": "task-2",
        "task_type": "domain",
        "target": "example.org",
        "status": "running",
        "bot_id": "agent-v2",
        "lease_expires_at": 4_000_000_000,
    }
    result = ResultEnvelope(
        task_id="task-2",
        agent_id="agent-v2",
        module="domain",
        module_version="legacy-1.x",
        status="success",
        target=TargetRef(type="legacy", value="example.org"),
        data={"records": []},
    )

    first = asyncio.run(protocol_routes.submit_agent_result("agent-v2", result))
    second = asyncio.run(protocol_routes.submit_agent_result("agent-v2", result))

    assert first == {"ok": True, "duplicate": False}
    assert second == {"ok": True, "duplicate": True}
    assert TASKS["task-2"]["status"] == "done"
    assert len(store.items) == 1


def test_expired_lease_requeues_task_and_increments_attempt(monkeypatch):
    monkeypatch.setattr(protocol_routes.db, "save_task", lambda task: None)
    BOTS["agent-v2"] = {"current_task": "task-3"}
    task = {
        "task_id": "task-3",
        "status": "running",
        "bot_id": "agent-v2",
        "lease_expires_at": 1,
        "attempt": 1,
        "max_attempts": 3,
    }

    expired = protocol_routes._expire_agent_lease("task-3", task, now=2)

    assert expired is True
    assert task["status"] == "pending"
    assert task["bot_id"] is None
    assert task["attempt"] == 2
    assert BOTS["agent-v2"]["current_task"] is None


def test_expired_lease_fails_after_maximum_attempts(monkeypatch):
    monkeypatch.setattr(protocol_routes.db, "save_task", lambda task: None)
    BOTS["agent-v2"] = {"current_task": "task-4"}
    task = {
        "task_id": "task-4",
        "status": "running",
        "bot_id": "agent-v2",
        "lease_expires_at": 1,
        "attempt": 3,
        "max_attempts": 3,
    }

    expired = protocol_routes._expire_agent_lease("task-4", task, now=2)

    assert expired is True
    assert task["status"] == "failed"
    assert task["attempt"] == 3
    assert BOTS["agent-v2"]["current_task"] is None


def test_result_from_previous_attempt_is_rejected(monkeypatch):
    monkeypatch.setattr(protocol_routes, "result_store", MemoryResultStore())
    BOTS["agent-v2"] = {
        "protocol_version": "2",
        "modules": ["domain"],
        "module_versions": {"domain": "legacy-1.x"},
        "current_task": "task-5",
    }
    TASKS["task-5"] = {
        "task_id": "task-5",
        "task_type": "domain",
        "target": "example.org",
        "status": "running",
        "bot_id": "agent-v2",
        "attempt": 2,
        "lease_expires_at": 4_000_000_000,
    }
    stale_result = ResultEnvelope(
        task_id="task-5",
        agent_id="agent-v2",
        module="domain",
        module_version="legacy-1.x",
        status="success",
        attempt=1,
        target=TargetRef(type="legacy", value="example.org"),
        data={"records": []},
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(protocol_routes.submit_agent_result("agent-v2", stale_result))
    assert exc.value.status_code == 409


def test_duplicate_result_recovers_task_state_after_prior_persist(monkeypatch):
    store = MemoryResultStore()
    monkeypatch.setattr(protocol_routes, "result_store", store)
    monkeypatch.setattr(protocol_routes.db, "save_task", lambda task: None)
    monkeypatch.setattr(protocol_routes, "recompute_parents", lambda: None)
    monkeypatch.setattr(protocol_routes, "notify_task_done", lambda task: None)

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(protocol_routes, "broadcast", no_broadcast)
    BOTS["agent-v2"] = {
        "protocol_version": "2",
        "agent_name": "Meepo 3",
        "hostname": "test-host",
        "info": {},
        "modules": ["domain"],
        "module_versions": {"domain": "legacy-1.x"},
        "last_seen": time.time(),
        "current_task": "task-recovery",
    }
    TASKS["task-recovery"] = {
        "task_id": "task-recovery",
        "task_type": "domain",
        "target": "example.org",
        "status": "running",
        "bot_id": "agent-v2",
        "attempt": 1,
        "lease_expires_at": 4_000_000_000,
    }
    result = ResultEnvelope(
        task_id="task-recovery",
        agent_id="agent-v2",
        module="domain",
        module_version="legacy-1.x",
        status="success",
        attempt=1,
        target=TargetRef(type="legacy", value="example.org"),
        data={"recovered": True},
    )
    store.save(result)

    response = asyncio.run(protocol_routes.submit_agent_result("agent-v2", result))

    assert response == {"ok": True, "duplicate": True}
    assert TASKS["task-recovery"]["status"] == "done"


def test_late_heartbeat_cannot_resurrect_expired_lease(monkeypatch):
    monkeypatch.setattr(agent_routes.db, "save_bot", lambda _bot: None)
    monkeypatch.setattr(agent_routes.db, "save_task", lambda task: None)
    monkeypatch.setattr(agent_routes, "recompute_parents", lambda: None)
    monkeypatch.setattr(agent_routes, "bots_snapshot", lambda: [])
    monkeypatch.setattr(agent_routes, "tasks_snapshot", lambda: [])

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(agent_routes, "broadcast", no_broadcast)
    BOTS["agent-late"] = {
        "bot_id": "agent-late",
        "protocol_version": "2",
        "last_seen": time.time(),
        "current_task": "task-late",
    }
    TASKS["task-late"] = {
        "task_id": "task-late",
        "status": "running",
        "bot_id": "agent-late",
        "attempt": 1,
        "max_attempts": 3,
        "lease_expires_at": 1,
    }

    asyncio.run(agent_routes.heartbeat("agent-late"))

    assert TASKS["task-late"]["status"] == "pending"
    assert TASKS["task-late"]["attempt"] == 2
    assert TASKS["task-late"]["bot_id"] is None
    assert BOTS["agent-late"]["current_task"] is None


def test_v2_heartbeat_renews_lease_only_when_half_life_is_reached(monkeypatch):
    saved_tasks = []
    monkeypatch.setattr(agent_routes.time, "time", lambda: 1000.0)
    monkeypatch.setattr(agent_routes.db, "save_bot", lambda _bot: None)
    monkeypatch.setattr(agent_routes.db, "save_task", lambda task: saved_tasks.append(task.copy()))
    monkeypatch.setattr(agent_routes, "_LAST_BOT_PERSIST", {})
    monkeypatch.setattr(agent_routes, "recompute_parents", lambda: None)
    monkeypatch.setattr(agent_routes, "bots_snapshot", lambda: [])
    monkeypatch.setattr(agent_routes, "tasks_snapshot", lambda: [])

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(agent_routes, "broadcast", no_broadcast)
    BOTS["agent-renew"] = {
        "protocol_version": "2",
        "last_seen": 1000.0,
        "current_task": "task-renew",
    }
    TASKS["task-renew"] = {
        "task_id": "task-renew",
        "status": "running",
        "bot_id": "agent-renew",
        "attempt": 1,
        "max_attempts": 3,
        "lease_expires_at": 1100.0,
    }

    asyncio.run(agent_routes.heartbeat("agent-renew"))
    assert TASKS["task-renew"]["lease_expires_at"] == 1100.0
    assert saved_tasks == []

    TASKS["task-renew"]["lease_expires_at"] = 1050.0
    asyncio.run(agent_routes.heartbeat("agent-renew"))
    assert TASKS["task-renew"]["lease_expires_at"] == 1120.0
    assert len(saved_tasks) == 1
