# server/logic.py
import time
import uuid
import asyncio
import re
from urllib.parse import quote
from typing import Optional

from config import BOT_TIMEOUT, TASK_TIMEOUT, SUBTASK_TIMEOUT, TASK_MAX_RETRIES
from state import BOTS, TASKS, broadcast, bots_snapshot, tasks_snapshot
from sites import COMPOSITE_MODULES
import db
from geryon_core.task_lifecycle import record_task_event


def _new_task(
    task_type: str,
    target: str,
    parent_id: Optional[str] = None,
    **extra,
) -> dict:
    now = time.time()
    timeout = SUBTASK_TIMEOUT if parent_id else TASK_TIMEOUT
    task = {
        "task_id": str(uuid.uuid4()),
        "task_type": task_type,
        "target": target,
        "status": "pending",
        "bot_id": None,
        "parent_id": parent_id,
        "created_at": now,
        "started_at": None,
        "finished_at": None,
        "deadline_at": now + timeout,
        "retries": 0,
        "max_retries": TASK_MAX_RETRIES,
        "result": None,
        "error": None,
    }
    task.update(extra)
    record_task_event(task, "task:created", actor="scheduler", details={"task_type": task_type})
    return task


def create_simple_task(task_type: str, target: str) -> str:
    """Один модуль — одна задача."""
    task = _new_task(task_type, target)
    TASKS[task["task_id"]] = task
    db.save_task(task)
    return task["task_id"]


def create_composite_task(task_type: str, target: str) -> str:
    """
    Составная задача: родитель + подзадачи.
    Сейчас поддержан только 'username' → 35 подзадач http_check.
    """
    sites = COMPOSITE_MODULES.get(task_type)
    if sites is None:
        raise ValueError(f"unknown composite task type: {task_type}")
    if task_type == "username":
        if (
            not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9])?", target)
            or ".." in target
        ):
            raise ValueError("username must be 1-64 ASCII letters, digits, dots, underscores or hyphens; no leading/trailing punctuation")
        url_target = quote(target, safe="")
    else:
        url_target = quote(target, safe="")

    parent = _new_task(task_type, target)
    parent["subtasks"] = []
    TASKS[parent["task_id"]] = parent
    db.save_task(parent)

    for site, url_tpl, found, notfound in sites:
        sub = _new_task(
            "http_check",
            target,
            parent_id=parent["task_id"],
            site=site,
            url=url_tpl.format(u=url_target),
            found_codes=found,
            not_found_codes=notfound,
        )
        TASKS[sub["task_id"]] = sub
        parent["subtasks"].append(sub["task_id"])
        db.save_task(sub)

    db.save_task(parent)  # ещё раз, уже с заполненным subtasks
    return parent["task_id"]


def recompute_parents():
    """
    Пересчитывает статус родителя и собирает красивые результаты для панели.
    """
    for tid, t in TASKS.items():
        if "subtasks" not in t:
            continue
        
        subs = [TASKS[sid] for sid in t["subtasks"] if sid in TASKS]
        if not subs:
            continue
        
        statuses = {s.get("status") for s in subs}
        
        # 1. Определяем статус родителя
        if "running" in statuses:
            new_status = "running"
        elif statuses == {"cancelled"}:
            new_status = "cancelled"
        elif statuses <= {"done", "failed", "cancelled"}:
            new_status = "done"  # Смешанный результат завершённых подзадач
        else:
            new_status = "pending"
            
        # 2. Если задача только что завершилась, собираем результаты
        if new_status == "done" and t.get("status") != "done":
            counts = {
                "found": 0,
                "not_found": 0,
                "unknown": 0,
                "error": 0,
                "cancelled": 0,
            }
            results_list = []

            for subtask in subs:
                site_name = subtask.get("site", "?")
                sub_status = subtask.get("status", "?")
                module_result = subtask.get("result", {})
                if not isinstance(module_result, dict):
                    module_result = {}

                if sub_status == "failed":
                    result_status = "error"
                elif sub_status == "cancelled":
                    result_status = "cancelled"
                elif sub_status == "done":
                    reported = module_result.get("status")
                    if reported in {"found", "not_found", "unknown"}:
                        result_status = reported
                    elif module_result.get("found") is True:
                        result_status = "found"
                    elif module_result.get("found") is False:
                        result_status = "not_found"
                    else:
                        # A completed HTTP request with an unclassified status
                        # is not evidence that the account is absent.
                        result_status = "unknown"
                else:
                    result_status = "unknown"

                counts[result_status] += 1
                results_list.append({
                    "site": site_name,
                    "status": result_status,
                    "error": (
                        subtask.get("error") or module_result.get("error")
                        if result_status == "error" else None
                    ),
                })

            t["result"] = {
                "found_count": counts["found"],
                "not_found_count": counts["not_found"],
                "unknown_count": counts["unknown"],
                "error_count": counts["error"],
                "cancelled_count": counts["cancelled"],
                "total": len(subs),
                "results": results_list,
            }
            
        # 3. Сохраняем в БД, если статус изменился или мы только что собрали результат
        if t.get("status") != new_status or new_status == "done":
            old_status = t.get("status", "pending")
            if old_status != new_status:
                record_task_event(
                    t, "task:aggregate_status_changed", actor="scheduler",
                    details={"from": old_status, "to": new_status},
                )
            t["status"] = new_status
            db.save_task(t)


def cleanup():
    """Удаляет мертвых ботов и возвращает их задачи в очередь."""
    now = time.time()
    dead_bots = [
        bid for bid, b in BOTS.items()
        if now - b.get("last_seen", 0) > BOT_TIMEOUT
    ]
    if not dead_bots:
        return

    for bot_id in dead_bots:
        print(f"[!] Bot {bot_id} timed out. Removing.")
        cur = BOTS[bot_id].get("current_task")
        if cur and cur in TASKS and TASKS[cur]["status"] == "running":
            task = TASKS[cur]
            if BOTS[bot_id].get("protocol_version") == "2":
                # The v2 lease remains authoritative even if the UI marks the
                # agent offline earlier than the 120-second task lease.
                lease_until = task.get("lease_expires_at")
                if not isinstance(lease_until, (int, float)) or lease_until <= now:
                    attempt = int(task.get("attempt", 1))
                    maximum = int(task.get("max_attempts", 3))
                    if attempt >= maximum:
                        from geryon_core.task_lifecycle import transition_task
                        transition_task(task, "failed", actor="scheduler", event="task:lease_expired", details={"attempt": attempt})
                        task["error"] = "agent lease expired; maximum attempts reached"
                        task["finished_at"] = now
                    else:
                        from geryon_core.task_lifecycle import transition_task
                        transition_task(task, "pending", actor="scheduler", event="task:lease_expired", details={"attempt": attempt})
                        task["bot_id"] = None
                        task["started_at"] = None
                        task["attempt"] = attempt + 1
                    task["lease_expires_at"] = None
                    task["lease_issued_at"] = None
                    db.save_task(task)
            else:
                transition_task(
                    task,
                    "pending",
                    actor="system",
                    event="task:agent_timeout",
                    details={"agent_id": bot_id},
                )
                task["bot_id"] = None
                task["started_at"] = None
                task["lease_issued_at"] = None
                task["lease_expires_at"] = None
                db.save_task(task)
        del BOTS[bot_id]
        db.delete_bot(bot_id)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(broadcast({
        "type": "state",
        "bots": bots_snapshot(),
        "tasks": tasks_snapshot(),
    }))