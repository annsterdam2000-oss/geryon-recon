"""Typed, versioned data contracts for Geryon Recon 2.x.

These models are additive: the 1.x API and agent payloads remain unchanged.
"""

from datetime import datetime, timezone
import json
import re
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ContractModel(BaseModel):
    """Base model with predictable serialization and no unknown fields."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class TargetRef(ContractModel):
    type: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=2048)


class ResultSource(ContractModel):
    kind: str = Field(min_length=1, max_length=64)
    reference: str = Field(min_length=1, max_length=2048)
    observed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ResultError(ContractModel):
    code: str = Field(min_length=1, max_length=96)
    message: str = Field(min_length=1, max_length=2000)
    source: str | None = Field(default=None, max_length=2048)


class ResultEnvelope(ContractModel):
    """Canonical result wrapper shared by modules, agents and the server."""

    schema_version: Literal["1"] = "1"
    result_id: UUID = Field(default_factory=uuid4)
    task_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    module: str = Field(min_length=1, max_length=96)
    module_version: str = Field(default="0.0.0", min_length=1, max_length=32)
    status: Literal["success", "partial", "failed"]
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    attempt: int = Field(default=1, ge=1, le=100)
    target: TargetRef
    data: dict[str, Any] = Field(default_factory=dict)
    sources: list[ResultSource] = Field(default_factory=list, max_length=100)
    errors: list[ResultError] = Field(default_factory=list, max_length=100)
    warnings: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("data")
    @classmethod
    def result_data_size_is_bounded(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("result data must be JSON serializable") from exc
        if len(encoded) > 1_000_000:
            raise ValueError("result data exceeds the 1 MB limit")
        return value

    @field_validator("warnings")
    @classmethod
    def warning_text_is_bounded(cls, value: list[str]) -> list[str]:
        if any(not isinstance(item, str) or len(item) > 1000 for item in value):
            raise ValueError("warnings must be strings of at most 1000 characters")
        return value

    @field_validator("created_at")
    @classmethod
    def created_at_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must include a timezone")
        return value


class ModuleManifest(ContractModel):
    """Machine-readable description of a module available to the catalog."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,95}$")
    version: str = Field(default="1.0.0", min_length=1, max_length=32)
    category: str = Field(default="general", min_length=1, max_length=64)
    description: str = Field(default="", max_length=500)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=60, ge=1, le=3600)
    capabilities: list[str] = Field(default_factory=list)
    safety_profile: str = Field(default="public-data-read-only", min_length=1, max_length=64)
    enabled: bool = True


class AgentDescriptor(ContractModel):
    """Agent identity and the module versions it can execute."""

    agent_id: str = Field(min_length=1, max_length=128)
    protocol_version: str = Field(default="2", min_length=1, max_length=16)
    agent_version: str = Field(default="0.0.0", min_length=1, max_length=32)
    modules: dict[str, str] = Field(default_factory=dict, max_length=128)
    capabilities: list[str] = Field(default_factory=list, max_length=64)
    last_seen: datetime | None = None

    @field_validator("modules")
    @classmethod
    def validate_module_versions(cls, value: dict[str, str]) -> dict[str, str]:
        for name, version in value.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{1,95}", name):
                raise ValueError(f"invalid module name: {name}")
            if not version or len(version) > 32:
                raise ValueError(f"invalid version for module: {name}")
        return value

    @field_validator("capabilities")
    @classmethod
    def validate_capabilities(cls, value: list[str]) -> list[str]:
        if any(not item or len(item) > 64 for item in value):
            raise ValueError("capabilities must be non-empty strings of at most 64 characters")
        return value

    @field_validator("last_seen")
    @classmethod
    def last_seen_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("last_seen must include a timezone")
        return value


class TaskEnvelope(ContractModel):
    """Leased task assignment sent from the server to a protocol-v2 agent."""

    protocol_version: Literal["2"] = "2"
    task_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    module: str = Field(min_length=1, max_length=96)
    module_version: str = Field(min_length=1, max_length=32)
    target: TargetRef
    parameters: dict[str, Any] = Field(default_factory=dict)
    issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    lease_expires_at: datetime
    attempt: int = Field(default=1, ge=1, le=100)
    max_attempts: int = Field(default=3, ge=1, le=100)

    @field_validator("issued_at", "lease_expires_at")
    @classmethod
    def task_timestamps_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("task timestamps must include a timezone")
        return value

    @field_validator("lease_expires_at")
    @classmethod
    def lease_must_expire_after_issue(cls, value: datetime, info) -> datetime:
        issued_at = info.data.get("issued_at")
        if issued_at is not None and value <= issued_at:
            raise ValueError("lease_expires_at must be later than issued_at")
        return value

    @field_validator("max_attempts")
    @classmethod
    def attempts_must_be_consistent(cls, value: int, info) -> int:
        attempt = info.data.get("attempt", 1)
        if value < attempt:
            raise ValueError("max_attempts cannot be less than attempt")
        return value
