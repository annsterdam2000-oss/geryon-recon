"""Compatibility adapters for payloads emitted by 1.x agents."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from .contracts import ResultEnvelope, ResultError, TargetRef


def legacy_result_to_envelope(
    *,
    task_id: str,
    bot_id: str,
    task_type: str,
    target: str,
    status: str,
    result: dict[str, Any] | None = None,
    error: str = "",
    module_version: str = "legacy",
    result_id: UUID | None = None,
    created_at: datetime | None = None,
) -> ResultEnvelope:
    """Translate a 1.x result payload without changing its original data.

    The adapter explicitly maps the old done/failed status vocabulary.
    Unknown states are rejected instead of guessed.
    """
    status_map = {"done": "success", "failed": "failed"}
    if status not in status_map:
        raise ValueError(f"unsupported legacy result status: {status}")

    errors = []
    if error:
        errors.append(ResultError(code="legacy_error", message=error))

    return ResultEnvelope(
        result_id=result_id or uuid4(),
        created_at=created_at or datetime.now(timezone.utc),
        task_id=task_id,
        agent_id=bot_id,
        module=task_type,
        module_version=module_version,
        status=status_map[status],
        target=TargetRef(type="legacy", value=target),
        data=result or {},
        errors=errors,
    )
