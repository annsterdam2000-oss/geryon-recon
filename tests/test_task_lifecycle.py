import pytest

from geryon_core.task_lifecycle import (
    TaskTransitionError,
    prepare_task_retry,
    transition_task,
)


def test_running_task_can_be_cancelled_and_event_is_recorded():
    task = {"task_id": "task-1", "status": "running"}
    transition_task(task, "cancelled", actor="operator")
    assert task["status"] == "cancelled"
    assert task["events"][-1]["actor"] == "operator"


def test_completed_task_cannot_be_reopened():
    task = {"task_id": "task-2", "status": "done"}
    with pytest.raises(TaskTransitionError):
        transition_task(task, "pending")


def test_failed_task_can_be_retried_with_attempt_increment():
    task = {
        "task_id": "task-3",
        "status": "failed",
        "attempt": 3,
        "max_attempts": 3,
        "error": "timeout",
        "result": {"partial": True},
    }
    prepare_task_retry(task, max_attempts=6)
    assert task["status"] == "pending"
    assert task["attempt"] == 4
    assert task["error"] == ""
    assert task["result"] is None
    assert task["events"][-1]["event"] == "task:retry"


def test_pending_task_cannot_be_manually_retried():
    task = {"task_id": "task-4", "status": "pending"}
    with pytest.raises(TaskTransitionError):
        prepare_task_retry(task)


def test_retry_rejects_attempt_counter_overflow_without_mutating_task():
    task = {
        "task_id": "task-5",
        "status": "failed",
        "attempt": 100,
        "max_attempts": 100,
        "error": "lease expired",
    }
    before = dict(task)

    with pytest.raises(TaskTransitionError, match="counter has reached its maximum"):
        prepare_task_retry(task, max_attempts=100)

    assert task == before
