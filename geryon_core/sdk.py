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


def _schema_errors(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Validate the small JSON-Schema subset used by built-in module manifests."""
    if not schema:
        return []
    expected = schema.get("type")
    type_map = {
        "object": dict,
        "array": list,
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
    }
    if expected in type_map:
        actual = type_map[expected]
        if not isinstance(value, actual) or (expected in {"integer", "number"} and isinstance(value, bool)):
            return [f"{path} must be {expected}"]
    errors: list[str] = []
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key} is required")
        for key, child_schema in schema.get("properties", {}).items():
            if key in value:
                errors.extend(_schema_errors(value[key], child_schema, f"{path}.{key}"))
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path} is shorter than minLength")
        if len(value) > schema.get("maxLength", 2**31):
            errors.append(f"{path} exceeds maxLength")
        if "enum" in schema and value not in schema["enum"]:
            errors.append(f"{path} is not an allowed value")
    return errors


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
        input_data = {"target": context.target.value, "parameters": context.parameters}
        validation_errors = _schema_errors(input_data, manifest.input_schema)
        if validation_errors:
            return ModuleResult(
                status="failed",
                errors=[{"code": "input_validation_error", "message": message} for message in validation_errors],
            )
        try:
            value = handler(context)
        except Exception as exc:
            return ModuleResult(
                status="failed",
                errors=[{"code": "module_execution_error", "message": str(exc)[:2000]}],
            )
        if not isinstance(value, (ModuleResult, dict)):
            return ModuleResult(
                status="failed",
                errors=[{
                    "code": "output_validation_error",
                    "message": f"module {name} returned {type(value).__name__}; expected object",
                }],
            )
        if isinstance(value, ModuleResult):
            if not isinstance(value.data, dict):
                raise ModuleExecutionError(f"module {name} returned non-object result data")
            output_errors = _schema_errors(value.data, manifest.output_schema)
            if output_errors:
                return ModuleResult(
                    status="failed",
                    errors=[{"code": "output_validation_error", "message": message} for message in output_errors],
                )
            return value
        if isinstance(value, dict):
            output_errors = _schema_errors(value, manifest.output_schema)
            if output_errors:
                return ModuleResult(
                    status="failed",
                    errors=[{"code": "output_validation_error", "message": message} for message in output_errors],
                )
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
