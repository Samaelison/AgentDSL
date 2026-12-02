# Database migrations

Alembic configuration is stored in the repository root. Migration `20260820_0001` creates the first PostgreSQL persistence foundation for approval claims, execution state, idempotency and append-only audit.

This public bundle includes the migration and adapter code, but does not include the full internal persistence specification. Treat the migration as prototype scaffolding, not a production-ready database design.

Offline validation:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head --sql
```

Live local application requires PostgreSQL from `deploy/local/compose.yaml` and Docker installed on the host.
