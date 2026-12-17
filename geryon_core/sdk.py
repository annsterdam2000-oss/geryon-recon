"""Small, explicit module SDK shared by agents and tooling.

Modules are registered as Python callables; this SDK does not import executable
code from user-controlled paths. The first adapter keeps the 1.x function
signature working while new modules can consume ModuleContext directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .contracts import ModuleManifest, TargetRef


@dataclass(frozen=True)
class ModuleContext:
    task_id: str
    agent_id: str
    target: TargetRef
    parameters: dict[str, Any] = field(default_factory=dict)
    attempt: int = 1
    deadline: datetime | None = None

    def __post_init__(self) -> None:
        if not self.task_id or not self.agent_id:
            raise ValueError("task_id and agent_id are required")
        if self.attempt < 1:
            raise ValueError("attempt must be positive")
        if self.deadline is not None and (
            self.deadline.tzinfo is None or self.deadline.utcoffset() is None
        ):
            raise ValueError("deadline must include a timezone")


@dataclass
class ModuleResult:
    status: str = "success"
    data: dict[str, Any] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.status not in {"success", "partial", "failed"}:
            raise ValueError(f"invalid module result status: {self.status}")


ModuleHandler = Callable[[ModuleContext], ModuleResult | dict[str, Any]]


class ModuleExecutionError(RuntimeError):
    """Raised when a module is unavailable or returns an invalid value."""


class ModuleRegistry:
    """Explicit registry of trusted local module handlers and their manifests."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[ModuleManifest, ModuleHandler]] = {}

    def register(self, manifest: ModuleManifest, handler: ModuleHandler) -> None:
        if not manifest.enabled:
            raise ModuleExecutionError(f"cannot register disabled module: {manifest.name}")
        if manifest.name in self._entries:
            raise ModuleExecutionError(f"module already registered: {manifest.name}")
        if not callable(handler):
            raise ModuleExecutionError("module handler must be callable")
        self._entries[manifest.name] = (manifest, handler)

    def manifest(self, name: str) -> ModuleManifest:
        try:
            return self._entries[name][0]
        except KeyError as exc:
            raise ModuleExecutionError(f"unknown module: {name}") from exc

    def list(self) -> list[ModuleManifest]:
        return [self._entries[name][0] for name in sorted(self._entries)]

    def execute(self, name: str, context: ModuleContext) -> ModuleResult:
        try:
            manifest, handler = self._entries[name]
        except KeyError as exc:
            raise ModuleExecutionError(f"unknown module: {name}") from exc
        if not manifest.enabled:
            raise ModuleExecutionError(f"module is disabled: {name}")
        if context.deadline and datetime.now(timezone.utc) >= context.deadline:
            return ModuleResult(
                status="failed",
                errors=[{"code": "deadline_exceeded", "message": "Task deadline expired before execution"}],
            )
        try:
            value = handler(context)
        except Exception as exc:
            return ModuleResult(
                status="failed",
                errors=[{"code": "module_execution_error", "message": str(exc)[:2000]}],
            )
        if isinstance(value, ModuleResult):
            return value
        if isinstance(value, dict):
            error = value.get("error")
            status = "failed" if error else "success"
            return ModuleResult(
                status=status,
                data=value,
                errors=[{"code": "module_error", "message": str(error)[:2000]}] if error else [],
            )
        raise ModuleExecutionError(
            f"module {name} returned {type(value).__name__}; expected dict or ModuleResult"
        )
