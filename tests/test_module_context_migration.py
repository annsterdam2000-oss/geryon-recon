from datetime import datetime, timezone
import importlib
import sys
from pathlib import Path

import pytest

from geryon_core import ModuleContext, TargetRef


AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"
_AGENT_MODULE_NAMES = ("module_registry", "modules")


@pytest.fixture
def registry_module(monkeypatch):
    previous = {
        name: module
        for name, module in sys.modules.items()
        if name in _AGENT_MODULE_NAMES or name.startswith("modules.")
    }
    monkeypatch.syspath_prepend(str(AGENT_DIR))
    module = importlib.import_module("module_registry")
    try:
        yield module
    finally:
        for name in tuple(sys.modules):
            if name in _AGENT_MODULE_NAMES or name.startswith("modules."):
                sys.modules.pop(name, None)
        sys.modules.update(previous)


@pytest.fixture
def agent_modules(monkeypatch):
    previous = {
        name: module
        for name, module in sys.modules.items()
        if name == "modules" or name.startswith("modules.")
    }
    monkeypatch.syspath_prepend(str(AGENT_DIR))
    try:
        yield
    finally:
        for name in tuple(sys.modules):
            if name == "modules" or name.startswith("modules."):
                sys.modules.pop(name, None)
        sys.modules.update(previous)


def test_registry_passes_context_to_opted_in_module(monkeypatch, registry_module):
    captured = {}

    def context_handler(context):
        captured["context"] = context
        return {"ok": True}

    context_handler.__geryon_context_api__ = True
    monkeypatch.setitem(registry_module.MODULE_FUNCS, "ip", context_handler)
    registry = registry_module.build_agent_registry()
    context = ModuleContext(
        task_id="ip-context-task",
        agent_id="agent-2",
        target=TargetRef(type="ip", value="203.0.113.10"),
        parameters={"source": "test"},
        attempt=2,
        deadline=datetime(2026, 12, 22, tzinfo=timezone.utc),
    )
    result = registry.execute("ip", context)

    assert result.status == "success"
    assert captured["context"] is context
    manifest = {item.name: item for item in registry.list()}["ip"]
    assert "context-api-v2" in manifest.capabilities


def test_registry_keeps_legacy_string_adapter_for_non_migrated_modules(monkeypatch, registry_module):
    captured = {}

    def legacy_handler(target):
        captured["target"] = target
        return {"ok": True}

    monkeypatch.setitem(registry_module.MODULE_FUNCS, "domain", legacy_handler)
    registry = registry_module.build_agent_registry()
    result = registry.execute(
        "domain",
        ModuleContext(
            task_id="legacy-domain-task",
            agent_id="agent-2",
            target=TargetRef(type="domain", value="example.org"),
        ),
    )

    assert result.status == "success"
    assert captured["target"] == "example.org"


def test_ip_module_extracts_target_from_both_api_shapes(agent_modules):
    from modules.ip import _target_value

    context = ModuleContext(
        task_id="ip-target-task",
        agent_id="agent-2",
        target=TargetRef(type="ip", value="  203.0.113.10  "),
    )
    assert _target_value(context) == "203.0.113.10"
    assert _target_value("  203.0.113.10  ") == "203.0.113.10"
    with pytest.raises(ValueError):
        _target_value("   ")


def test_email_module_extracts_target_from_both_api_shapes(agent_modules):
    from modules.email import _target_value

    context = ModuleContext(
        task_id="email-target-task",
        agent_id="agent-2",
        target=TargetRef(type="email", value="User@example.org"),
    )
    assert _target_value(context) == "User@example.org"
    assert _target_value("User@example.org") == "User@example.org"


def test_registry_marks_email_as_context_api(registry_module):
    registry = registry_module.build_agent_registry()
    manifest = {item.name: item for item in registry.list()}["email"]

    assert "context-api-v2" in manifest.capabilities
