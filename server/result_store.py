"""Shared canonical result repository for all server routes."""

from config import DB_PATH
from geryon_core.persistence import SQLiteResultStore

result_store = SQLiteResultStore(DB_PATH)
