"""History store interface with an in-memory and a JSON-file implementation.

The PostgreSQL implementation lives in pg_store.py behind the same Protocol.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol

from .models import Decision, RunRecord, RunStatus


class DuplicateFeedError(Exception):
    """An applied run with this feed hash already exists."""


class Store(Protocol):
    def find_applied_run(self, feed_hash: str) -> RunRecord | None: ...

    def save_run(self, run: RunRecord, decisions: list[Decision]) -> RunRecord:
        """Persist the run and its decisions atomically. Returns the run with its id."""
        ...

    def list_runs(self) -> list[RunRecord]: ...

    def decisions_for_run(self, run_id: int) -> list[Decision]: ...

    def history_for_sku(self, sku: str) -> list[tuple[RunRecord, Decision]]: ...


class MemoryStore:
    def __init__(self) -> None:
        self._runs: list[RunRecord] = []
        self._decisions: dict[int, list[Decision]] = {}

    def find_applied_run(self, feed_hash: str) -> RunRecord | None:
        for run in self._runs:
            if run.feed_hash == feed_hash and run.status is RunStatus.APPLIED:
                return run
        return None

    def save_run(self, run: RunRecord, decisions: list[Decision]) -> RunRecord:
        if run.status is RunStatus.APPLIED and self.find_applied_run(run.feed_hash):
            raise DuplicateFeedError(run.feed_hash)
        saved = replace(run, id=len(self._runs) + 1)
        assert saved.id is not None
        self._runs.append(saved)
        self._decisions[saved.id] = list(decisions)
        return saved

    def list_runs(self) -> list[RunRecord]:
        return list(self._runs)

    def decisions_for_run(self, run_id: int) -> list[Decision]:
        return list(self._decisions.get(run_id, []))

    def history_for_sku(self, sku: str) -> list[tuple[RunRecord, Decision]]:
        out: list[tuple[RunRecord, Decision]] = []
        for run in self._runs:
            assert run.id is not None
            out.extend((run, d) for d in self._decisions[run.id] if d.sku == sku)
        return out


class JsonFileStore(MemoryStore):
    """MemoryStore that reloads from and rewrites a JSON file. For the demo and single-user use."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path
        if path.exists():
            raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            for entry in raw["runs"]:
                run = RunRecord.from_dict(entry["run"])
                assert run.id is not None
                self._runs.append(run)
                self._decisions[run.id] = [Decision.from_dict(d) for d in entry["decisions"]]

    def save_run(self, run: RunRecord, decisions: list[Decision]) -> RunRecord:
        saved = super().save_run(run, decisions)
        payload = {
            "runs": [
                {"run": r.to_dict(), "decisions": [d.to_dict() for d in self._decisions[r.id]]}
                for r in self._runs
                if r.id is not None
            ]
        }
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        os.replace(tmp, self._path)
        return saved
