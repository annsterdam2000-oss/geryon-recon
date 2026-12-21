# server/models.py
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class RegisterReq(BaseModel):
    hostname: str = "unknown"
    os: str = "unknown"
    user: str = "unknown"
    modules: List[str] = Field(default_factory=list, max_length=128)
    protocol_version: Literal["1", "2"] = "1"
    agent_version: str = Field(default="1.x", min_length=1, max_length=32)
    module_versions: Dict[str, str] = Field(default_factory=dict, max_length=128)
    capabilities: List[str] = Field(default_factory=list, max_length=64)
    hardware: Optional[Dict[str, Any]] = None   # ← новое


class RegisterResp(BaseModel):
    bot_id: str
    agent_name: str
    meepo_num: int


class TaskReq(BaseModel):
    task_type: str = Field(min_length=1, max_length=96)
    target: str = Field(min_length=1, max_length=2048)


class HeartbeatReq(BaseModel):                  # ← новое
    hardware: Optional[Dict[str, Any]] = None


class ResultReq(BaseModel):
    task_id: str
    bot_id: str
    status: Literal["done", "failed"]
    result: Dict[str, Any] = Field(default_factory=dict)
    error: str = ""