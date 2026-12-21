"""Task lifecycle primitives shared by the server API and tests.

Transitions are deliberately explicit: terminal tasks cannot be silently
reassigned, and every lifecycle event is retained in the task record.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

TASK_STATUSES = frozenset({"pending", "running", "done", "failed", "cancelled"})
TERMINAL_STATUSES = frozenset({"done", "failed", "cancelled"})


class TaskTransitionError(ValueError):
    """Raised when a task lifecycle transition is not allowed."""


def record_task_event(task: dict[str, Any], event: str, *, actor: str = "server",
                      details: dict[str, Any] | None = None,
                      occurred_at: datetime | None = None) -> dict[str, Any]:
    history = task.setdefault("events", [])
    item = {
        "event": event,
        "actor": actor,
        "occurred_at": (occurred_at or datetime.now(timezone.utc)).isoformat(),
        "details": details or {},
    }
    history.append(item)
    if len(history) > 200:
        del history[:-200]
    return item


def transition_task(task: dict[str, Any], new_status: str, *, actor: str = "server",
                    event: str | None = None,
                    details: dict[str, Any] | None = None) -> None:
    if new_status not in TASK_STATUSES:
        raise TaskTransitionError(f"unknown task status: {new_status}")
    old_status = task.get("status", "pending")
    allowed = {
        "pending": {"running", "cancelled"},
        "running": {"pending", "done", "failed", "cancelled"},
        "failed": {"pending"},
        "cancelled": {"pending"},
        "done": set(),
    }
    if new_status == old_status:
        return
    retrying_composite = (
        old_status == "done" and new_status == "pending"
        and actor == "operator" and event == "task:retry_requested"
    )
    if new_status not in allowed.get(old_status, set()) and not retrying_composite:
        raise TaskTransitionError(f"invalid task transition: {old_status} -> {new_status}")
    task["status"] = new_status
    record_task_event(
        task, event or f"status:{old_status}->{new_status}",
        actor=actor, details=details,
    )


def prepare_task_retry(task: dict[str, Any], *, actor: str = "operator",
                       max_attempts: int = 3) -> None:
    if task.get("status") not in {"failed", "cancelled"}:
        raise TaskTransitionError("only failed or cancelled tasks can be retried")
    attempt = int(task.get("attempt", 1))
    if attempt >= 100:
        raise TaskTransitionError("task attempt counter has reached its maximum")
    task["max_attempts"] = max_attempts
    task["attempt"] = min(attempt + 1, max_attempts)
    task["error"] = ""
    task["result"] = None
    task["bot_id"] = None
    task["started_at"] = None
    task["finished_at"] = None
    task["lease_issued_at"] = None
    task["lease_expires_at"] = None
    task["protocol_version"] = task.get("protocol_version", "1")
    transition_task(
        task, "pending", actor=actor, event="task:retry",
        details={"attempt": task["attempt"]},
    )
