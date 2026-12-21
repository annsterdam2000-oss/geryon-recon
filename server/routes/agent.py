# server/routes/agent.py
import hashlib
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from models import RegisterReq, HeartbeatReq, ResultReq
from state import (BOTS, TASKS, broadcast, bots_snapshot, tasks_snapshot,
                   next_meepo_num)
from logic import recompute_parents
from notify import notify_task_done
from deps import verify_token, verify_agent_or_legacy_token
import db
from uuid import NAMESPACE_URL, uuid5
from geryon_core.contracts import AgentDescriptor
from geryon_core.agents import supports_module
from module_catalog import MODULE_CATALOG
from geryon_core.legacy import legacy_result_to_envelope
from geryon_core.task_lifecycle import transition_task
from geryon_core.constants import TASK_LEASE_SECONDS
from result_store import result_store
from geryon_core.persistence import ResultConflictError


router = APIRouter()
BOT_PERSIST_INTERVAL = 15
_LAST_BOT_PERSIST: dict[str, float] = {}


@router.post("/register", dependencies=[Depends(verify_token)])
async def register(req: RegisterReq):
    bot_id = uuid.uuid4().hex
    meepo_num = next_meepo_num()
    agent_name = f"Meepo {meepo_num}"

    info = {"os": req.os, "user": req.user}
    if req.hardware is not None:
        info["hardware"] = req.hardware

    advertised_modules = list(dict.fromkeys(req.modules or ["email"]))
    unknown_modules = []
    for module_name in advertised_modules:
        try:
            MODULE_CATALOG.get(module_name)
        except KeyError:
            unknown_modules.append(module_name)
    if unknown_modules:
        raise HTTPException(status_code=422, detail={"unknown_modules": unknown_modules})
    unadvertised_versions = sorted(set(req.module_versions) - set(advertised_modules))
    if unadvertised_versions:
        raise HTTPException(status_code=422, detail={"versions_for_unadvertised_modules": unadvertised_versions})
    descriptor = AgentDescriptor(
        agent_id=bot_id,
        protocol_version=req.protocol_version,
        agent_version=req.agent_version,
        modules={
            name: req.module_versions.get(name, "legacy-1.x")
            for name in advertised_modules
        },
        capabilities=req.capabilities,
        last_seen=datetime.now(timezone.utc),
    )
    agent_token = secrets.token_urlsafe(32) if descriptor.protocol_version == "2" else None
    bot = {
        "agent_name": agent_name,
        "meepo_num": meepo_num,
        "hostname": req.hostname,
        "info": info,
        "modules": advertised_modules,
        "protocol_version": descriptor.protocol_version,
        "agent_version": descriptor.agent_version,
        "module_versions": descriptor.modules,
        "capabilities": descriptor.capabilities,
        "last_seen": time.time(),
        "current_task": None,
        "first_seen": time.time(),
    }
    if agent_token is not None:
        bot["api_token_hash"] = hashlib.sha256(agent_token.encode("utf-8")).hexdigest()
    BOTS[bot_id] = bot
    bot["bot_id"] = bot_id
    db.save_bot(bot)
    _LAST_BOT_PERSIST[bot_id] = bot["last_seen"]

    print(f"[+] {agent_name} registered (id: {bot_id}) modules={req.modules}")
    await broadcast({"type": "bots", "bots": bots_snapshot()})
    response = {"bot_id": bot_id, "agent_name": agent_name, "meepo_num": meepo_num, "server_protocol_version": "2", "agent_protocol_version": descriptor.protocol_version}
    if agent_token is not None:
        response["agent_token"] = agent_token
    return response


