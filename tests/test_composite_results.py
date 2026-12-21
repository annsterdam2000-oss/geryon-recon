import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import logic
from state import TASKS


def setup_function():
    TASKS.clear()


def test_username_task_rejects_url_injection_before_creating_children(monkeypatch):
    monkeypatch.setattr(logic.db, "save_task", lambda _task: None)

    with pytest.raises(ValueError, match="username must be"):
        logic.create_composite_task("username", "profile?host=127.0.0.1")

    assert TASKS == {}


def test_username_aggregate_preserves_unknown_and_error_outcomes(monkeypatch):
    monkeypatch.setattr(logic.db, "save_task", lambda _task: None)
    TASKS.update({
        "parent": {
            "task_id": "parent",
            "task_type": "username",
            "target": "sample",
            "status": "running",
            "subtasks": ["found", "unknown", "failed", "absent"],
        },
        "found": {
            "task_id": "found", "parent_id": "parent", "site": "one",
            "status": "done", "result": {"status": "found"},
        },
        "unknown": {
            "task_id": "unknown", "parent_id": "parent", "site": "two",
            "status": "done", "result": {"status": "unknown", "http_code": 403},
        },
        "failed": {
            "task_id": "failed", "parent_id": "parent", "site": "three",
            "status": "failed", "error": "connection timeout",
        },
        "absent": {
            "task_id": "absent", "parent_id": "parent", "site": "four",
            "status": "done", "result": {"status": "not_found"},
        },
    })

    logic.recompute_parents()
    result = TASKS["parent"]["result"]

    assert TASKS["parent"]["status"] == "done"
    assert result["found_count"] == 1
    assert result["not_found_count"] == 1
    assert result["unknown_count"] == 1
    assert result["error_count"] == 1
    assert {item["site"]: item["status"] for item in result["results"]} == {
        "one": "found",
        "two": "unknown",
        "three": "error",
        "four": "not_found",
    }
