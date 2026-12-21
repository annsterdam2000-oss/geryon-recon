# server/deps.py
import hashlib
import secrets

from fastapi import Header, HTTPException, Request
from config import API_TOKEN
from state import BOTS


async def verify_token(x_api_key: str = Header(None)):
    if not isinstance(x_api_key, str) or not secrets.compare_digest(x_api_key, API_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid or missing API token")
    return x_api_key


def _agent_token_matches(agent_id: str, supplied: str | None) -> bool:
    bot = BOTS.get(agent_id)
    stored_hash = bot.get("api_token_hash") if isinstance(bot, dict) else None
    if not isinstance(stored_hash, str) or not isinstance(supplied, str):
        return False
    candidate = hashlib.sha256(supplied.encode("utf-8")).hexdigest()
    return secrets.compare_digest(candidate, stored_hash)


async def verify_agent_token(request: Request, x_api_key: str = Header(None)):
    """Authenticate a protocol-v2 agent with its own one-time-issued token."""
    agent_id = request.path_params.get("agent_id") or request.path_params.get("bot_id")
    if not isinstance(agent_id, str) or not _agent_token_matches(agent_id, x_api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing agent token")
    bot = BOTS.get(agent_id)
    if bot.get("protocol_version") != "2":
        raise HTTPException(status_code=403, detail="Agent token is not valid for this protocol")
    return agent_id


async def verify_agent_or_legacy_token(request: Request, x_api_key: str = Header(None)):
    """Use per-agent credentials for v2; retain the shared key for legacy v1 agents."""
    agent_id = request.path_params.get("bot_id")
    bot = BOTS.get(agent_id) if isinstance(agent_id, str) else None
    if bot is None:
        raise HTTPException(status_code=401, detail="Unknown agent")
    if bot.get("protocol_version") == "2":
        if not _agent_token_matches(agent_id, x_api_key):
            raise HTTPException(status_code=401, detail="Invalid or missing agent token")
        return agent_id
    if not isinstance(x_api_key, str) or not secrets.compare_digest(x_api_key, API_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid or missing API token")
    return agent_id
