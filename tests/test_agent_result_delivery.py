import importlib.util
import sys
from pathlib import Path


AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"


def _load_agent_entrypoint():
    sys.path.insert(0, str(AGENT_DIR))
    spec = importlib.util.spec_from_file_location(
        "geryon_agent_entrypoint",
        AGENT_DIR / "agent.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _ResultClient:
    bot_id = "agent-7"

    def __init__(self, accepted):
        self.accepted = accepted
        self.sent = []

    def send_result_v2(self, task, status, result, error):
        self.sent.append((task, status, result, error))
        return self.accepted


def test_handle_task_reports_unacknowledged_v2_result():
    agent = _load_agent_entrypoint()
    client = _ResultClient(accepted=False)
    task = {
        "task_id": "task-unacked",
        "task_type": "not_a_registered_module",
        "target": "example.org",
        "_v2": {"task_id": "task-unacked"},
    }

    try:
        delivered = agent.handle_task(client, task)
    finally:
        sys.path.remove(str(AGENT_DIR))
        sys.modules.pop("client", None)
        sys.modules.pop("module_registry", None)
        sys.modules.pop("task_context", None)

    assert delivered is False
    assert len(client.sent) == 1
    assert client.sent[0][1] == "failed"


def test_agent_loop_stops_after_unacknowledged_v2_result(monkeypatch):
    agent = _load_agent_entrypoint()

    class FakeClient:
        protocol_version = "2"

        def __init__(self, *_args):
            self.next_calls = 0

        def register(self):
            return "agent-7"

        def heartbeat(self):
            return {"ok": True}

        def next_task_v2(self):
            self.next_calls += 1
            return {
                "task_id": "task-unacked",
                "module": "ip",
                "target": {"type": "ip", "value": "203.0.113.10"},
                "parameters": {},
                "attempt": 1,
            }

    client = FakeClient()
    monkeypatch.setattr(agent, "ServerClient", lambda *_args: client)
    monkeypatch.setattr(agent, "handle_task", lambda *_args: False)

    try:
        agent.agent_loop()
    finally:
        sys.path.remove(str(AGENT_DIR))
        sys.modules.pop("client", None)
        sys.modules.pop("module_registry", None)
        sys.modules.pop("task_context", None)

    assert client.next_calls == 1
