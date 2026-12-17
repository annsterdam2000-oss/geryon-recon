import pytest

from geryon_core.legacy import legacy_result_to_envelope


def test_legacy_done_result_is_adapted_without_losing_payload():
    envelope = legacy_result_to_envelope(
        task_id="task-7",
        bot_id="bot-2",
        task_type="domain",
        target="example.org",
        status="done",
        result={"records": [{"type": "A", "value": "93.184.216.34"}]},
    )

    assert envelope.status == "success"
    assert envelope.agent_id == "bot-2"
    assert envelope.target.value == "example.org"
    assert envelope.data["records"][0]["value"] == "93.184.216.34"


def test_legacy_failed_result_keeps_structured_error():
    envelope = legacy_result_to_envelope(
        task_id="task-8",
        bot_id="bot-2",
        task_type="domain",
        target="example.org",
        status="failed",
        error="DNS lookup failed",
    )

    assert envelope.status == "failed"
    assert envelope.errors[0].code == "legacy_error"
    assert envelope.errors[0].message == "DNS lookup failed"


def test_legacy_adapter_rejects_unknown_status():
    with pytest.raises(ValueError, match="unsupported legacy"):
        legacy_result_to_envelope(
            task_id="task-9",
            bot_id="bot-2",
            task_type="domain",
            target="example.org",
            status="pending",
        )



def test_legacy_adapter_preserves_supplied_result_identity_and_timestamp():
    from datetime import datetime, timezone
    from uuid import uuid4

    result_id = uuid4()
    timestamp = datetime(2026, 12, 17, tzinfo=timezone.utc)
    envelope = legacy_result_to_envelope(
        task_id="task-retry",
        bot_id="bot-1",
        task_type="domain",
        target="example.org",
        status="done",
        result={"records": []},
        result_id=result_id,
        created_at=timestamp,
    )
    assert envelope.result_id == result_id
    assert envelope.created_at == timestamp
