from __future__ import annotations

import json
from pathlib import Path

import pytest

from catalog_sync import service
from catalog_sync.models import RunStatus, parse_ts
from catalog_sync.shop import SimulatedShop
from catalog_sync.store import DuplicateFeedError, JsonFileStore, Store

from .conftest import NOW, make_shop

FEED = b"sku,quantity,updated_at\nA,3,2026-11-30T07:00:00Z\n"


def test_shop_persists_to_json_and_reloads(tmp_path: Path) -> None:
    path = tmp_path / "shop.json"
    path.write_text(
        json.dumps(
            {
                "items": {
                    "A": {"name": "A", "quantity": 1, "stock_updated_at": "2026-11-01T00:00:00Z"}
                }
            }
        )
    )
    shop = SimulatedShop.from_file(path)
    shop.set_stock("A", 9, parse_ts("2026-11-02T00:00:00Z"))
    assert SimulatedShop.from_file(path).snapshot() == {"A": (9, "2026-11-02T00:00:00Z")}


def test_set_stock_on_unknown_sku_raises() -> None:
    with pytest.raises(KeyError):
        make_shop().set_stock("NOPE", 1, NOW)


def test_json_store_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    first = JsonFileStore(path)
    result = service.apply(FEED, "f.csv", make_shop(), first, NOW)
    reopened = JsonFileStore(path)
    assert reopened.find_applied_run(result.plan.feed_sha256, "memory") is not None
    assert reopened.decisions_for_run(1) == first.decisions_for_run(1)


def test_store_refuses_a_second_applied_run_for_the_same_hash(store: Store) -> None:
    result = service.apply(FEED, "f.csv", make_shop(), store, NOW)
    with pytest.raises(DuplicateFeedError):
        store.save_run(result.run, [])


def test_store_round_trips_runs_and_decisions(store: Store) -> None:
    result = service.apply(FEED, "f.csv", make_shop(), store, NOW)
    assert result.run.id is not None
    [run] = store.list_runs()
    assert run.status is RunStatus.APPLIED
    assert run.created_at == NOW
    assert store.decisions_for_run(result.run.id) == list(result.plan.decisions)


def _break_replace(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(src: object, dst: object) -> None:
        raise OSError("disk full (simulated)")

    monkeypatch.setattr("os.replace", boom)


def test_failed_shop_write_leaves_no_temp_file_and_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a failed save used to leave a *.tmp file behind."""
    path = tmp_path / "shop.json"
    path.write_text(json.dumps({"items": {"A": _item_json()}}), encoding="utf-8")
    shop = SimulatedShop.from_file(path)
    before = path.read_text(encoding="utf-8")
    _break_replace(monkeypatch)
    with pytest.raises(OSError, match="simulated"):
        shop.set_stock("A", 9, parse_ts("2026-11-02T00:00:00Z"))
    assert path.read_text(encoding="utf-8") == before
    assert list(tmp_path.glob("*.tmp")) == []


def test_failed_state_write_leaves_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = JsonFileStore(tmp_path / "state.json")
    _break_replace(monkeypatch)
    with pytest.raises(OSError, match="simulated"):
        service.apply(FEED, "f.csv", make_shop(), store, NOW)
    assert list(tmp_path.glob("*.tmp")) == []


def _item_json() -> dict[str, object]:
    return {"name": "A", "quantity": 1, "stock_updated_at": "2026-11-01T00:00:00Z"}
