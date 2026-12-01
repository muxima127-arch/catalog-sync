from __future__ import annotations

from catalog_sync import service
from catalog_sync.models import Decision, Reason, RunMode, RunRecord, RunStatus, parse_ts
from catalog_sync.shop import SimulatedShop
from catalog_sync.store import MemoryStore, Store

from .conftest import NOW, make_shop

FEED = (
    b"sku,quantity,updated_at\n"
    b"A,7,2026-11-30T06:00:00Z\n"
    b"A,3,2026-11-30T07:00:00Z\n"
    b"B,99,2026-11-30T07:00:00Z\n"
    b"ZZZ,1,2026-11-30T07:00:00Z\n"
)


def test_preview_logs_decisions_but_does_not_touch_the_shop(
    shop: SimulatedShop, store: Store
) -> None:
    before = shop.snapshot()
    result = service.preview(FEED, "f.csv", shop, store, NOW)
    assert shop.snapshot() == before
    assert result.run.status is RunStatus.PREVIEWED
    assert result.run.id is not None
    assert len(store.decisions_for_run(result.run.id)) == 4
    # a preview never blocks a later apply of the same feed
    assert store.find_applied_run(result.plan.feed_sha256, "memory") is None


def test_apply_changes_only_accepted_rows(shop: SimulatedShop, store: Store) -> None:
    result = service.apply(FEED, "f.csv", shop, store, NOW)
    snap = shop.snapshot()
    assert snap["A"] == (3, "2026-11-30T07:00:00Z")
    assert snap["B"] == (20, "2026-11-30T08:00:00Z")  # stale row rejected
    assert result.run.status is RunStatus.APPLIED
    assert (result.run.accepted, result.run.rejected) == (1, 3)


def test_reapplying_the_same_feed_is_skipped(shop: SimulatedShop, store: Store) -> None:
    first = service.apply(FEED, "f.csv", shop, store, NOW)
    after_first = shop.snapshot()
    second = service.apply(FEED, "f.csv", shop, store, NOW)
    assert second.already_applied is not None
    assert second.already_applied.id == first.run.id
    assert second.run.status is RunStatus.SKIPPED_DUPLICATE
    assert shop.snapshot() == after_first
    applied = [r for r in store.list_runs() if r.status is RunStatus.APPLIED]
    assert len(applied) == 1


def test_same_content_in_different_bytes_changes_nothing(shop: SimulatedShop, store: Store) -> None:
    service.apply(FEED, "f.csv", shop, store, NOW)
    after_first = shop.snapshot()
    reexport = FEED + b"\n"  # new hash, same rows
    result = service.apply(reexport, "f2.csv", shop, store, NOW)
    assert result.already_applied is None
    assert result.plan.n_accepted == 0
    assert shop.snapshot() == after_first
    # the row that was accepted the first time is now a no-op
    a_decisions = [d for d in result.plan.decisions if d.sku == "A" and d.line == 3]
    assert a_decisions[0].reason is Reason.NO_CHANGE


def test_older_feed_applied_after_newer_one_is_rejected_as_stale(
    shop: SimulatedShop, store: Store
) -> None:
    newer = b"sku,quantity,updated_at\nC,50,2026-11-30T10:00:00Z\n"
    older = b"sku,quantity,updated_at\nC,1,2026-11-30T09:00:00Z\n"
    service.apply(newer, "newer.csv", shop, store, NOW)
    result = service.apply(older, "older.csv", shop, store, NOW)
    assert result.plan.decisions[0].reason is Reason.STALE_UPDATE
    assert shop.snapshot()["C"] == (50, "2026-11-30T10:00:00Z")


def test_manual_shop_edit_newer_than_feed_wins(shop: SimulatedShop, store: Store) -> None:
    shop.set_stock("C", 77, parse_ts("2026-11-30T11:00:00Z"))
    feed = b"sku,quantity,updated_at\nC,1,2026-11-30T09:00:00Z\n"
    result = service.apply(feed, "f.csv", shop, store, NOW)
    assert result.plan.decisions[0].reason is Reason.STALE_UPDATE
    assert shop.snapshot()["C"][0] == 77


def test_history_for_sku_lists_every_decision_in_run_order(
    shop: SimulatedShop, store: Store
) -> None:
    service.preview(FEED, "f.csv", shop, store, NOW)
    service.apply(FEED, "f.csv", make_shop(), store, NOW)
    entries = store.history_for_sku("A")
    assert [(run.id, d.line) for run, d in entries] == [(1, 2), (1, 3), (2, 2), (2, 3)]
    assert store.history_for_sku("NOPE") == []


class _RacingStore(MemoryStore):
    """Simulates a second process that records the same feed between our check and our save."""

    def __init__(self, rival: RunRecord) -> None:
        super().__init__()
        self._rival = rival
        self._raced = False

    def find_applied_run(self, feed_hash: str, shop_id: str) -> RunRecord | None:
        if not self._raced:
            self._raced = True
            return None  # the check passes, then the rival wins the insert
        return super().find_applied_run(feed_hash, shop_id)

    def save_run(self, run: RunRecord, decisions: list[Decision]) -> RunRecord:
        if run.status is RunStatus.APPLIED and not self._runs:
            super().save_run(self._rival, [])
        return super().save_run(run, decisions)


def test_losing_an_apply_race_is_reported_as_skipped_not_as_a_crash(shop: SimulatedShop) -> None:
    """Regression: DuplicateFeedError used to escape apply() as a traceback."""
    plan_hash = service.preview(FEED, "f.csv", make_shop(), MemoryStore(), NOW).plan.feed_sha256
    rival = RunRecord(
        None, plan_hash, "f.csv", RunMode.APPLY, RunStatus.APPLIED, NOW, 1, 3, 0, "memory"
    )
    store = _RacingStore(rival)
    result = service.apply(FEED, "f.csv", shop, store, NOW)
    assert result.already_applied is not None
    assert result.run.status is RunStatus.SKIPPED_DUPLICATE
    applied = [r for r in store.list_runs() if r.status is RunStatus.APPLIED]
    assert len(applied) == 1


def test_applied_feed_does_not_block_another_shop(store: Store) -> None:
    first = service.apply(FEED, "f.csv", make_shop("shop-1"), store, NOW)
    other = make_shop("shop-2")
    result = service.apply(FEED, "f.csv", other, store, NOW)
    assert first.run.status is RunStatus.APPLIED
    assert result.already_applied is None
    assert result.run.status is RunStatus.APPLIED
    assert other.snapshot()["A"] == (3, "2026-11-30T07:00:00Z")
    again = service.apply(FEED, "f.csv", make_shop("shop-2"), store, NOW)
    assert again.already_applied is not None
