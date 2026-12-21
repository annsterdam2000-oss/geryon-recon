import os
import sys
from pathlib import Path

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import notify


def test_discord_notifications_hide_sensitive_targets_by_default(monkeypatch):
    captured = {}
    monkeypatch.setattr(notify, "DISCORD_INCLUDE_DETAILS", False)
    monkeypatch.setattr(
        notify,
        "send_discord_embed",
        lambda **kwargs: captured.update(kwargs),
    )

    notify._notify_task_done({
        "task_id": "task-123",
        "task_type": "email",
        "target": "private.person@example.org",
        "status": "done",
        "result": {"email": "private.person@example.org"},
    })

    rendered = repr(captured)
    assert "private.person@example.org" not in rendered
    assert "task-123" in rendered
    assert "email" in rendered
