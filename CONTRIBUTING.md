# Contributing

Small, focused pull requests are welcome.

## Setup

```bash
uv sync --locked --all-extras      # creates .venv from uv.lock
```

## Before you open a PR

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

PostgreSQL tests are skipped unless `CATALOG_SYNC_DATABASE_URL` is set. To run them, point it
at a throwaway database; the tests create and drop their own schema. CI runs them against a
`postgres:16` service container.

## Rules

- Code, names and docs in English.
- Reconciliation rules live in `src/catalog_sync/reconcile.py` and must stay pure (no I/O).
  Every new rule needs a success, a failure and an edge-case test.
- Every rejection must carry a reason code and a human-readable detail.
- Test data is synthetic. Do not commit real supplier feeds, credentials or personal data.
- Do not describe the tool as production-ready in docs or code.
