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
