from datetime import datetime, timezone

import pytest

from geryon_core import (
    ModuleContext,
    ModuleExecutionError,
    ModuleManifest,
    ModuleRegistry,
    ModuleResult,
    TargetRef,
)


def test_registry_executes_context_aware_handler():
    registry = ModuleRegistry()
    registry.register(
        ModuleManifest(name="demo", version="2.0.0"),
        lambda context: {"echo": context.target.value, "attempt": context.attempt},
    )
    context = ModuleContext(
        task_id="task-1",
        agent_id="agent-1",
        target=TargetRef(type="domain", value="example.org"),
        attempt=2,
    )

    result = registry.execute("demo", context)

    assert isinstance(result, ModuleResult)
    assert result.status == "success"
    assert result.data == {"echo": "example.org", "attempt": 2}


def test_registry_converts_handler_exception_to_structured_failure():
    registry = ModuleRegistry()
    def broken(_context):
        raise RuntimeError("controlled failure")
    registry.register(ModuleManifest(name="broken"), broken)

    result = registry.execute(
        "broken",
        ModuleContext(
            task_id="task-2",
            agent_id="agent-1",
            target=TargetRef(type="domain", value="example.org"),
        ),
    )

    assert result.status == "failed"
    assert result.errors[0]["code"] == "module_execution_error"


def test_registry_rejects_duplicate_and_unknown_modules():
    registry = ModuleRegistry()
    manifest = ModuleManifest(name="demo")
    registry.register(manifest, lambda _context: {})
    with pytest.raises(ModuleExecutionError):
        registry.register(manifest, lambda _context: {})
    with pytest.raises(ModuleExecutionError):
        registry.manifest("missing")


def test_registry_rejects_disabled_module():
    registry = ModuleRegistry()
    with pytest.raises(ModuleExecutionError):
        registry.register(
            ModuleManifest(name="disabled", enabled=False),
            lambda _context: {},
        )


def test_context_requires_timezone_aware_deadline():
    with pytest.raises(ValueError):
        ModuleContext(
            task_id="task-3",
            agent_id="agent-1",
            target=TargetRef(type="domain", value="example.org"),
            deadline=datetime(2026, 12, 17),
        )
