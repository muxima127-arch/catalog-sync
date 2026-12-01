"""Orchestration: preview and apply a feed against a shop, recording history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .feed import parse_feed
from .models import Plan, RunMode, RunRecord, RunStatus
from .reconcile import build_plan
from .shop import ShopAdapter
from .store import DuplicateFeedError, Store


@dataclass(frozen=True)
class SyncResult:
    plan: Plan
    run: RunRecord
    already_applied: RunRecord | None = None


def _record(plan: Plan, mode: RunMode, status: RunStatus, now: datetime, shop_id: str) -> RunRecord:
    return RunRecord(
        id=None,
        feed_hash=plan.feed_sha256,
        feed_name=plan.feed_name,
        mode=mode,
        status=status,
        created_at=now,
        accepted=plan.n_accepted,
        rejected=plan.n_rejected,
        unchanged=plan.n_unchanged,
        shop_id=shop_id,
    )


def preview(data: bytes, name: str, shop: ShopAdapter, store: Store, now: datetime) -> SyncResult:
    """Build the plan and log every decision. The shop is not touched."""
    plan = build_plan(parse_feed(data, name), shop.get_item)
    record = _record(plan, RunMode.PREVIEW, RunStatus.PREVIEWED, now, shop.shop_id)
    run = store.save_run(record, list(plan.decisions))
    return SyncResult(plan, run)


def _skipped(
    plan: Plan, previous: RunRecord, shop: ShopAdapter, store: Store, now: datetime
) -> SyncResult:
    record = _record(plan, RunMode.APPLY, RunStatus.SKIPPED_DUPLICATE, now, shop.shop_id)
    return SyncResult(plan, store.save_run(record, []), already_applied=previous)


def apply(data: bytes, name: str, shop: ShopAdapter, store: Store, now: datetime) -> SyncResult:
    """Apply accepted changes to the shop, then record the run.

    Idempotency has two layers: a feed whose bytes were already applied to this shop is
    skipped (hash check, per shop), and any row whose timestamp is not newer than the shop's
    is not applied again (so a re-exported file with the same content changes nothing).

    If another process records the same feed between the check and our save, the store raises
    DuplicateFeedError. The shop writes have happened by then, but both processes computed the
    same plan, so they wrote the same values. We report the run as skipped. There is no lock.
    """
    feed = parse_feed(data, name)
    previous = store.find_applied_run(feed.sha256, shop.shop_id)
    if previous is not None:
        return _skipped(Plan(feed.name, feed.sha256, ()), previous, shop, store, now)

    plan = build_plan(feed, shop.get_item)
    for decision in plan.accepted:
        assert decision.new_quantity is not None and decision.feed_updated_at is not None
        shop.set_stock(decision.sku, decision.new_quantity, decision.feed_updated_at)
    record = _record(plan, RunMode.APPLY, RunStatus.APPLIED, now, shop.shop_id)
    try:
        run = store.save_run(record, list(plan.decisions))
    except DuplicateFeedError:
        winner = store.find_applied_run(feed.sha256, shop.shop_id)
        if winner is None:
            raise
        return _skipped(Plan(feed.name, feed.sha256, ()), winner, shop, store, now)
    return SyncResult(plan, run)
