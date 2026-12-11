# server/models.py
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class RegisterReq(BaseModel):
    hostname: str = "unknown"
    os: str = "unknown"
    user: str = "unknown"
    modules: List[str] = Field(default_factory=list)
    hardware: Optional[Dict[str, Any]] = None   # ← новое


class RegisterResp(BaseModel):
    bot_id: str
    agent_name: str
    meepo_num: int


class TaskReq(BaseModel):
    task_type: str
    target: str


class HeartbeatReq(BaseModel):                  # ← новое
    hardware: Optional[Dict[str, Any]] = None


class ResultReq(BaseModel):
    task_id: str
    bot_id: str
    status: Literal["done", "failed"]
    result: Dict[str, Any] = Field(default_factory=dict)
    error: str = ""