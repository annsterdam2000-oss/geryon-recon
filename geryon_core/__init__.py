"""Geryon Recon 2.0 core contracts and primitives."""

from .analytics import build_entity_graph, compare_result_sets, summarize_results
from .agents import supports_module
from .reporting import render_csv, render_html, render_json, render_pdf
from .contracts import (
    AgentDescriptor,
    ModuleManifest,
    ResultEnvelope,
    ResultError,
    ResultSource,
    TargetRef,
    TaskEnvelope,
)
from .registry import ModuleCatalog, ModuleRegistrationError
from .legacy import legacy_result_to_envelope
from .persistence import ResultConflictError, SQLiteResultStore
from .task_lifecycle import TaskTransitionError, prepare_task_retry, record_task_event, transition_task
from .sdk import ModuleContext, ModuleExecutionError, ModuleRegistry, ModuleResult

__all__ = [
    "AgentDescriptor",
    "supports_module",
    "ModuleCatalog",
    "ModuleManifest",
    "ModuleRegistrationError",
    "ResultEnvelope",
    "ResultError",
    "ResultSource",
    "TargetRef",
    "TaskEnvelope",
    "ResultConflictError",
    "SQLiteResultStore",
    "ModuleContext",
    "ModuleExecutionError",
    "ModuleRegistry",
    "ModuleResult",
    "TaskTransitionError",
    "prepare_task_retry",
    "record_task_event",
    "transition_task",
    "legacy_result_to_envelope",
    "build_entity_graph",
    "compare_result_sets",
    "summarize_results",
    "render_csv",
    "render_html",
    "render_json",
    "render_pdf",
]
