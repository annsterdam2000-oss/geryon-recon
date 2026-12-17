import pytest

from geryon_core.contracts import ResultEnvelope, TargetRef
from geryon_core.persistence import ResultConflictError, SQLiteResultStore


def make_result(module="domain", status="success", target="example.org"):
    return ResultEnvelope(
        task_id="task-1", agent_id="agent-1", module=module, status=status,
        target=TargetRef(type="domain", value=target),
        data={"records": []},
    )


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
    changed = original.model_copy(update={"data": {"records": ["different"]}})
    store.save(original)
    with pytest.raises(ResultConflictError):
        store.save(changed)


def test_store_initialize_is_safe_to_repeat(tmp_path):
    store = SQLiteResultStore(tmp_path / "geryon.sqlite3")
    store.initialize()
    store.initialize()
    assert store.list_for_task("missing") == []


def test_filtered_pagination_and_count(tmp_path):
    store = SQLiteResultStore(tmp_path / "geryon.sqlite3")
    store.initialize()
    store.save(make_result(module="domain", status="success", target="a.example"))
    store.save(make_result(module="ssh_check", status="failed", target="b.example"))
    store.save(make_result(module="domain", status="success", target="c.example"))
    page = store.list_results(module="domain", limit=1, offset=1)
    assert len(page) == 1
    assert page[0].target.value in {"a.example", "c.example"}
    assert store.count_results(module="domain", status="success") == 2
    assert store.count_results(target="b.example") == 1


def test_store_rejects_unbounded_or_negative_pagination(tmp_path):
    store = SQLiteResultStore(tmp_path / "geryon.sqlite3")
    store.initialize()
    with pytest.raises(ValueError):
        store.list_results(limit=501)
    with pytest.raises(ValueError):
        store.list_results(offset=-1)
