import pytest
from pydantic import ValidationError

from geryon_core.contracts import ResultEnvelope, TargetRef
from server.models import HeartbeatReq, RegisterReq, ResultReq


def test_canonical_result_data_has_a_size_limit():
    with pytest.raises(ValidationError, match="1 MB"):
        ResultEnvelope(
            task_id="task-1",
            agent_id="agent-1",
            module="domain",
            status="success",
            target=TargetRef(type="domain", value="example.org"),
            data={"payload": "x" * 1_000_001},
        )


def test_legacy_result_data_has_a_size_limit():
    with pytest.raises(ValidationError, match="1 MB"):
        ResultReq(
            task_id="task-1",
            bot_id="agent-1",
            status="done",
            result={"payload": "x" * 1_000_001},
        )


@pytest.mark.parametrize("model", [RegisterReq, HeartbeatReq])
def test_agent_hardware_payload_has_a_size_limit(model):
    with pytest.raises(ValidationError, match="16 KB"):
        model(hardware={"payload": "x" * 17_000})


@pytest.mark.parametrize(
    ("field", "limit"),
    [("hostname", 255), ("os", 128), ("user", 128)],
)
def test_agent_registration_metadata_has_field_limits(field, limit):
    with pytest.raises(ValidationError):
        RegisterReq(**{field: "x" * (limit + 1)})


def test_non_json_hardware_payload_is_rejected_as_validation_error():
    with pytest.raises(ValidationError, match="JSON serializable"):
        HeartbeatReq(hardware={"unsupported": object()})


def test_non_json_legacy_result_is_rejected_as_validation_error():
    with pytest.raises(ValidationError, match="JSON serializable"):
        ResultReq(
            task_id="task-1",
            bot_id="agent-1",
            status="done",
            result={"unsupported": object()},
        )



def test_non_finite_numbers_are_rejected_in_result_json():
    with pytest.raises(ValidationError, match="JSON serializable"):
        ResultEnvelope(
            task_id="task-1",
            agent_id="agent-1",
            module="domain",
            status="success",
            target=TargetRef(type="domain", value="example.org"),
            data={"not_a_json_number": float("nan")},
        )

    with pytest.raises(ValidationError, match="JSON serializable"):
        ResultReq(
            task_id="task-1",
            bot_id="agent-1",
            status="done",
            result={"not_a_json_number": float("inf")},
        )



def test_recursive_result_payload_is_rejected_cleanly():
    cyclic = {}
    cyclic["self"] = cyclic

    with pytest.raises(ValidationError, match="JSON serializable"):
        ResultEnvelope(
            task_id="task-1",
            agent_id="agent-1",
            module="domain",
            status="success",
            target=TargetRef(type="domain", value="example.org"),
            data=cyclic,
        )
