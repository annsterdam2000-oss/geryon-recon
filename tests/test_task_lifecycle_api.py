"""Task lifecycle API tests."""

import asyncio

import pytest
from fastapi import HTTPException
import os
import sys
from pathlib import Path

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from routes import v2  # noqa: E402
from routes import panel as panel_routes  # noqa: E402
from geryon_core.contracts import ResultEnvelope, TargetRef  # noqa: E402
from geryon_core.persistence import SQLiteResultStore  # noqa: E402
from state import BOTS, TASKS  # noqa: E402


def setup_function():
    BOTS.clear()
    TASKS.clear()


def patch_side_effects(monkeypatch):
    monkeypatch.setattr(v2.db, "save_task", lambda task: None)
    monkeypatch.setattr(v2, "recompute_parents", lambda: None)
    monkeypatch.setattr(v2, "tasks_snapshot", lambda: [])
    monkeypatch.setattr(v2, "bots_snapshot", lambda: [])

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(v2, "broadcast", no_broadcast)


def test_cancel_running_task_releases_agent_and_records_event(monkeypatch):
    patch_side_effects(monkeypatch)
    BOTS["agent-1"] = {"current_task": "task-1"}
    TASKS["task-1"] = {
        "task_id": "task-1",
        "status": "running",
        "bot_id": "agent-1",
        "attempt": 1,
    }

    result = asyncio.run(v2.cancel_task("task-1"))

    assert result["cancelled"] == ["task-1"]
    assert TASKS["task-1"]["status"] == "cancelled"
    assert TASKS["task-1"]["bot_id"] is None
    assert BOTS["agent-1"]["current_task"] is None
    assert TASKS["task-1"]["events"][-1]["event"] == "task:cancelled"


def test_retry_failed_task_requeues_with_new_attempt(monkeypatch):
    patch_side_effects(monkeypatch)
    TASKS["task-2"] = {
        "task_id": "task-2",
        "status": "failed",
        "attempt": 3,
        "max_attempts": 3,
        "error": "lease expired",
        "result": {"old": True},
        "target": "example.org",
        "task_type": "domain",
    }

    result = asyncio.run(v2.retry_task("task-2"))

    assert result["requeued"] == ["task-2"]
    assert TASKS["task-2"]["status"] == "pending"
    assert TASKS["task-2"]["attempt"] == 4
    assert TASKS["task-2"]["max_attempts"] == 6
    assert TASKS["task-2"]["result"] is None
    assert TASKS["task-2"]["error"] == ""


def test_pending_task_cannot_be_retried(monkeypatch):
    patch_side_effects(monkeypatch)
    TASKS["task-3"] = {"task_id": "task-3", "status": "pending"}

    try:
        asyncio.run(v2.retry_task("task-3"))
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 409
    else:
        raise AssertionError("pending task must not be retried")


def test_composite_retry_requeues_only_failed_children(monkeypatch):
    patch_side_effects(monkeypatch)
    TASKS["parent"] = {
        "task_id": "parent",
        "task_type": "username",
        "target": "sample",
        "status": "done",
        "subtasks": ["child-failed", "child-done"],
    }
    TASKS["child-failed"] = {
        "task_id": "child-failed",
        "task_type": "http_check",
        "target": "sample",
        "status": "failed",
        "attempt": 2,
        "max_attempts": 3,
        "parent_id": "parent",
    }
    TASKS["child-done"] = {
        "task_id": "child-done",
        "task_type": "http_check",
        "target": "sample",
        "status": "done",
        "attempt": 1,
        "parent_id": "parent",
    }

    result = asyncio.run(v2.retry_task("parent"))

    assert result["requeued"] == ["child-failed"]
    assert TASKS["child-failed"]["status"] == "pending"
    assert TASKS["child-failed"]["attempt"] == 3
    assert TASKS["child-done"]["status"] == "done"
    assert TASKS["parent"]["status"] == "pending"
    assert TASKS["parent"]["events"][-1]["event"] == "task:retry_requested"



def test_composite_retry_validates_all_attempt_limits_before_mutating_children(monkeypatch):
    patch_side_effects(monkeypatch)
    TASKS["parent"] = {
        "task_id": "parent",
        "task_type": "username",
        "target": "sample",
        "status": "done",
        "subtasks": ["child-retryable", "child-maxed"],
    }
    TASKS["child-retryable"] = {
        "task_id": "child-retryable",
        "task_type": "http_check",
        "target": "sample",
        "status": "failed",
        "attempt": 2,
        "max_attempts": 3,
        "parent_id": "parent",
    }
    TASKS["child-maxed"] = {
        "task_id": "child-maxed",
        "task_type": "http_check",
        "target": "sample",
        "status": "failed",
        "attempt": 100,
        "max_attempts": 100,
        "parent_id": "parent",
    }

    with pytest.raises(HTTPException) as exc:
        asyncio.run(v2.retry_task("parent"))

    assert exc.value.status_code == 409
    assert TASKS["child-retryable"]["status"] == "failed"
    assert TASKS["child-retryable"]["attempt"] == 2
    assert TASKS["child-maxed"]["status"] == "failed"
    assert TASKS["parent"]["status"] == "done"



def test_removing_composite_task_also_deletes_canonical_child_results(tmp_path, monkeypatch):
    store = SQLiteResultStore(tmp_path / "panel-delete.sqlite3")
    store.initialize()
    result = ResultEnvelope(
        task_id="child-task",
        agent_id="agent-1",
        module="domain",
        status="success",
        target=TargetRef(type="legacy", value="example.org"),
        data={"records": [{"type": "A", "value": "93.184.216.34"}]},
    )
    store.save(result)

    monkeypatch.setattr(panel_routes, "result_store", store)
    deleted_tasks = []
    monkeypatch.setattr(panel_routes.db, "delete_task", lambda task_id: deleted_tasks.append(task_id))
    monkeypatch.setattr(panel_routes, "bots_snapshot", lambda: [])
    monkeypatch.setattr(panel_routes, "tasks_snapshot", lambda: [])

    async def no_broadcast(_message):
        return None

    monkeypatch.setattr(panel_routes, "broadcast", no_broadcast)
    BOTS["agent-1"] = {"current_task": "child-task"}
    TASKS["parent-task"] = {
        "task_id": "parent-task",
        "status": "running",
        "subtasks": ["child-task"],
    }
    TASKS["child-task"] = {
        "task_id": "child-task",
        "parent_id": "parent-task",
        "status": "running",
        "bot_id": "agent-1",
    }

    response = asyncio.run(panel_routes.remove_task("parent-task"))

    assert response == {"ok": True}
    assert store.list_for_task("child-task") == []
    assert deleted_tasks == ["child-task", "parent-task"]
    assert "parent-task" not in TASKS
    assert "child-task" not in TASKS
    assert BOTS["agent-1"]["current_task"] is None
