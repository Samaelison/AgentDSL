# AgentDSL: Project Overview

**Document purpose:** English-language orientation for public repository readers. This is a summary, not a normative specification.

**Project maturity:** early implementation foundation; not production-ready.

## 1. What AgentDSL is

AgentDSL is an experimental, enterprise-deployable interaction layer for a single corporate AI assistant. It aims to let employees describe tasks in natural language while the platform selects the minimum permitted capabilities and connectors needed to prepare or perform those tasks.

The host organization remains authoritative for identity, permissions, source records, workflow states, and business approvals. AgentDSL is intended to sit over those systems; it does not replace them or grant broader access.

## 2. Current stage

Product discovery and architecture framing are complete. The project is in **Implementation Foundation**: a local, deterministic vertical-slice prototype and its contract/security foundation exist, while the user-facing and durable production runtime remain incomplete.

### Implemented prototype elements

- Python domain-oriented modules with architecture tests for dependency boundaries.
- Synthetic tenant data for 60 employees and in-memory mock Directory, Leave, Work Calendar, and Calendar adapters.
- Deterministic leave-date optimization, one-to-one scheduling, and meeting replacement planning.
- Canonical tool gateway and mock connector host with trusted session binding and operation/result validation.
- Approval and execution components for canonical plan hashing, single-use approval claims, sequential batches, idempotency, partial outcomes, and unknown-outcome reconciliation.
- PostgreSQL execution persistence specification, Alembic migration, and adapter code for atomic pre-dispatch reservation.
- Draft JSON Schemas and example payloads for identity, operations, capabilities, approvals, execution, and declarative IR.

### Not implemented or not yet verified

- PostgreSQL persistence is not connected to the active runtime composition root; migration and recovery have not been verified against a live database in this workspace.
- The API exposes only a liveness endpoint. Business routes and authentication are not implemented.
- The worker queue/adapter is not implemented.
- The React/Vite frontend is a placeholder without chat or approval workflows.
- The LM Studio adapter is a placeholder; no model benchmark or selected model variant is recorded.
- No production identity provider or corporate-system connector is implemented.
- The Python toolchain and Docker CLI were unavailable during the December 2, 2026 workspace review, so the current test suite and live database setup could not be rerun.

## 3. Vertical-slice scenario

The first intended end-to-end scenario combines leave planning with department one-to-one scheduling:

1. Read the employee's own leave balance and relevant work-calendar data through trusted adapters.
2. Produce deterministic leave options, accounting for working days, holidays, and protected calendar events.
3. Resolve a department and calculate one-to-one meeting slots using synthetic directory and calendar data.
4. Preview the exact changes and bind approval to the immutable action plan.
5. Execute approved calendar changes through the trusted gateway and represent partial or uncertain outcomes explicitly.

The leave recommendation is not a leave request or approval. Any eventual business decision belongs to the authoritative HR workflow or tenant policy.

## 4. Security model

The core design separates language understanding from authority:

- The model may produce an untrusted plan proposal, but it does not issue itself permissions or dispatch tools.
- A trusted compiler is intended to validate proposals and produce immutable declarative Execution IR. Only trusted IR can be considered for orchestration.
- Policy checks, trusted session identity, capability allowlists, and controlled gateways govern data access and operations.
- Read-only and mutating operations are separated. Mutations require preview and risk-appropriate approval tied to the exact plan hash.
- Retries are limited to definite retryable failures. Unknown outcomes require reconciliation rather than blind replay.
- Production signing, key lifecycle, identity integration, and operational hardening remain open work.

These are design principles, not a claim that every control is implemented. Treat planned behavior as design intent unless it is confirmed in code and tests.

## 5. Technology snapshot

The accepted local MVP direction is a Python modular monolith with FastAPI/Pydantic, a separate worker, PostgreSQL, SQLAlchemy/Alembic, Docker Compose, and a React/TypeScript/Vite web client. LM Studio is the planned local model provider, with the exact Qwen variant to be selected by benchmark.

The repository currently contains parts of this stack as scaffolding. The presence of a dependency, directory, schema, or migration does not mean the corresponding application flow is operational.

## 6. Repository guide

| Path | Purpose |
| --- | --- |
| `src/agentdsl/` | Domain modules, mock infrastructure, and PostgreSQL execution adapter |
| `apps/api/`, `apps/worker/` | API and worker entrypoints |
| `frontend/` | Web client placeholder |
| `deploy/local/` and `migrations/` | Local PostgreSQL setup and schema migration |
| `tests/` | Unit, integration, security, and architecture tests |
| `docs/04-specifications/schemas/v1/` | Draft machine-readable JSON Schemas |
| `docs/04-specifications/examples/v1/` | Valid and prohibited example payloads |
| `tools/validate_contract_schemas.py` | Contract and semantic-invariant validator |

## 7. Recommended next work

The documented next engineering step is to wire the PostgreSQL execution store into the API/worker composition path and preserve the durable reservation-before-dispatch boundary. Then validate migrations, restart recovery, and failure handling against a live local PostgreSQL instance. Follow-up work includes a model benchmark and the still-missing application flows.

These are recommendations from the current project state, not new product decisions.

## 8. Status and contribution notes

Architecture decisions ADR-001–ADR-013 are recorded in the full project workspace but are not included in this public bundle. The included schemas are drafts and may change under controlled review. Do not treat examples as approved DSL syntax or planned components as implemented features.

No open-source license has been selected in this workspace. Public visibility alone does not grant permission to reuse, modify, or distribute the project.
