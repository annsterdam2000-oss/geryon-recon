"""Versioned API for canonical results, analytics, modules and reports."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from config import DB_PATH
from deps import verify_token
from module_catalog import MODULE_CATALOG
from geryon_core.analytics import build_entity_graph, compare_result_sets, summarize_results
from geryon_core.persistence import SQLiteResultStore
from geryon_core.reporting import render_csv, render_html, render_json, render_pdf

router = APIRouter(prefix="/api/v2", tags=["api-v2"], dependencies=[Depends(verify_token)])
result_store = SQLiteResultStore(DB_PATH)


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
    items = result_store.list_results(
        task_id=task_id, module=module, status=status, target=target,
        limit=limit, offset=offset,
    )
    return {
        "items": [item.model_dump(mode="json") for item in items],
        "limit": limit,
        "offset": offset,
        "count": len(items),
        "total": result_store.count_results(task_id=task_id, module=module, status=status, target=target),
    }


@router.get("/analytics/overview")
async def analytics_overview(
    task_id: str | None = None,
    module: str | None = None,
    status: str | None = Query(default=None, pattern="^(success|partial|failed)$"),
):
    total = result_store.count_results(task_id=task_id, module=module, status=status)
    items = []
    for offset in range(0, total, 500):
        items.extend(result_store.list_results(
            task_id=task_id, module=module, status=status, limit=500, offset=offset,
        ))
    summary = summarize_results(items)
    summary["entity_graph"] = build_entity_graph(items)
    return summary


@router.get("/analytics/compare")
async def analytics_compare(
    left_task_id: str = Query(min_length=1, max_length=128),
    right_task_id: str = Query(min_length=1, max_length=128),
):
    left = result_store.list_for_task(left_task_id)
    right = result_store.list_for_task(right_task_id)
    return compare_result_sets(left, right)


@router.get("/reports/{task_id}")
async def task_report(
    task_id: str,
    format: str = Query(default="html", pattern="^(json|html|csv|pdf)$"),
):
    items = result_store.list_for_task(task_id)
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