@router.post("/heartbeat/{bot_id}", dependencies=[Depends(verify_agent_or_legacy_token)])
async def heartbeat(bot_id: str, req: Optional[HeartbeatReq] = None):
    if bot_id not in BOTS:
        return {"ok": False, "error": "unknown bot"}

    now = time.time()
    bot = BOTS[bot_id]
    bot["last_seen"] = now

    if req is not None and req.hardware is not None:
        bot.setdefault("info", {})
        bot["info"]["hardware"] = req.hardware

    # Keep liveness current in memory, but avoid writing the SQLite row on
    # every 2-second heartbeat. Hardware updates are persisted immediately.
    if (
        (req is not None and req.hardware is not None)
        or now - _LAST_BOT_PERSIST.get(bot_id, 0) >= BOT_PERSIST_INTERVAL
    ):
        db.save_bot(bot)
        _LAST_BOT_PERSIST[bot_id] = now

    for stale_id in tuple(_LAST_BOT_PERSIST):
        if stale_id not in BOTS:
            _LAST_BOT_PERSIST.pop(stale_id, None)

    task = None
    if bot.get("protocol_version") == "2":
        current_id = bot.get("current_task")
        current = TASKS.get(current_id) if current_id else None
        if current and current.get("status") == "running" and current.get("bot_id") == bot_id:
            lease_until = current.get("lease_expires_at")
            if not isinstance(lease_until, (int, float)) or lease_until <= now:
                attempt = int(current.get("attempt", 1))
                maximum = int(current.get("max_attempts", 3))
                if attempt >= maximum:
                    transition_task(current, "failed", actor="scheduler", event="task:lease_expired", details={"attempt": attempt})
                    current["error"] = "agent lease expired; maximum attempts reached"
                    current["finished_at"] = now
                else:
                    transition_task(current, "pending", actor="scheduler", event="task:lease_expired", details={"attempt": attempt})
                    current["attempt"] = attempt + 1
                    current["bot_id"] = None
                    current["started_at"] = None
                current["lease_expires_at"] = None
                current["lease_issued_at"] = None
                bot["current_task"] = None
                db.save_task(current)
                recompute_parents()
            elif lease_until - now <= TASK_LEASE_SECONDS / 2:
                current["lease_expires_at"] = now + TASK_LEASE_SECONDS
                db.save_task(current)
    elif bot["current_task"] is None:
        task = _find_task_for_bot(bot_id)

    await broadcast({"type": "bots", "bots": bots_snapshot()})
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    return {"ok": True, "task": task, "protocol_version": bot.get("protocol_version", "1")}


def _agent_supports_module(bot: dict, module_name: str) -> bool:
    try:
        manifest = MODULE_CATALOG.get(module_name)
    except KeyError:
        return False
    return supports_module(
        bot.get("modules", []),
        bot.get("module_versions", {}),
        module_name,
        manifest.version,
    )


def _find_task_for_bot(bot_id: str):
    bot = BOTS[bot_id]

    if _agent_supports_module(bot, "http_check"):
        for tid, t in TASKS.items():
            if t["status"] != "pending":
                continue
            if t.get("protocol_version") == "2" and bot.get("protocol_version") != "2":
                continue
            if not t.get("parent_id"):
                continue
            transition_task(t, "running", actor=bot_id, event="task:assigned")
            t["bot_id"] = bot_id
            t["started_at"] = time.time()
            BOTS[bot_id]["current_task"] = tid
            db.save_task(t)
            return {
                "task_id": tid,
                "task_type": "http_check",
                "site": t["site"],
                "url": t["url"],
                "found_codes": t["found_codes"],
                "not_found_codes": t["not_found_codes"],
            }

    for tid, t in TASKS.items():
        if t["status"] != "pending":
            continue
        if t.get("protocol_version") == "2" and bot.get("protocol_version") != "2":
            continue
        if t.get("parent_id"):
            continue
        if not _agent_supports_module(bot, t["task_type"]):
            continue
        transition_task(t, "running", actor=bot_id, event="task:assigned")
        t["bot_id"] = bot_id
        t["started_at"] = time.time()
        BOTS[bot_id]["current_task"] = tid
        db.save_task(t)
        return {"task_id": tid, "task_type": t["task_type"], "target": t["target"]}

    return None


