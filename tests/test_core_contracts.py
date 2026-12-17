from datetime import datetime, timezone
from uuid import UUID

import pytest
from pydantic import ValidationError

from geryon_core import (
    AgentDescriptor,
    ModuleCatalog,
    ModuleManifest,
    ModuleRegistrationError,
    ResultEnvelope,
    TargetRef,
    TaskEnvelope,
)


def test_result_envelope_generates_id_and_utc_timestamp():
    result = ResultEnvelope(
        task_id="task-1",
        agent_id="agent-1",
        module="domain",
        status="success",
        target=TargetRef(type="domain", value="example.org"),
        data={"records": []},
    )

    assert isinstance(result.result_id, UUID)
    assert result.created_at.tzinfo is not None
    assert result.model_dump(mode="json")["schema_version"] == "1"


def test_result_envelope_rejects_naive_timestamp():
    with pytest.raises(ValidationError):
        ResultEnvelope(
            task_id="task-1",
            agent_id="agent-1",
            module="domain",
            status="success",
            created_at=datetime(2026, 1, 1),
            target=TargetRef(type="domain", value="example.org"),
        )


def test_contract_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        TargetRef(type="domain", value="example.org", owner="someone")


def test_catalog_rejects_duplicate_and_lists_deterministically():
    catalog = ModuleCatalog()
    domain = ModuleManifest(name="domain", version="2.0.0")
    ssh = ModuleManifest(name="ssh_check", version="1.4.0")
    catalog.register(ssh)
    catalog.register(domain)

    assert [item.name for item in catalog.list()] == ["domain", "ssh_check"]
    with pytest.raises(ModuleRegistrationError):
        catalog.register(domain)


def test_catalog_matches_exact_agent_module_versions():
    catalog = ModuleCatalog([
        ModuleManifest(name="domain", version="2.0.0"),
        ModuleManifest(name="ssh_check", version="1.4.0"),
        ModuleManifest(name="http_check", version="1.0.0", enabled=False),
    ])
    agent = AgentDescriptor(
        agent_id="agent-1",
        modules={"domain": "2.0.0", "ssh_check": "1.3.0"},
    )

    assert [item.name for item in catalog.compatible_with(agent.modules)] == [
        "domain"
    ]


def test_task_envelope_contains_versioned_lease_and_attempt_metadata():
    from datetime import timedelta

    issued = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    task = TaskEnvelope(
        task_id="task-2",
        agent_id="agent-2",
        module="domain",
        module_version="legacy-1.x",
        target=TargetRef(type="domain", value="example.org"),
        issued_at=issued,
        lease_expires_at=issued + timedelta(seconds=120),
        attempt=2,
        max_attempts=3,
    )
    payload = task.model_dump(mode="json")
    assert payload["protocol_version"] == "2"
    assert payload["attempt"] == 2
    assert payload["max_attempts"] == 3
    assert payload["target"]["value"] == "example.org"


def test_task_envelope_rejects_expired_at_issue_time():
    issued = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(ValidationError):
        TaskEnvelope(
            task_id="task-3",
            agent_id="agent-2",
            module="domain",
            module_version="legacy-1.x",
            target=TargetRef(type="domain", value="example.org"),
            issued_at=issued,
            lease_expires_at=issued,
        )


def test_task_envelope_rejects_attempt_above_maximum():
    from datetime import timedelta

    issued = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(ValidationError):
        TaskEnvelope(
            task_id="task-4",
            agent_id="agent-2",
            module="domain",
            module_version="legacy-1.x",
            target=TargetRef(type="domain", value="example.org"),
            issued_at=issued,
            lease_expires_at=issued + timedelta(seconds=120),
            attempt=4,
            max_attempts=3,
        )
