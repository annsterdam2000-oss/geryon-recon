"""Geryon Recon 2.0 core contracts and primitives."""

from .contracts import (
    AgentDescriptor,
    ModuleManifest,
    ResultEnvelope,
    ResultError,
    ResultSource,
    TargetRef,
)
from .registry import ModuleCatalog, ModuleRegistrationError
from .legacy import legacy_result_to_envelope

__all__ = [
    "AgentDescriptor",
    "ModuleCatalog",
    "ModuleManifest",
    "ModuleRegistrationError",
    "ResultEnvelope",
    "ResultError",
    "ResultSource",
    "TargetRef",
    "legacy_result_to_envelope",
]
