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

__all__ = [
    "AgentDescriptor",
    "ModuleCatalog",
    "ModuleManifest",
    "ModuleRegistrationError",
    "ResultEnvelope",
    "ResultError",
    "ResultSource",
    "TargetRef",
]
