from datetime import datetime, timezone
import importlib
import sys
from pathlib import Path

import pytest

from geryon_core import ModuleContext, TargetRef


AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"


def _load_agent_registry_module():
    sys.path.insert(0, str(AGENT_DIR))
    module = importlib.import_module("module_registry")
    return module


def test_registry_passes_context_to_opted_in_module(monkeypatch):
    registry_module = _load_agent_registry_module()
    captured = {}

    def context_handler(context):
        captured["context"] = context
        return {"ok": True}

    context_handler.__geryon_context_api__ = True
    monkeypatch.setitem(registry_module.MODULE_FUNCS, "ip", context_handler)
    try:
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
    finally:
        sys.path.remove(str(AGENT_DIR))
        sys.modules.pop("module_registry", None)

    assert result.status == "success"
    assert captured["context"] is context
    manifest = {item.name: item for item in registry.list()}["ip"]
    assert "context-api-v2" in manifest.capabilities


def test_registry_keeps_legacy_string_adapter_for_non_migrated_modules(monkeypatch):
    registry_module = _load_agent_registry_module()
    captured = {}

    def legacy_handler(target):
        captured["target"] = target
        return {"ok": True}

    monkeypatch.setitem(registry_module.MODULE_FUNCS, "domain", legacy_handler)
    try:
        registry = registry_module.build_agent_registry()
        result = registry.execute(
            "domain",
            ModuleContext(
                task_id="legacy-domain-task",
                agent_id="agent-2",
                target=TargetRef(type="domain", value="example.org"),
            ),
        )
    finally:
        sys.path.remove(str(AGENT_DIR))
        sys.modules.pop("module_registry", None)

    assert result.status == "success"
    assert captured["target"] == "example.org"


def test_ip_module_extracts_target_from_both_api_shapes(monkeypatch):
    sys.path.insert(0, str(AGENT_DIR))
    try:
        from modules.ip import _target_value
    finally:
        sys.path.remove(str(AGENT_DIR))

    context = ModuleContext(
        task_id="ip-target-task",
        agent_id="agent-2",
        target=TargetRef(type="ip", value="  203.0.113.10  "),
    )
    assert _target_value(context) == "203.0.113.10"
    assert _target_value("  203.0.113.10  ") == "203.0.113.10"
    with pytest.raises(ValueError):
        _target_value("   ")


def test_email_module_extracts_target_from_both_api_shapes():
    sys.path.insert(0, str(AGENT_DIR))
    try:
        from modules.email import _target_value
    finally:
        sys.path.remove(str(AGENT_DIR))

    context = ModuleContext(
        task_id="email-target-task",
        agent_id="agent-2",
        target=TargetRef(type="email", value="User@example.org"),
    )
    assert _target_value(context) == "User@example.org"
    assert _target_value("User@example.org") == "User@example.org"


def test_registry_marks_email_as_context_api(monkeypatch):
    registry_module = _load_agent_registry_module()
    try:
        registry = registry_module.build_agent_registry()
        manifest = {item.name: item for item in registry.list()}["email"]
    finally:
        sys.path.remove(str(AGENT_DIR))
        sys.modules.pop("module_registry", None)

    assert "context-api-v2" in manifest.capabilities
