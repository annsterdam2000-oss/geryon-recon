import pytest

from geryon_core.contracts import ResultEnvelope, TargetRef
from geryon_core.persistence import ResultConflictError, SQLiteResultStore


def make_result(result_id=None, data=None):
    values = {
        "task_id": "task-1",
        "agent_id": "agent-1",
        "module": "domain",
        "status": "success",
        "target": TargetRef(type="domain", value="example.org"),
        "data": data or {"records": []},
    }
    if result_id is not None:
        values["result_id"] = result_id
    return ResultEnvelope(**values)


def test_store_migrates_and_round_trips_result(tmp_path):
    store = SQLiteResultStore(tmp_path / "geryon.sqlite3")
    store.initialize()
    result = make_result()
    assert store.save(result) is True
    assert store.get(str(result.result_id)) == result
    assert store.list_for_task("task-1") == [result]


def test_store_is_idempotent_for_same_result(tmp_path):
    store = SQLiteResultStore(tmp_path / "geryon.sqlite3")
    store.initialize()
    result = make_result()
    assert store.save(result) is True
    assert store.save(result) is False
    assert len(store.list_for_task("task-1")) == 1


def test_store_rejects_result_id_collision_with_different_payload(tmp_path):
    store = SQLiteResultStore(tmp_path / "geryon.sqlite3")
    store.initialize()
    original = make_result()
    changed = make_result(result_id=original.result_id, data={"records": ["different"]})
    store.save(original)
    with pytest.raises(ResultConflictError):
        store.save(changed)


def test_store_initialize_is_safe_to_repeat(tmp_path):
    store = SQLiteResultStore(tmp_path / "geryon.sqlite3")
    store.initialize()
    store.initialize()
    assert store.list_for_task("missing") == []
