from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from catalog_sync.models import ShopItem, parse_ts
from catalog_sync.shop import SimulatedShop
from catalog_sync.store import JsonFileStore, MemoryStore, Store

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def make_shop(shop_id: str | None = None) -> SimulatedShop:
    def item(sku: str, qty: int, ts: str) -> ShopItem:
        return ShopItem(sku, sku.title(), qty, parse_ts(ts))

    return SimulatedShop(
        {
            "A": item("A", 10, "2026-11-28T09:00:00Z"),
            "B": item("B", 20, "2026-11-30T08:00:00Z"),
            "C": item("C", 5, "2026-11-28T09:00:00Z"),
        },
        shop_id=shop_id,
    )


@pytest.fixture
def shop() -> SimulatedShop:
    return make_shop()


@pytest.fixture(params=["memory", "json", "postgres"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Store]:
    """The same store contract tests run against every implementation."""
    if request.param == "memory":
        yield MemoryStore()
    elif request.param == "json":
        yield JsonFileStore(tmp_path / "state.json")
    else:
        url = os.environ.get("CATALOG_SYNC_DATABASE_URL")
        if not url:
            pytest.skip("CATALOG_SYNC_DATABASE_URL not set: PostgreSQL integration test skipped")
        import psycopg

        from catalog_sync.pg_store import PostgresStore

        schema = f"catalog_sync_test_{uuid.uuid4().hex[:10]}"
        admin = psycopg.connect(url, autocommit=True)
        admin.execute(f"CREATE SCHEMA {schema}")
        conn = psycopg.connect(url, autocommit=True, options=f"-c search_path={schema}")
        pg = PostgresStore(conn)
        pg.init_schema()
        try:
            yield pg
        finally:
            conn.close()
            admin.execute(f"DROP SCHEMA {schema} CASCADE")
            admin.close()
