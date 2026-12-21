import importlib.util
import sys
from pathlib import Path

import pytest


AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"
_AGENT_MODULE_NAMES = ("client", "module_registry", "task_context", "modules")


@pytest.fixture
def agent_entrypoint(monkeypatch):
    # agent.py uses legacy top-level imports. Isolate those names and restore
    # the exact prior module cache so this test cannot poison other test files.
    previous = {
        name: module
        for name, module in sys.modules.items()
        if name in _AGENT_MODULE_NAMES or name.startswith("modules.")
    }
    monkeypatch.syspath_prepend(str(AGENT_DIR))

    spec = importlib.util.spec_from_file_location(
        "geryon_agent_entrypoint",
        AGENT_DIR / "agent.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    try:
        yield module
    finally:
        for name in tuple(sys.modules):
            if name in _AGENT_MODULE_NAMES or name.startswith("modules."):
                sys.modules.pop(name, None)
        sys.modules.update(previous)


class _ResultClient:
    bot_id = "agent-7"

    def __init__(self, accepted):
        self.accepted = accepted
        self.sent = []

    def send_result_v2(self, task, status, result, error):
        self.sent.append((task, status, result, error))
        return self.accepted


def test_handle_task_reports_unacknowledged_v2_result(agent_entrypoint):
    client = _ResultClient(accepted=False)
    task = {
        "task_id": "task-unacked",
        "task_type": "not_a_registered_module",
        "target": "example.org",
        "_v2": {"task_id": "task-unacked"},
    }

    delivered = agent_entrypoint.handle_task(client, task)

    assert delivered is False
    assert len(client.sent) == 1
    assert client.sent[0][1] == "failed"


def test_handle_task_reports_acknowledged_v2_result(agent_entrypoint):
    client = _ResultClient(accepted=True)
    task = {
        "task_id": "task-acked",
        "task_type": "not_a_registered_module",
        "target": "example.org",
        "_v2": {"task_id": "task-acked"},
    }

    delivered = agent_entrypoint.handle_task(client, task)

    assert delivered is True
    assert len(client.sent) == 1


def test_legacy_task_delivery_path_is_unchanged(agent_entrypoint, monkeypatch):
    class LegacyClient:
        def __init__(self):
            self.sent = []

        def send_result(self, task_id, status, result, error):
            self.sent.append((task_id, status, result, error))

    client = LegacyClient()
    monkeypatch.setitem(
        agent_entrypoint.MODULE_FUNCS,
        "test_legacy",
        lambda _target: {"value": "ok"},
    )
    task = {
        "task_id": "legacy-task",
        "task_type": "test_legacy",
        "target": "example.org",
    }

    delivered = agent_entrypoint.handle_task(client, task)

    assert delivered is True
    assert client.sent == [("legacy-task", "done", {"value": "ok"}, "")]


def test_agent_retries_after_unacknowledged_result_without_renewing_lease(
    agent_entrypoint, monkeypatch
):
    class StopLoop(Exception):
        pass

    class FakeClient:
        protocol_version = "2"

        def __init__(self, *_args):
            self.next_calls = 0
            self.heartbeat_calls = 0

        def register(self):
            return "agent-7"

        def heartbeat(self):
            self.heartbeat_calls += 1
            return {"ok": True}

        def next_task_v2(self):
            self.next_calls += 1
            if self.next_calls == 1:
                return {
                    "task_id": "task-unacked",
                    "module": "ip",
                    "target": {"type": "ip", "value": "203.0.113.10"},
                    "parameters": {},
                    "attempt": 1,
                    "issued_at": "2000-01-01T00:00:00+00:00",
                    "lease_expires_at": "2000-01-01T00:02:00+00:00",
                }
            return None

    client = FakeClient()
    monkeypatch.setattr(agent_entrypoint, "ServerClient", lambda *_args: client)
    monkeypatch.setattr(agent_entrypoint, "handle_task", lambda *_args: False)

    sleep_calls = 0
    sleep_durations = []

    def fake_sleep(seconds):
        nonlocal sleep_calls
        sleep_durations.append(seconds)
        sleep_calls += 1
        # First sleep must cover the full lease interval even though the
        # original absolute deadline is long past: heartbeats renewed it.
        # The second sleep is the normal idle loop sleep, where we stop.
        if sleep_calls == 2:
            raise StopLoop

    monkeypatch.setattr(agent_entrypoint.time, "sleep", fake_sleep)

    with pytest.raises(StopLoop):
        agent_entrypoint.agent_loop()

    assert client.next_calls == 2
    assert client.heartbeat_calls == 2
    assert sleep_durations[0] == pytest.approx(121.0)
