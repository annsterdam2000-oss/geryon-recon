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



def test_composite_task_queries_filter_count_and_paginate(tmp_path):
    store = SQLiteResultStore(tmp_path / "composite.sqlite3")
    store.initialize()
    store.save(make_result(target="parent.example"))
    child_a = make_result(target="child-a.example")
    child_a.task_id = "child-a"
    child_b = make_result(target="child-b.example", module="ssh_check")
    child_b.task_id = "child-b"
    store.save(child_a)
    store.save(child_b)

    assert store.count_for_tasks(["task-1", "child-a", "child-b"]) == 3
    assert store.count_for_tasks(["task-1", "child-a", "child-b"], module="domain") == 2
    page = store.list_for_tasks(["task-1", "child-a", "child-b"], limit=2, offset=1)
    assert len(page) == 2
    assert {item.target.value for item in page}.issubset({
        "parent.example", "child-a.example", "child-b.example",
    })


def test_initialize_applies_indexes_to_existing_v1_result_database(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-results.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("""
        CREATE TABLE schema_migrations (
            migration_id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE results (
            result_id TEXT PRIMARY KEY, task_id TEXT NOT NULL,
            agent_id TEXT NOT NULL, module TEXT NOT NULL, status TEXT NOT NULL,
            target_type TEXT NOT NULL, target_value TEXT NOT NULL,
            created_at TEXT NOT NULL, payload_json TEXT NOT NULL
        )
    """)
    connection.execute(
        "INSERT INTO schema_migrations VALUES (?, datetime('now'))",
        ("0001_results",),
    )
    connection.commit()
    connection.close()

    store = SQLiteResultStore(path)
    store.initialize()
    store.initialize()
    with sqlite3.connect(path) as check:
        indexes = {row[1] for row in check.execute("PRAGMA index_list(results)")}
        migrations = {row[0] for row in check.execute("SELECT migration_id FROM schema_migrations")}
    assert "idx_results_task_created" in indexes
    assert "idx_results_status" in indexes
    assert "idx_results_target" in indexes
    assert "0002_result_indexes" in migrations


def test_store_measures_serialized_payload_bytes_without_loading_results(tmp_path):
    import json

    store = SQLiteResultStore(tmp_path / "payload-size.sqlite3")
    store.initialize()
    first = make_result(target="first.example")
    second = make_result(module="ssh_check", target="second.example")
    store.save(first)
    store.save(second)

    expected_first = len(json.dumps(
        first.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8"))
    expected_total = expected_first + len(json.dumps(
        second.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8"))

    assert store.size_results(task_id="task-1", module="domain") == expected_first
    assert store.size_results() == expected_total
    assert store.size_results(limit=1, offset=0) in {expected_first, expected_total - expected_first}
    assert store.size_results(task_ids=["missing"]) == 0


def test_store_deletes_results_for_multiple_removed_tasks(tmp_path):
    store = SQLiteResultStore(tmp_path / "delete-results.sqlite3")
    store.initialize()
    parent_result = make_result(target="parent.example")
    child_result = make_result(target="child.example")
    child_result.task_id = "child-task"
    unrelated_result = make_result(target="unrelated.example")
    unrelated_result.task_id = "unrelated-task"
    store.save(parent_result)
    store.save(child_result)
    store.save(unrelated_result)

    assert store.delete_for_tasks(["task-1", "child-task"]) == 2
    assert store.list_for_task("task-1") == []
    assert store.list_for_task("child-task") == []
    assert store.list_for_task("unrelated-task") == [unrelated_result]


def test_store_prunes_results_for_tasks_that_were_already_deleted(tmp_path):
    store = SQLiteResultStore(tmp_path / "orphan-prune.sqlite3")
    store.initialize()
    retained = make_result(target="retained.example")
    orphaned = make_result(target="deleted.example")
    orphaned.task_id = "deleted-task"
    store.save(retained)
    store.save(orphaned)

    with store._connection() as connection:
        connection.execute(
            "CREATE TABLE tasks (task_id TEXT PRIMARY KEY, data TEXT)"
        )
        connection.execute(
            "INSERT INTO tasks (task_id, data) VALUES (?, ?)",
            (retained.task_id, "{}"),
        )
        connection.commit()

    assert store.delete_orphaned_results() == 1
    assert store.list_for_task(retained.task_id) == [retained]
    assert store.list_for_task("deleted-task") == []


def test_store_size_results_counts_utf8_bytes_not_unicode_characters(tmp_path):
    import json

    store = SQLiteResultStore(tmp_path / "utf8-payload-size.sqlite3")
    store.initialize()
    result = make_result(target="unicode.example")
    result.data = {"label": "Ж" * 100}
    store.save(result)

    serialized = json.dumps(
        result.model_dump(mode="json"),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    expected_bytes = len(serialized.encode("utf-8"))

    assert len(serialized) < expected_bytes
    assert store.size_results() == expected_bytes
