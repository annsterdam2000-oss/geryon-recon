# Geryon Recon 2.0 — Task / Result Protocol v2

## Overview

Protocol v2 is additive. Agents registered with `protocol_version=2` use leased task polling and canonical result submission. Agents registered as protocol 1 continue to receive tasks through the legacy heartbeat response and submit through `POST /result`.

All routes below use the existing `X-API-Key` authentication.

## Task polling

`POST /api/v2/agents/{agent_id}/tasks/next`

The server returns either:

```json
{"task": null}
```

or a `TaskEnvelope`:

```json
{
  "task": {
    "protocol_version": "2",
    "task_id": "task-id",
    "agent_id": "agent-id",
    "module": "domain",
    "module_version": "legacy-1.x",
    "target": {"type": "legacy", "value": "example.org"},
    "parameters": {},
    "issued_at": "2026-12-17T12:00:00Z",
    "lease_expires_at": "2026-12-17T12:02:00Z",
    "attempt": 1,
    "max_attempts": 3
  }
}
```

The lease is 120 seconds. A repeated poll by the same agent while it owns a running task returns that assignment again and renews the lease. The agent's heartbeat also renews its active lease. This allows recovery from a lost task-poll response without assigning a second task.

If a lease expires, the next poll requeues the task and increments its attempt. After three expired attempts the task is marked failed. Composite parent status is recalculated after an expiry.

## Result submission

`POST /api/v2/agents/{agent_id}/results`

The body is the canonical `ResultEnvelope`. The transport route is protocol v2; `schema_version=1` identifies the current stable result-envelope schema and is intentionally independent of the transport protocol version.

The server verifies:
- the registered agent and envelope `agent_id` match;
- the agent currently owns the running task lease;
- the lease has not expired;
- module, target and module version match the assigned task and server catalog.

A result with a stable `result_id` and identical content is accepted as an idempotent duplicate. Reusing an ID with different content returns HTTP 409. The agent client derives a deterministic result ID from task, agent and attempt identity and retries the same payload. The result envelope carries the attempt number; the server rejects results from earlier leases. After a server restart, interrupted v2 tasks are recovered with an incremented attempt (or marked failed when the retry limit is reached).

Successful and partial results map to the legacy task state `done`; failed results map to `failed`. The canonical envelope is stored before the legacy task snapshot is updated, preserving compatibility with the existing panel and task history.

## Agent behavior

Protocol-v2 agents:
1. register with protocol version and module-version metadata;
2. heartbeat for liveness and lease renewal;
3. poll the versioned task endpoint;
4. adapt the envelope to the existing module function interface;
5. upload a canonical result envelope.

The module execution interface itself is unchanged in this step. This is a transport and lifecycle migration, not yet a dynamic plugin SDK.

## Compatibility and operational boundaries

- Protocol-1 registration, heartbeat task delivery and `/result` remain available.
- Protocol-2 heartbeat does not assign legacy task payloads.
- Task creation and panel management remain on the existing routes.
- Task lease state is stored in the existing task JSON record; no destructive database migration is required.
- The API still uses the project's shared API key. Agent capability declarations are compatibility metadata, not cryptographic attestation or per-agent authentication.
