import os
import sys
from pathlib import Path

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import logic
from state import BOTS, TASKS


def setup_function():
    BOTS.clear()
    TASKS.clear()


def test_stale_legacy_agent_requeues_task_with_a_lifecycle_event(monkeypatch):
    monkeypatch.setattr(logic, "BOT_TIMEOUT", 0)
    monkeypatch.setattr(logic.db, "save_task", lambda _task: None)
    monkeypatch.setattr(logic.db, "delete_bot", lambda _bot_id: None)

    BOTS["offline-agent"] = {
        "current_task": "legacy-task",
        "last_seen": 0,
    }
    TASKS["legacy-task"] = {
        "task_id": "legacy-task",
        "status": "running",
        "bot_id": "offline-agent",
        "attempt": 1,
        "started_at": "old",
    }

    logic.cleanup()

    task = TASKS["legacy-task"]
    assert task["status"] == "pending"
    assert task["bot_id"] is None
    assert task["started_at"] is None
    assert task["events"][-1]["event"] == "task:agent_timeout"
    assert BOTS == {}
