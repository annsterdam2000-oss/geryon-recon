import importlib
import sys
from pathlib import Path


AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"


def test_agent_registry_adapts_existing_modules_to_versioned_manifests():
    sys.path.insert(0, str(AGENT_DIR))
    try:
        registry_module = importlib.import_module("module_registry")
        registry = registry_module.build_agent_registry()
    finally:
        sys.path.remove(str(AGENT_DIR))
        sys.modules.pop("module_registry", None)

    manifests = {item.name: item for item in registry.list()}

    assert {"domain", "ssh_check", "domain_admin_scan", "http_check"} <= set(manifests)
    assert manifests["domain"].version == "legacy-1.x"
    assert manifests["http_check"].input_schema["required"] == ["target"]
    assert manifests["ssh_check"].safety_profile == "public-data-read-only"
