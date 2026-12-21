from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import pytest

from geryon_core import ModuleContext, ModuleManifest, ModuleRegistry


AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"
sys.path.insert(0, str(AGENT_DIR))
try:
    from task_context import build_module_context
finally:
    sys.path.remove(str(AGENT_DIR))


def _envelope(**overrides):
    value = {
        "task_id": "task-123",
        "agent_id": "agent-7",
        "module": "ip",
        "module_version": "legacy-1.x",
        "target": {"type": "ip", "value": "203.0.113.10"},
        "parameters": {"source": "integration-test"},
        "attempt": 2,
        "lease_expires_at": "2026-12-22T12:05:00Z",
    }
    value.update(overrides)
    return value


def test_context_preserves_server_lease_deadline_and_parameters():
    context = build_module_context(_envelope(), "agent-7")

    assert isinstance(context, ModuleContext)
    assert context.task_id == "task-123"
    assert context.agent_id == "agent-7"
    assert context.target.value == "203.0.113.10"
    assert context.parameters == {"source": "integration-test"}
    assert context.attempt == 2
    assert context.deadline == datetime(2026, 12, 22, 12, 5, tzinfo=timezone.utc)


def test_context_accepts_datetime_deadline():
    deadline = datetime(2026, 12, 22, 12, 5, tzinfo=timezone.utc)
    context = build_module_context(_envelope(lease_expires_at=deadline), "agent-7")
    assert context.deadline == deadline


def test_context_rejects_envelope_for_another_agent():
    with pytest.raises(ValueError, match="does not match"):
        build_module_context(_envelope(agent_id="agent-other"), "agent-7")


def test_context_rejects_missing_or_naive_lease_deadline():
    with pytest.raises(ValueError, match="missing lease_expires_at"):
        build_module_context(_envelope(lease_expires_at=None), "agent-7")

    with pytest.raises(ValueError, match="must include a timezone"):
        build_module_context(
            _envelope(lease_expires_at="2026-12-22T12:05:00"),
            "agent-7",
        )


def test_expired_lease_is_rejected_before_module_handler_runs():
    expired = datetime.now(timezone.utc) - timedelta(seconds=1)
    context = build_module_context(
        _envelope(lease_expires_at=expired.isoformat()),
        "agent-7",
    )
    called = []
    registry = ModuleRegistry()
    registry.register(
        ModuleManifest(
            name="ip",
            input_schema={
                "type": "object",
                "required": ["target"],
                "properties": {"target": {"type": "string", "minLength": 1}},
            },
            output_schema={"type": "object"},
        ),
        lambda _context: called.append(True) or {"ok": True},
    )

    outcome = registry.execute("ip", context)

    assert outcome.status == "failed"
    assert outcome.errors[0]["code"] == "deadline_exceeded"
    assert called == []
