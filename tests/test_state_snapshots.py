import os
import sys
import time
from pathlib import Path

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import state


def setup_function():
    state.BOTS.clear()
    state.TASKS.clear()


def test_bot_snapshot_includes_latest_hardware_telemetry():
    state.BOTS["agent-1"] = {
        "hostname": "workstation",
        "info": {"os": "Linux"},
        "hardware": {"cpu": {"load": 17}},
        "modules": ["domain"],
        "last_seen": time.time(),
        "current_task": None,
    }

    snapshot = state.bots_snapshot()
    assert snapshot[0]["hardware"] == {"cpu": {"load": 17}}
