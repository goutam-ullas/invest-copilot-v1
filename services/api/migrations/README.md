# Migrations

This directory provides Alembic-style, ordered SQL migrations.

## Apply migrations

```bash
cd services/api
./.venv/bin/python scripts/migrate.py
```

Environment variables used:
- `NEON_CONN_STR` (required)

Migrations are tracked in `schema_migrations(version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ)`.
