# server/routes/panel.py
from fastapi import APIRouter, Depends, HTTPException

from sites import COMPOSITE_MODULES
from models import TaskReq
from state import BOTS, TASKS, is_parent, broadcast, bots_snapshot, tasks_snapshot
from logic import cleanup, create_composite_task, create_simple_task
from geryon_core.task_lifecycle import transition_task
from deps import verify_token
from module_catalog import MODULE_CATALOG
from result_store import result_store
import db


router = APIRouter()


@router.post("/task", dependencies=[Depends(verify_token)])
async def create_task(req: TaskReq):
    # Проверяем тип задачи по общему каталогу модулей.
    try:
        manifest = MODULE_CATALOG.get(req.task_type)
    except KeyError:
        raise HTTPException(status_code=400, detail=f"Unknown task type: {req.task_type}")
    if not manifest.enabled:
        raise HTTPException(status_code=400, detail=f"Module is internal or disabled: {req.task_type}")

    if req.task_type in COMPOSITE_MODULES:
        try:
            task_id = create_composite_task(req.task_type, req.target)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        print(f"[+] composite task {task_id}: {req.task_type} -> {req.target}")
    else:
        task_id = create_simple_task(req.task_type, req.target)
        print(f"[+] task {task_id}: {req.task_type} -> {req.target}")
        
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    return {"ok": True, "task_id": task_id}


@router.get("/bots", dependencies=[Depends(verify_token)])
async def get_bots():
    cleanup()
    return bots_snapshot()


@router.get("/tasks", dependencies=[Depends(verify_token)])
async def get_tasks():
    cleanup()
    return tasks_snapshot()


@router.post("/remove/bot/{bot_id}", dependencies=[Depends(verify_token)])
async def remove_bot(bot_id: str):
    if bot_id not in BOTS:
        return {"ok": False, "error": "unknown bot"}
        
    cur = BOTS[bot_id].get("current_task")
    if cur and cur in TASKS and TASKS[cur]["status"] == "running":
        task = TASKS[cur]
        transition_task(
            task,
            "pending",
            actor="operator",
            event="task:agent_removed",
            details={"agent_id": bot_id},
        )
        task["bot_id"] = None
        task["started_at"] = None
        task["lease_issued_at"] = None
        task["lease_expires_at"] = None
        db.save_task(task)
        
    del BOTS[bot_id]
    
    # Удаляем из БД
    db.delete_bot(bot_id)
    
    await broadcast({"type": "bots", "bots": bots_snapshot()})
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    return {"ok": True}


@router.post("/remove/task/{task_id}", dependencies=[Depends(verify_token)])
async def remove_task(task_id: str):
    if task_id not in TASKS:
        return {"ok": False, "error": "unknown task"}
    t = TASKS[task_id]
    result_task_ids = [task_id]
    if is_parent(t):
        result_task_ids.extend(
            sid for sid in t["subtasks"] if sid in TASKS
        )
    # Removing a task is a data-deletion action, so clear canonical result
    # rows as well as the legacy task rows.
    result_store.delete_for_tasks(result_task_ids)
    if is_parent(t):
        for sid in t["subtasks"]:
            if sid in TASKS:
                s = TASKS[sid]
                if s.get("bot_id") and s["bot_id"] in BOTS:
                    if BOTS[s["bot_id"]].get("current_task") == sid:
                        BOTS[s["bot_id"]]["current_task"] = None
                del TASKS[sid]
                db.delete_task(sid)
    if t.get("bot_id") and t["bot_id"] in BOTS:
        if BOTS[t["bot_id"]].get("current_task") == task_id:
            BOTS[t["bot_id"]]["current_task"] = None
    del TASKS[task_id]
    db.delete_task(task_id)
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    await broadcast({"type": "bots", "bots": bots_snapshot()})
    return {"ok": True}