"""Versioned API for canonical results, analytics, modules and reports."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from datetime import datetime, timezone

from result_store import result_store

from deps import verify_token
from module_catalog import MODULE_CATALOG
from geryon_core.analytics import build_entity_graph, compare_result_sets, summarize_results
from geryon_core.reporting import render_csv, render_html, render_json, render_pdf
from state import BOTS, TASKS, bot_status

router = APIRouter(prefix="/api/v2", tags=["api-v2"], dependencies=[Depends(verify_token)])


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
        items = _task_page(
            task_id, module=module, status=status, target=target,
            limit=limit, offset=offset,
        )
        total = _task_count(task_id, module=module, status=status, target=target)
    else:
        items = result_store.list_results(
            module=module, status=status, target=target, limit=limit, offset=offset,
        )
        total = result_store.count_results(module=module, status=status, target=target)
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
