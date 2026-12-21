# server/models.py
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator
import json


def _validate_bounded_json(value, limit: int, label: str):
    try:
        size = len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(f"{label} must be JSON serializable") from exc
    if size > limit:
        limit_label = {16_384: "16 KB", 1_000_000: "1 MB"}.get(limit, f"{limit} bytes")
        raise ValueError(f"{label} exceeds the {limit_label} limit")
    return value


class RegisterReq(BaseModel):
    hostname: str = Field(default="unknown", max_length=255)
    os: str = Field(default="unknown", max_length=128)
    user: str = Field(default="unknown", max_length=128)
    modules: List[str] = Field(default_factory=list, max_length=128)
    protocol_version: Literal["1", "2"] = "1"
    agent_version: str = Field(default="1.x", min_length=1, max_length=32)
    module_versions: Dict[str, str] = Field(default_factory=dict, max_length=128)
    capabilities: List[str] = Field(default_factory=list, max_length=64)
    hardware: Optional[Dict[str, Any]] = None

    @field_validator("hardware")
    @classmethod
    def hardware_payload_is_bounded(cls, value):
        if value is not None:
            _validate_bounded_json(value, 16_384, "hardware payload")
        return value


class RegisterResp(BaseModel):
    bot_id: str
    agent_name: str
    meepo_num: int


class TaskReq(BaseModel):
    task_type: str = Field(min_length=1, max_length=96)
    target: str = Field(min_length=1, max_length=2048)


class HeartbeatReq(BaseModel):
    hardware: Optional[Dict[str, Any]] = None

    @field_validator("hardware")
    @classmethod
    def hardware_payload_is_bounded(cls, value):
        if value is not None:
            _validate_bounded_json(value, 16_384, "hardware payload")
        return value


class ResultReq(BaseModel):
    task_id: str = Field(min_length=1, max_length=128)
    bot_id: str = Field(min_length=1, max_length=128)
    status: Literal["done", "failed"]
    result: Dict[str, Any] = Field(default_factory=dict)
    error: str = Field(default="", max_length=2000)

    @field_validator("result")
    @classmethod
    def legacy_result_size_is_bounded(cls, value):
        return _validate_bounded_json(value, 1_000_000, "result payload")
