# Geryon Recon 2.0 — Module SDK

## Design

The SDK gives every module the same execution context and structured return type while preserving existing 1.x module functions through explicit adapters.

- `ModuleContext`: task ID, agent ID, typed target, parameters, attempt number and optional timezone-aware deadline.
- `ModuleResult`: success / partial / failed status, object data, structured errors and warnings.
- `ModuleManifest`: module name/version, category, description, input/output JSON Schema subset, timeout metadata, capabilities and safety profile.
- `ModuleRegistry`: explicit registration of trusted local Python callables, deterministic manifest lookup and execution.

The registry does not import Python files from user-controlled paths and does not execute arbitrary uploaded code. New modules must be registered by the agent application. This keeps plugin discovery separate from code execution.

## Input and output contracts

The current SDK validates the manifest JSON Schema subset used by Geryon:
- object, array, string, integer, number and boolean types;
- required object properties;
- nested properties;
- string minLength, maxLength and enum.

Unsupported JSON Schema keywords are metadata only until implemented. The SDK returns structured validation errors rather than calling a handler with invalid input. Module outputs must be JSON-like objects and are checked against the output schema subset.

## Legacy adapters

The agent builds its registry from the existing `MODULE_FUNCS` table. The adapter maps:
- normal modules: `ModuleContext.target.value` → existing string argument;
- `http_check`: target and parameters → existing task dictionary.

The module implementations themselves remain unchanged in this migration. That avoids an all-at-once rewrite and lets modules move to `ModuleContext` incrementally.

## Execution and safety

The initial built-in manifests declare read-only public-data capabilities. Network modules must continue to enforce bounded requests and their own connection/read timeouts. Manifest `timeout_seconds` is scheduling metadata; it is not an OS-level hard kill of a Python handler. A later SDK iteration can add cooperative cancellation for handlers that opt into it.

Results are normalized into `ModuleResult`, then uploaded through the canonical ResultEnvelope transport. A module failure does not crash the agent loop.
