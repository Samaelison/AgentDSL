# AgentDSL

<p align="center">
  <strong>A security-first interaction layer for enterprise systems</strong><br />
  One assistant interface. Controlled capabilities. Deterministic execution.
</p>

<p align="center">
  <em>Early-stage research and implementation project · Not production-ready</em>
</p>

---

AgentDSL explores how an enterprise AI assistant can understand employee requests, prepare a bounded plan, and work with approved corporate systems while keeping permissions and business decisions under enterprise control.

The current prototype focuses on a deterministic scheduling scenario: leave-date recommendations and one-to-one meeting planning over synthetic organization data. It includes a trusted tool gateway, risk-linked approval primitives, execution recovery concepts, and machine-readable contract drafts. It does **not** yet provide a complete chat application or production integrations.

## Project status

| Area | Current state |
| --- | --- |
| Product and architecture | Architecture decisions are recorded; detailed project and handoff notes are excluded from this public bundle |
| Prototype | Python domain modules, synthetic data, mock connectors, deterministic planners, and a trusted execution path |
| Persistence | PostgreSQL migration and execution store implemented; runtime wiring and live database validation remain open |
| API and worker | Liveness-only API skeleton; durable worker queue is not implemented |
| Web client | React/Vite placeholder; chat and approval flows are not implemented |
| Integrations and model | No production connectors; LM Studio adapter is a placeholder |

This is an experimental project, not a deployable enterprise assistant. See [the English project overview](docs/GITHUB_PROJECT_OVERVIEW.md) for scope, implementation details, and limitations.

## Design principles

- The language model proposes plans; trusted code and policy checks control execution.
- Access is denied by default and limited to explicitly approved capabilities.
- Read operations and changes are separated. Mutating actions require a preview and risk-appropriate approval.
- Approval is bound to an immutable action plan. A changed plan requires a new approval.
- Corporate systems remain authoritative for permissions, records, and business workflows.
- External access is mediated by approved connectors; there is no unrestricted internet or tool access.
- Plans compile into a declarative execution representation, never arbitrary generated code.

## Prototype capabilities

- Reproducible synthetic tenant with 60 sample employees and in-memory Directory, Leave, Work Calendar, and Calendar adapters.
- Deterministic leave planning and one-to-one scheduling without model arithmetic.
- Meeting replacement planning using virtual availability and atomic replacement semantics in the mock environment.
- Canonical tool gateway with trusted session binding, operation allowlists, and result-envelope checks.
- Approval and execution primitives covering plan hashes, single-use claims, idempotency, partial outcomes, and reconciliation.
- Draft JSON Schemas and examples, plus an offline PostgreSQL migration.

These are prototype components and design artifacts. They do not imply a deployed service, a working web chat, production-grade identity, or live corporate-system integration.

## Quick start

Requirements: Python 3.12 or 3.13. PostgreSQL/Docker is not needed for the unit and mock-based checks.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider
.\.venv\Scripts\python.exe tools/validate_contract_schemas.py
```

The PostgreSQL service is for local development only. Its example credentials in `deploy/local/compose.yaml` must never be reused outside a local environment. See [`deploy/local/.env.example`](deploy/local/.env.example).

## Repository map

```text
apps/                 API and worker entrypoints
deploy/local/         Local PostgreSQL Compose setup
docs/                 English overview and machine-readable contracts
frontend/             React/Vite client placeholder
migrations/           Alembic migration environment
src/agentdsl/         Domain modules and infrastructure adapters
tests/                Unit, integration, architecture, and security tests
tools/                Contract validation and document generation
```

## Documentation

- [English project overview](docs/GITHUB_PROJECT_OVERVIEW.md) — scope, implementation status, security model, and next steps.
- [`docs/04-specifications/schemas/v1/`](docs/04-specifications/schemas/v1/) — draft machine-readable contracts.
- [`docs/04-specifications/examples/v1/`](docs/04-specifications/examples/v1/) — sample contract payloads.

Internal handoffs, working-state notes, local setup notes, and contributor instructions are intentionally kept out of the public GitHub copy.

## Security and responsible use

The project is not ready for deployment or real employee data. The included tenant and connectors are synthetic/in-memory prototypes. Do not connect real systems, credentials, or personal data. Security principles and implementation gaps are summarized in the English project overview and reflected in the contract schemas.

## License

No open-source license has been selected yet. Until a license is added, standard copyright applies and reuse is not granted by this repository.
