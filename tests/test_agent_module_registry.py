import sys
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"
sys.path.insert(0, str(AGENT_DIR))

from module_registry import build_agent_registry  # noqa: E402


def test_agent_registry_adapts_existing_modules_to_versioned_manifests():
    registry = build_agent_registry()
    manifests = {item.name: item for item in registry.list()}

    assert {"domain", "ssh_check", "domain_admin_scan", "http_check"} <= set(manifests)
    assert manifests["domain"].version == "legacy-1.x"
    assert manifests["http_check"].input_schema["required"] == ["target"]
    assert manifests["ssh_check"].safety_profile == "public-data-read-only"
