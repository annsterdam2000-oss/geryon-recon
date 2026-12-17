"""Tests for backward-compatible agent registration metadata."""

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
sys.path.insert(0, str(SERVER_DIR))
from models import RegisterReq  # noqa: E402

from geryon_core.contracts import AgentDescriptor
from geryon_core.agents import supports_module


def test_legacy_registration_payload_keeps_v1_defaults():
    request = RegisterReq(hostname="old-agent", modules=["domain", "ssh_check"])
    assert request.protocol_version == "1"
    assert request.agent_version == "1.x"
    assert request.module_versions == {}
    assert request.capabilities == []


def test_v2_registration_accepts_module_versions_and_capabilities():
    request = RegisterReq(
        hostname="new-agent",
        modules=["domain"],
        protocol_version="2",
        agent_version="2.0.0-dev",
        module_versions={"domain": "legacy-1.x"},
        capabilities=["heartbeat", "module-version-advertisement"],
    )
    assert request.protocol_version == "2"
    assert request.module_versions["domain"] == "legacy-1.x"
    assert "heartbeat" in request.capabilities


def test_registration_rejects_unknown_protocol_version():
    with pytest.raises(ValidationError):
        RegisterReq(protocol_version="3")


def test_agent_descriptor_validates_advertised_module_names():
    with pytest.raises(ValidationError):
        AgentDescriptor(agent_id="agent-1", modules={"Bad Module": "1.0"})


def test_agent_descriptor_validates_module_version_length():
    with pytest.raises(ValidationError):
        AgentDescriptor(agent_id="agent-1", modules={"domain": "x" * 33})



def test_legacy_agent_without_module_versions_remains_compatible():
    assert supports_module(["domain"], {}, "domain", "legacy-1.x")


def test_agent_module_version_must_match_catalog():
    assert supports_module(["domain"], {"domain": "legacy-1.x"}, "domain", "legacy-1.x")
    assert not supports_module(["domain"], {"domain": "2.0.0"}, "domain", "legacy-1.x")


def test_agent_cannot_receive_unadvertised_module():
    assert not supports_module(["ssh_check"], {"ssh_check": "legacy-1.x"}, "domain", "legacy-1.x")
