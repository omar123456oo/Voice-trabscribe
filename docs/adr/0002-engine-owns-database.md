# ADR 0002: The Python engine is the only SQLite writer

**Status:** Accepted (2026-12-04)

## Context

Both Node.js and Python could open the SQLite database. The AI pipeline writes most of the data (transcripts, speakers, topics, summaries).

## Decision

Only the Python engine opens the database. It uses SQLAlchemy 2 and Alembic migrations. Electron forwards data requests to the engine over JSON-RPC.

## Consequences

- No cross-runtime locking or duplicate model definitions.
- Migrations live in one place and run at every engine start (`alembic upgrade head`, idempotent).
- The dashboard needs a running engine. When the engine is down, the UI shows an error state with a Retry action.
