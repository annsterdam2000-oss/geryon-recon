import importlib
import sys
from pathlib import Path

import pytest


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


def test_agent_registry_adapts_existing_modules_to_versioned_manifests(registry_module):
    registry = registry_module.build_agent_registry()
    manifests = {item.name: item for item in registry.list()}

    assert {"domain", "ssh_check", "domain_admin_scan", "http_check"} <= set(manifests)
    assert manifests["domain"].version == "legacy-1.x"
    assert manifests["http_check"].input_schema["required"] == ["target"]
    assert manifests["ssh_check"].safety_profile == "public-data-read-only"


def test_http_adapter_keeps_canonical_target_when_parameter_is_empty(monkeypatch, registry_module):
    from geryon_core import ModuleContext, TargetRef

    captured = {}
    monkeypatch.setitem(
        registry_module.MODULE_FUNCS,
        "http_check",
        lambda task: captured.update(task) or {"ok": True},
    )
    registry = registry_module.build_agent_registry()
    result = registry.execute(
        "http_check",
        ModuleContext(
            task_id="http-adapter-task",
            agent_id="agent-1",
            target=TargetRef(type="legacy", value="https://example.org"),
            parameters={"url": None, "site": "example.org"},
        ),
    )

    assert result.status == "success"
    assert captured["url"] == "https://example.org"
    assert captured["site"] == "example.org"
