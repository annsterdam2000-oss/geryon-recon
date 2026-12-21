# server/db.py
import json
import os
import sqlite3
from contextlib import contextmanager
from typing import List, Optional

from config import DB_PATH


@contextmanager
def get_conn():
    """Open a bounded-wait SQLite connection and always close it."""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.row_factory = sqlite3.Row
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bots (
                bot_id TEXT PRIMARY KEY,
                data TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                data TEXT
            )
        """)
    # Task and result rows can contain emails, phone numbers, coordinates and
    # EXIF metadata. Restrict the database file to the server account on POSIX.
    try:
        os.chmod(DB_PATH, 0o600)
    except OSError:
        pass


# ---------- BOTS ----------

def save_bot(bot: dict):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO bots (bot_id, data) VALUES (?, ?)",
            (bot["bot_id"], json.dumps(bot))
        )


def delete_bot(bot_id: str):
    try:
        with get_conn() as conn:
            conn.execute("DELETE FROM bots WHERE bot_id = ?", (bot_id,))
    except Exception as exc:
        print(f"[!] Failed to delete bot {bot_id} from DB: {exc}")


def load_all_bots() -> List[dict]:
    """Список ботов для state.load_from_db()."""
    out = []
    with get_conn() as conn:
        cursor = conn.execute("SELECT bot_id, data FROM bots")
        for row in cursor:
            out.append(json.loads(row["data"]))
    return out


def max_meepo_num() -> int:
    maximum = 0
    for bot in load_all_bots():
        number = bot.get("meepo_num") or 0
        if number > maximum:
            maximum = number
    return maximum


# ---------- TASKS ----------

def save_task(task: dict):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO tasks (task_id, data) VALUES (?, ?)",
            (task["task_id"], json.dumps(task))
        )


def delete_task(task_id: str):
    """Удаляет задачу из постоянного хранилища."""
    with get_conn() as conn:
        conn.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))


def load_all_tasks() -> List[dict]:
    """Список задач для state.load_from_db()."""
    out = []
    with get_conn() as conn:
        cursor = conn.execute("SELECT task_id, data FROM tasks")
        for row in cursor:
            out.append(json.loads(row["data"]))
    return out


def get_task(task_id: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT data FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
    return json.loads(row["data"]) if row else None
