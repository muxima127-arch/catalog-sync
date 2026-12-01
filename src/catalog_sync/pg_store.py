"""PostgreSQL implementation of the Store protocol (psycopg 3).

Requires the optional dependency `psycopg` (extra `postgres`; with uv: `uv sync --extra postgres`).
"""

from __future__ import annotations

from importlib import resources
from typing import Any

import psycopg
from psycopg import errors

from .models import Action, Decision, Reason, RunMode, RunRecord, RunStatus
from .store import DuplicateFeedError

_RUN_COLS = (
    "id, feed_hash, feed_name, mode, status, created_at, accepted, rejected, unchanged, shop_id"
)
_DEC_COLS = "line, sku, action, reason, detail, old_quantity, new_quantity, feed_updated_at"


def _run_from_row(row: tuple[Any, ...]) -> RunRecord:
    return RunRecord(
        id=row[0],
        feed_hash=row[1],
        feed_name=row[2],
        mode=RunMode(row[3]),
        status=RunStatus(row[4]),
        created_at=row[5],
        accepted=row[6],
        rejected=row[7],
        unchanged=row[8],
        shop_id=row[9],
    )


def _decision_from_row(row: tuple[Any, ...]) -> Decision:
    return Decision(
        line=row[0],
        sku=row[1],
        action=Action(row[2]),
        reason=Reason(row[3]),
        detail=row[4],
        old_quantity=row[5],
        new_quantity=row[6],
        feed_updated_at=row[7],
    )


class PostgresStore:
    """Expects a connection in autocommit mode; each save_run is one explicit transaction."""

    def __init__(self, conn: psycopg.Connection[Any]) -> None:
        self._conn = conn

    @classmethod
    def connect(cls, url: str) -> PostgresStore:
        return cls(psycopg.connect(url, autocommit=True))

    def init_schema(self) -> None:
        ddl = resources.files("catalog_sync").joinpath("schema.sql").read_text(encoding="utf-8")
        self._conn.execute(ddl)

    def close(self) -> None:
        self._conn.close()

    def find_applied_run(self, feed_hash: str, shop_id: str) -> RunRecord | None:
        row = self._conn.execute(
            f"SELECT {_RUN_COLS} FROM sync_runs WHERE feed_hash = %s AND shop_id = %s"
            " AND status = 'applied'",
            (feed_hash, shop_id),
        ).fetchone()
        return _run_from_row(row) if row else None

    def save_run(self, run: RunRecord, decisions: list[Decision]) -> RunRecord:
        try:
            with self._conn.transaction():
                row = self._conn.execute(
                    "INSERT INTO sync_runs (feed_hash, feed_name, mode, status, created_at,"
                    " accepted, rejected, unchanged, shop_id)"
                    " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                    " RETURNING id",
                    (
                        run.feed_hash,
                        run.feed_name,
                        run.mode.value,
                        run.status.value,
                        run.created_at,
                        run.accepted,
                        run.rejected,
                        run.unchanged,
                        run.shop_id,
                    ),
                ).fetchone()
                assert row is not None
                run_id: int = row[0]
                with self._conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO sync_decisions (run_id, line, sku, action, reason, detail,"
                        " old_quantity, new_quantity, feed_updated_at)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        [
                            (
                                run_id,
                                d.line,
                                d.sku,
                                d.action.value,
                                d.reason.value,
                                d.detail,
                                d.old_quantity,
                                d.new_quantity,
                                d.feed_updated_at,
                            )
                            for d in decisions
                        ],
                    )
        except errors.UniqueViolation as exc:
            raise DuplicateFeedError(run.feed_hash) from exc
        return RunRecord(
            id=run_id,
            feed_hash=run.feed_hash,
            feed_name=run.feed_name,
            mode=run.mode,
            status=run.status,
            created_at=run.created_at,
            accepted=run.accepted,
            rejected=run.rejected,
            unchanged=run.unchanged,
            shop_id=run.shop_id,
        )

    def list_runs(self) -> list[RunRecord]:
        rows = self._conn.execute(f"SELECT {_RUN_COLS} FROM sync_runs ORDER BY id").fetchall()
        return [_run_from_row(r) for r in rows]

    def decisions_for_run(self, run_id: int) -> list[Decision]:
        rows = self._conn.execute(
            f"SELECT {_DEC_COLS} FROM sync_decisions WHERE run_id = %s ORDER BY line, id",
            (run_id,),
        ).fetchall()
        return [_decision_from_row(r) for r in rows]

    def history_for_sku(self, sku: str) -> list[tuple[RunRecord, Decision]]:
        rows = self._conn.execute(
            "SELECT r.id, r.feed_hash, r.feed_name, r.mode, r.status, r.created_at,"
            " r.accepted, r.rejected, r.unchanged, r.shop_id,"
            " d.line, d.sku, d.action, d.reason, d.detail, d.old_quantity, d.new_quantity,"
            " d.feed_updated_at"
            " FROM sync_decisions d JOIN sync_runs r ON r.id = d.run_id"
            " WHERE d.sku = %s ORDER BY r.id, d.line, d.id",
            (sku,),
        ).fetchall()
        return [(_run_from_row(r[:10]), _decision_from_row(r[10:])) for r in rows]