@router.post("/result", dependencies=[Depends(verify_token)])
async def result(req: ResultReq):
    task = TASKS.get(req.task_id)
    if task is None:
        return {"ok": False, "error": "unknown task"}

    bot = BOTS.get(req.bot_id)
    if bot is None:
        return {"ok": False, "error": "unknown bot"}
    if task.get("protocol_version") == "2" or bot.get("protocol_version") == "2":
        return {"ok": False, "error": "protocol v2 tasks must use the v2 result endpoint"}

    attempt = int(task.get("attempt", 1))
    # Keep the original 1.x result ID for the first attempt. Retries get a
    # distinct identity so a prior failed attempt cannot block a later result.
    result_key = (
        f"geryon-result:{req.task_id}"
        if attempt <= 1
        else f"geryon-result:{req.task_id}:attempt:{attempt}"
    )
    stable_result_id = uuid5(NAMESPACE_URL, result_key)
    existing_result = result_store.get(str(stable_result_id))
    target_value = str(task.get("target") or task.get("url") or "unknown")

    def matches_task(envelope) -> bool:
        return (
            envelope.task_id == req.task_id
            and envelope.module == task.get("task_type")
            and envelope.target.type == "legacy"
            and envelope.target.value == target_value
            and envelope.module_version in {"legacy", "legacy-1.x"}
        )

    def request_matches_existing(envelope) -> bool:
        if envelope.agent_id != req.bot_id or not matches_task(envelope):
            return False
        candidate = legacy_result_to_envelope(
            task_id=req.task_id,
            bot_id=req.bot_id,
            task_type=task["task_type"],
            target=target_value,
            status=req.status,
            result=req.result,
            error=req.error,
            module_version=envelope.module_version,
            result_id=stable_result_id,
            created_at=envelope.created_at,
        )
        return candidate.model_dump(mode="json") == envelope.model_dump(mode="json")

    # A retry after a lost HTTP response must receive a positive acknowledgement
    # if it is the exact result already committed for this task attempt.
    if task.get("status") in ("done", "failed"):
        if existing_result is not None and request_matches_existing(existing_result):
            if req.bot_id in BOTS and BOTS[req.bot_id].get("current_task") == req.task_id:
                BOTS[req.bot_id]["current_task"] = None
            await broadcast({"type": "bots", "bots": bots_snapshot()})
            await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
            return {"ok": True, "duplicate": True}
        return {"ok": False, "error": "task already completed"}

    if task.get("status") != "running" or task.get("bot_id") != req.bot_id:
        return {"ok": False, "error": "task assigned to another bot"}

    duplicate = existing_result is not None
    if existing_result is not None:
        # The result row and task row share a database file but are committed
        # separately. If the process stopped between those commits, the task
        # can be re-leased after restart. The already-persisted canonical row is
        # authoritative; never replace it with a second execution's payload.
        if not matches_task(existing_result):
            raise HTTPException(status_code=409, detail="Stored result does not match the assigned task")
        canonical = existing_result
    else:
        canonical = legacy_result_to_envelope(
            task_id=req.task_id,
            bot_id=req.bot_id,
            task_type=task["task_type"],
            target=target_value,
            status=req.status,
            result=req.result,
            error=req.error,
            module_version="legacy-1.x",
            result_id=stable_result_id,
        )
        try:
            inserted = result_store.save(canonical)
            duplicate = not inserted
            if duplicate:
                canonical = result_store.get(str(stable_result_id))
                if canonical is None or not matches_task(canonical):
                    raise HTTPException(status_code=409, detail="Stored result conflicts with this task")
        except ResultConflictError as exc:
            raise HTTPException(status_code=409, detail="Result ID conflict") from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Failed to persist canonical result") from exc

    final_status = "failed" if canonical.status == "failed" else "done"
    transition_task(task, final_status, actor=req.bot_id, event="task:legacy_result_received",
                    details={"result_id": str(canonical.result_id), "attempt": attempt, "duplicate": duplicate})
    task["result"] = canonical.data
    task["error"] = "; ".join(item.message for item in canonical.errors)
    task["finished_at"] = time.time()
    task["lease_expires_at"] = None
    task["lease_issued_at"] = None
    db.save_task(task)
    recompute_parents()
    notify_task_done(task)

    if req.bot_id in BOTS:
        BOTS[req.bot_id]["current_task"] = None
    print(f"[=] result {req.task_id} from {req.bot_id}: {final_status}")

    await broadcast({"type": "bots", "bots": bots_snapshot()})
    await broadcast({"type": "tasks", "tasks": tasks_snapshot()})
    return {"ok": True, "duplicate": duplicate}
