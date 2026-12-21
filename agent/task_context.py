"""Build a validated SDK context from a protocol-v2 task envelope."""

from datetime import datetime
from typing import Any

from geryon_core import ModuleContext, TargetRef


def _parse_deadline(value: Any) -> datetime:
    if isinstance(value, datetime):
        deadline = value
    elif isinstance(value, str) and value.strip():
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        deadline = datetime.fromisoformat(normalized)
    else:
        raise ValueError("v2 task envelope is missing lease_expires_at")

    if deadline.tzinfo is None or deadline.utcoffset() is None:
        raise ValueError("lease_expires_at must include a timezone")
    return deadline


def build_module_context(envelope: dict[str, Any], registered_agent_id: str) -> ModuleContext:
    """Validate task ownership and preserve the server-issued lease deadline."""
    if not isinstance(envelope, dict):
        raise ValueError("v2 task envelope must be an object")

    envelope_agent_id = envelope.get("agent_id")
    if not envelope_agent_id or str(envelope_agent_id) != str(registered_agent_id):
        raise ValueError("task envelope agent_id does not match registered agent")

    target_data = envelope.get("target")
    if not isinstance(target_data, dict):
        raise ValueError("v2 task envelope target must be an object")

    return ModuleContext(
        task_id=envelope["task_id"],
        agent_id=str(registered_agent_id),
        target=TargetRef(**target_data),
        parameters=envelope.get("parameters", {}),
        attempt=int(envelope.get("attempt", 1)),
        deadline=_parse_deadline(envelope.get("lease_expires_at")),
    )
