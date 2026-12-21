"""Versioned API for canonical results, analytics, modules and reports."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from result_store import result_store

from deps import verify_token, verify_agent_token
from module_catalog import MODULE_CATALOG
from geryon_core.analytics import build_entity_graph, compare_result_sets, summarize_results
from geryon_core.reporting import render_csv, render_html, render_json, render_pdf
from state import BOTS, TASKS, bot_status, bots_snapshot, broadcast, tasks_snapshot
import db
from logic import recompute_parents
from notify import notify_task_done
from geryon_core.contracts import ResultEnvelope, TaskEnvelope
from geryon_core.constants import TASK_LEASE_SECONDS
from geryon_core.persistence import ResultConflictError
from geryon_core.task_lifecycle import TaskTransitionError, prepare_task_retry, record_task_event, transition_task

router = APIRouter(prefix="/api/v2", tags=["api-v2"], dependencies=[Depends(verify_token)])
agent_router = APIRouter(prefix="/api/v2", tags=["api-v2-agent"])


def _task_ids(task_id: str) -> list[str]:
    task = TASKS.get(task_id)
    subtasks = task.get("subtasks", []) if isinstance(task, dict) else []
    return list(dict.fromkeys([
        task_id,
        *[item for item in subtasks if isinstance(item, str) and item],
    ]))


def _task_count(task_id: str, *, module=None, status=None, target=None) -> int:
    return result_store.count_for_tasks(
        _task_ids(task_id), module=module, status=status, target=target,
    )


def _task_page(task_id: str, *, module=None, status=None, target=None, limit=100, offset=0):
    return result_store.list_for_tasks(
        _task_ids(task_id), module=module, status=status, target=target,
        limit=limit, offset=offset,
    )


def _task_size(task_id: str, *, module=None, status=None, target=None) -> int:
    return result_store.size_results(
        task_ids=_task_ids(task_id), module=module, status=status, target=target,
    )


DEFAULT_MAX_ATTEMPTS = 3
MAX_RESULT_PAGE_BYTES = 16 * 1024 * 1024
MAX_ANALYTICS_BYTES = 32 * 1024 * 1024
MAX_COMPARE_BYTES = 16 * 1024 * 1024
MAX_REPORT_BYTES = 32 * 1024 * 1024


def _clear_agent_task(agent_id: str, task_id: str) -> None:
    bot = BOTS.get(agent_id)
    if bot and bot.get("current_task") == task_id:
        bot["current_task"] = None


def _expire_agent_lease(task_id: str, task: dict, now: float) -> bool:
    lease_until = task.get("lease_expires_at")
    if task.get("status") != "running" or not isinstance(lease_until, (int, float)) or lease_until > now:
        return False
    agent_id = task.get("bot_id")
    attempts = int(task.get("attempt", 1))
    max_attempts = int(task.get("max_attempts", DEFAULT_MAX_ATTEMPTS))
    if attempts >= max_attempts:
        transition_task(task, "failed", actor="scheduler", event="task:lease_expired", details={"attempt": attempts})
        task["error"] = "agent lease expired; maximum attempts reached"
        task["finished_at"] = now
    else:
        transition_task(task, "pending", actor="scheduler", event="task:lease_expired", details={"attempt": attempts})
        task["bot_id"] = None
        task["started_at"] = None
        task["attempt"] = attempts + 1
    task["lease_expires_at"] = None
    task["lease_issued_at"] = None
    db.save_task(task)
    if agent_id:
        _clear_agent_task(agent_id, task_id)
    return True


def _task_envelope(task_id: str, agent_id: str, task: dict) -> TaskEnvelope:
    module = "http_check" if task.get("task_type") == "http_check" else task["task_type"]
    manifest = MODULE_CATALOG.get(module)
    if module == "http_check":
        target_value = str(task.get("url") or task.get("target") or "")
        parameters = {
            "site": task.get("site"),
            "url": task.get("url"),
            "found_codes": task.get("found_codes", []),
            "not_found_codes": task.get("not_found_codes", []),
        }
    else:
        target_value = str(task.get("target") or task.get("url") or "")
        parameters = {}
    if not target_value:
        raise HTTPException(status_code=409, detail="Assigned task has no target")
    issued = float(task.get("lease_issued_at") or task.get("started_at") or datetime.now(timezone.utc).timestamp())
    expires = float(task.get("lease_expires_at") or (issued + TASK_LEASE_SECONDS))
    return TaskEnvelope(
        task_id=task_id,
        agent_id=agent_id,
        module=module,
        module_version=manifest.version,
        target={"type": "legacy", "value": target_value},
        parameters=parameters,
        issued_at=datetime.fromtimestamp(issued, timezone.utc),
        lease_expires_at=datetime.fromtimestamp(expires, timezone.utc),
        attempt=int(task.get("attempt", 1)),
        max_attempts=int(task.get("max_attempts", DEFAULT_MAX_ATTEMPTS)),
    )


@agent_router.post("/agents/{agent_id}/tasks/next", dependencies=[Depends(verify_agent_token)])
async def next_agent_task(agent_id: str):
    """Lease one compatible task to a protocol-v2 agent."""
    bot = BOTS.get(agent_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="Unknown agent")
    if bot.get("protocol_version") != "2":
        raise HTTPException(status_code=409, detail="Agent must register with protocol_version=2")

    now = datetime.now(timezone.utc).timestamp()
    expired_any = False
    for task_id, task in TASKS.items():
        expired_any = _expire_agent_lease(task_id, task, now) or expired_any
    if expired_any:
        recompute_parents()

    current_id = bot.get("current_task")
    if current_id:
        current = TASKS.get(current_id)
        if current and current.get("status") == "running" and current.get("bot_id") == agent_id:
            current["lease_expires_at"] = now + TASK_LEASE_SECONDS
            record_task_event(current, "task:lease_renewed", actor=agent_id, details={"lease_seconds": TASK_LEASE_SECONDS})
            db.save_task(current)
            envelope = _task_envelope(current_id, agent_id, current)
            return {"task": envelope.model_dump(mode="json")}
        bot["current_task"] = None

    from routes.agent import _find_task_for_bot

    assigned = _find_task_for_bot(agent_id)
    if not assigned:
        return {"task": None}
    task_id = assigned["task_id"]
    task = TASKS[task_id]
    task.setdefault("attempt", 1)
    task.setdefault("max_attempts", DEFAULT_MAX_ATTEMPTS)
    task["protocol_version"] = "2"
    task["lease_issued_at"] = now
    task["lease_expires_at"] = now + TASK_LEASE_SECONDS
    record_task_event(task, "task:leased", actor=agent_id, details={"attempt": task["attempt"], "lease_seconds": TASK_LEASE_SECONDS})
    db.save_task(task)
    envelope = _task_envelope(task_id, agent_id, task)
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    return {"task": envelope.model_dump(mode="json")}


@agent_router.post("/agents/{agent_id}/results", dependencies=[Depends(verify_agent_token)])
async def submit_agent_result(agent_id: str, result: ResultEnvelope):
    """Accept an idempotent canonical result from the agent holding the lease."""
    bot = BOTS.get(agent_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="Unknown agent")
    if bot.get("protocol_version") != "2":
        raise HTTPException(status_code=409, detail="Agent is not registered for protocol v2")
    if result.agent_id != agent_id:
        raise HTTPException(status_code=403, detail="Result agent_id does not match authenticated agent")

    existing = result_store.get(str(result.result_id))
    duplicate = existing is not None
    if existing is not None and existing.model_dump(mode="json") != result.model_dump(mode="json"):
        raise HTTPException(status_code=409, detail="result_id already exists with a different payload")

    task = TASKS.get(result.task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Unknown task")
    if task.get("status") in ("done", "failed"):
        if duplicate:
            _clear_agent_task(agent_id, task["task_id"])
            recompute_parents()
            await broadcast({"type": "bots", "bots": bots_snapshot()})
            await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
            return {"ok": True, "duplicate": True}
        raise HTTPException(status_code=409, detail="Task already completed")
    if task.get("status") != "running" or task.get("bot_id") != agent_id:
        raise HTTPException(status_code=409, detail="Agent does not hold the task lease")
    lease_until = task.get("lease_expires_at")
    if not isinstance(lease_until, (int, float)):
        raise HTTPException(status_code=409, detail="Task lease is missing or invalid")
    if lease_until <= datetime.now(timezone.utc).timestamp():
        raise HTTPException(status_code=409, detail="Task lease has expired")
    expected_module = "http_check" if task.get("task_type") == "http_check" else task.get("task_type")
    if result.attempt != int(task.get("attempt", 1)):
        raise HTTPException(status_code=409, detail="Result attempt does not match active task attempt")
    if result.module != expected_module:
        raise HTTPException(status_code=422, detail="Result module does not match assigned task")
    expected_target = str(task.get("url") or task.get("target") or "")
    if result.target.type != "legacy" or result.target.value != expected_target:
        raise HTTPException(status_code=422, detail="Result target does not match assigned task")
    manifest = MODULE_CATALOG.get(expected_module)
    if result.module_version != manifest.version:
        raise HTTPException(status_code=422, detail="Result module_version does not match module catalog")

    try:
        if not duplicate:
            result_store.save(result)
    except ResultConflictError as exc:
        raise HTTPException(status_code=409, detail="result_id already exists with a different payload") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Failed to persist canonical result") from exc

    transition_task(task, "failed" if result.status == "failed" else "done", actor=agent_id, event="task:result_received", details={"result_id": str(result.result_id), "result_status": result.status, "attempt": result.attempt})
    task["result"] = result.data
    task["error"] = "; ".join(item.message for item in result.errors)
    task["finished_at"] = datetime.now(timezone.utc).timestamp()
    task["lease_expires_at"] = None
    task["lease_issued_at"] = None
    db.save_task(task)
    recompute_parents()
    notify_task_done(task)
    bot["current_task"] = None
    await broadcast({"type": "bots", "bots": bots_snapshot()})
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    return {"ok": True, "duplicate": duplicate}


@router.get("/tasks/{task_id}")
async def get_task_detail(task_id: str):
    task = TASKS.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Unknown task")
    return dict(task)


@router.get("/tasks/{task_id}/events")
async def get_task_events(task_id: str):
    task = TASKS.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Unknown task")
    return {"task_id": task_id, "events": list(task.get("events", []))}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    task = TASKS.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Unknown task")

    affected = []
    targets = [task]
    if isinstance(task.get("subtasks"), list):
        targets.extend(TASKS[sid] for sid in task["subtasks"] if sid in TASKS)

    for item in targets:
        if item.get("status") not in {"pending", "running"}:
            continue
        agent_id = item.get("bot_id")
        try:
            transition_task(item, "cancelled", actor="operator", event="task:cancelled")
        except TaskTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        item["finished_at"] = datetime.now(timezone.utc).timestamp()
        item["lease_expires_at"] = None
        item["lease_issued_at"] = None
        item["bot_id"] = None
        if agent_id:
            _clear_agent_task(agent_id, item["task_id"])
        db.save_task(item)
        affected.append(item["task_id"])

    recompute_parents()
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    await broadcast({"type": "bots", "bots": bots_snapshot()})
    return {"ok": True, "cancelled": affected}


@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str):
    task = TASKS.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Unknown task")

    retry_targets = []
    if isinstance(task.get("subtasks"), list):
        retry_targets = [
            TASKS[sid] for sid in task["subtasks"]
            if sid in TASKS and TASKS[sid].get("status") in {"failed", "cancelled"}
        ]
        if not retry_targets:
            raise HTTPException(status_code=409, detail="Composite task has no failed or cancelled subtasks")
    else:
        retry_targets = [task]

    if any(int(item.get("attempt", 1)) >= 100 for item in retry_targets):
        raise HTTPException(status_code=409, detail="Task attempt counter has reached its maximum")

    for item in retry_targets:
        current_attempt = int(item.get("attempt", 1))
        try:
            prepare_task_retry(
                item,
                actor="operator",
                max_attempts=min(100, max(int(item.get("max_attempts", DEFAULT_MAX_ATTEMPTS)), current_attempt + DEFAULT_MAX_ATTEMPTS)),
            )
        except TaskTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        db.save_task(item)

    if isinstance(task.get("subtasks"), list):
        # The parent becomes pending again when failed children are requeued.
        transition_task(
            task, "pending", actor="operator", event="task:retry_requested",
            details={"subtasks": [item["task_id"] for item in retry_targets]},
        )
        task["finished_at"] = None
        db.save_task(task)

    recompute_parents()
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    return {"ok": True, "requeued": [item["task_id"] for item in retry_targets]}



@router.get("/agents")
async def list_agents():
    """Return agent protocol and module compatibility information."""
    agents = []
    for agent_id, bot in BOTS.items():
        last_seen = bot.get("last_seen")
        agents.append({
            "agent_id": agent_id,
            "agent_name": bot.get("agent_name", agent_id),
            "hostname": bot.get("hostname", "unknown"),
            "status": bot_status(bot),
            "protocol_version": bot.get("protocol_version", "1"),
            "agent_version": bot.get("agent_version", "1.x"),
            "modules": bot.get("module_versions", {
                name: "legacy-1.x" for name in bot.get("modules", [])
            }),
            "capabilities": bot.get("capabilities", []),
            "current_task": bot.get("current_task"),
            "last_seen": datetime.fromtimestamp(last_seen, timezone.utc).isoformat()
            if isinstance(last_seen, (int, float)) else None,
        })
    return sorted(agents, key=lambda item: item["agent_name"].casefold())


@router.get("/modules")
async def list_modules():
    return [item.model_dump(mode="json") for item in MODULE_CATALOG.list(enabled_only=True)]


@router.get("/modules/{module_name}")
async def get_module(module_name: str):
    try:
        manifest = MODULE_CATALOG.get(module_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Unknown module") from exc
    return manifest.model_dump(mode="json")


@router.get("/results")
async def list_results(
    task_id: str | None = None,
    module: str | None = None,
    status: str | None = Query(default=None, pattern="^(success|partial|failed)$"),
    target: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    if task_id:
        page_bytes = result_store.size_results(
            task_ids=_task_ids(task_id), module=module, status=status, target=target,
            limit=limit, offset=offset,
        )
        total = _task_count(task_id, module=module, status=status, target=target)
        if page_bytes > MAX_RESULT_PAGE_BYTES:
            raise HTTPException(status_code=413, detail="Result page exceeds the 16 MB response limit; reduce the page size")
        items = _task_page(
            task_id, module=module, status=status, target=target,
            limit=limit, offset=offset,
        )
    else:
        page_bytes = result_store.size_results(
            module=module, status=status, target=target, limit=limit, offset=offset,
        )
        total = result_store.count_results(module=module, status=status, target=target)
        if page_bytes > MAX_RESULT_PAGE_BYTES:
            raise HTTPException(status_code=413, detail="Result page exceeds the 16 MB response limit; reduce the page size")
        items = result_store.list_results(
            module=module, status=status, target=target, limit=limit, offset=offset,
        )
    return {
        "items": [item.model_dump(mode="json") for item in items],
        "limit": limit,
        "offset": offset,
        "count": len(items),
        "total": total,
    }


@router.get("/analytics/overview")
async def analytics_overview(
    task_id: str | None = None,
    module: str | None = None,
    status: str | None = Query(default=None, pattern="^(success|partial|failed)$"),
):
    total = (
        _task_count(task_id, module=module, status=status)
        if task_id else result_store.count_results(module=module, status=status)
    )
    total_bytes = (
        _task_size(task_id, module=module, status=status)
        if task_id else result_store.size_results(module=module, status=status)
    )
    if total_bytes > MAX_ANALYTICS_BYTES:
        raise HTTPException(status_code=413, detail="Analytics input exceeds the 32 MB processing limit; narrow the filters")
    cap = 10000
    fetch = min(total, cap)
    items = []
    for page_offset in range(0, fetch, 500):
        page = (
            _task_page(task_id, module=module, status=status, limit=500, offset=page_offset)
            if task_id else result_store.list_results(
                module=module, status=status, limit=500, offset=page_offset,
            )
        )
        items.extend(page)
    summary = summarize_results(items)
    summary["truncated"] = total > cap
    summary["total_available"] = total
    summary["entity_graph"] = build_entity_graph(items)
    return summary


@router.get("/analytics/compare")
async def analytics_compare(
    left_task_id: str = Query(min_length=1, max_length=128),
    right_task_id: str = Query(min_length=1, max_length=128),
):
    left_total = _task_count(left_task_id)
    right_total = _task_count(right_task_id)
    left_bytes = _task_size(left_task_id)
    right_bytes = _task_size(right_task_id)
    if left_bytes > MAX_COMPARE_BYTES or right_bytes > MAX_COMPARE_BYTES:
        raise HTTPException(status_code=413, detail="Each comparison input is limited to 16 MB; narrow the task scope")
    cap = 10000
    left = [
        item
        for offset in range(0, min(left_total, cap), 500)
        for item in _task_page(left_task_id, limit=500, offset=offset)
    ]
    right = [
        item
        for offset in range(0, min(right_total, cap), 500)
        for item in _task_page(right_task_id, limit=500, offset=offset)
    ]
    comparison = compare_result_sets(left, right)
    comparison["left_total_available"] = left_total
    comparison["right_total_available"] = right_total
    comparison["truncated"] = left_total > cap or right_total > cap
    return comparison


@router.get("/reports/{task_id}")
async def task_report(
    task_id: str,
    format: str = Query(default="html", pattern="^(json|html|csv|pdf)$"),
):
    total = _task_count(task_id)
    if total > 10000:
        raise HTTPException(status_code=413, detail="Report exceeds 10000 results; narrow the task scope before exporting")
    total_bytes = _task_size(task_id)
    if total_bytes > MAX_REPORT_BYTES:
        raise HTTPException(status_code=413, detail="Report exceeds the 32 MB payload limit; narrow the task scope before exporting")
    items = _task_page(task_id, limit=500, offset=0) if total <= 500 else [item for offset in range(0, total, 500) for item in _task_page(task_id, limit=500, offset=offset)]
    if not items:
        raise HTTPException(status_code=404, detail="No canonical results for this task")
    if format == "json":
        return Response(render_json(items), media_type="application/json; charset=utf-8")
    if format == "csv":
        return Response(render_csv(items), media_type="text/csv; charset=utf-8")
    if format == "pdf":
        return Response(
            render_pdf(items),
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=geryon-report.pdf"},
        )
    return Response(render_html(items), media_type="text/html; charset=utf-8")
