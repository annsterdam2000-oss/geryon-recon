import os
import stat
import sys
from pathlib import Path

os.environ.setdefault("GERYON_API_TOKEN", "protocol-test-token-0123456789abcdef")
SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import db


def test_database_connections_close_and_file_permissions_are_restricted(tmp_path, monkeypatch):
    database = tmp_path / "geryon.sqlite"
    monkeypatch.setattr(db, "DB_PATH", str(database))

    db.init_db()
    db.save_task({"task_id": "task-1", "status": "pending"})
    assert db.get_task("task-1")["status"] == "pending"

    if os.name != "nt":
        mode = stat.S_IMODE(database.stat().st_mode)
        assert mode & 0o077 == 0
