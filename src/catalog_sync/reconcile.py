"""Pure reconciliation: feed rows + current shop state -> a plan with one decision per row."""

from __future__ import annotations

from collections.abc import Callable

from .models import (
    Action,
    Decision,
    FeedRow,
    ParsedFeed,
    Plan,
    Reason,
    ShopItem,
    fmt_ts,
)

Lookup = Callable[[str], ShopItem | None]


def _resolve_duplicates(rows: list[FeedRow]) -> tuple[FeedRow | None, list[Decision]]:
    """Pick the row that represents a SKU. Latest timestamp wins.

    Several rows at the latest timestamp with different quantities cannot be ordered, so
    none of the rows for that SKU is trusted.
    """
    if len(rows) == 1:
        return rows[0], []
    latest = max(r.updated_at for r in rows)
    top = [r for r in rows if r.updated_at == latest]
    if len({r.quantity for r in top}) > 1:
        lines = ", ".join(str(r.line) for r in top)
        detail = (
            f"lines {lines} share timestamp {fmt_ts(latest)} with different quantities; "
            "cannot pick one, needs a human"
        )
        return None, [
            Decision(
                r.line,
                r.sku,
                Action.REJECT,
                Reason.DUPLICATE_CONFLICT,
                detail,
                new_quantity=r.quantity,
                feed_updated_at=r.updated_at,
            )
            for r in rows
        ]
    winner = top[0]
    losers = [
        Decision(
            r.line,
            r.sku,
            Action.REJECT,
            Reason.DUPLICATE_SUPERSEDED,
            f"superseded by line {winner.line} (feed timestamp {fmt_ts(winner.updated_at)} "
            f"vs {fmt_ts(r.updated_at)})",
            new_quantity=r.quantity,
            feed_updated_at=r.updated_at,
        )
        for r in rows
        if r is not winner
    ]
    return winner, losers


def _evaluate(row: FeedRow, item: ShopItem | None) -> Decision:
    if item is None:
        return Decision(
            row.line,
            row.sku,
            Action.REJECT,
            Reason.UNKNOWN_SKU,
            "SKU is not in the shop catalog; this tool never creates products",
            new_quantity=row.quantity,
            feed_updated_at=row.updated_at,
        )
    shop_ts = item.stock_updated_at
    if row.updated_at < shop_ts:
        return Decision(
            row.line,
            row.sku,
            Action.REJECT,
            Reason.STALE_UPDATE,
            f"feed timestamp {fmt_ts(row.updated_at)} is older than the shop's "
            f"stock timestamp {fmt_ts(shop_ts)}",
            old_quantity=item.quantity,
            new_quantity=row.quantity,
            feed_updated_at=row.updated_at,
        )
    if row.updated_at == shop_ts:
        if row.quantity == item.quantity:
            return Decision(
                row.line,
                row.sku,
                Action.UNCHANGED,
                Reason.NO_CHANGE,
                "same quantity and same timestamp as the shop",
                old_quantity=item.quantity,
                new_quantity=row.quantity,
                feed_updated_at=row.updated_at,
            )
        return Decision(
            row.line,
            row.sku,
            Action.REJECT,
            Reason.TIMESTAMP_TIE_CONFLICT,
            f"same timestamp {fmt_ts(shop_ts)} as the shop but quantity differs "
            f"({item.quantity} in shop, {row.quantity} in feed); cannot tell which is newer",
            old_quantity=item.quantity,
            new_quantity=row.quantity,
            feed_updated_at=row.updated_at,
        )
    if row.quantity == item.quantity:
        return Decision(
            row.line,
            row.sku,
            Action.ACCEPT,
            Reason.TIMESTAMP_REFRESH,
            "quantity already matches; only the stock timestamp moves forward",
            old_quantity=item.quantity,
            new_quantity=row.quantity,
            feed_updated_at=row.updated_at,
        )
    return Decision(
        row.line,
        row.sku,
        Action.ACCEPT,
        Reason.OK,
        f"feed is newer than the shop ({fmt_ts(row.updated_at)} > {fmt_ts(shop_ts)})",
        old_quantity=item.quantity,
        new_quantity=row.quantity,
        feed_updated_at=row.updated_at,
    )


def build_plan(feed: ParsedFeed, lookup: Lookup) -> Plan:
    decisions: list[Decision] = [
        Decision(bad.line, bad.sku, Action.REJECT, Reason.INVALID_ROW, bad.error)
        for bad in feed.invalid
    ]
    groups: dict[str, list[FeedRow]] = {}
    for row in feed.rows:
        groups.setdefault(row.sku, []).append(row)
    for sku, rows in groups.items():
        winner, rejected = _resolve_duplicates(rows)
        decisions.extend(rejected)
        if winner is not None:
            decisions.append(_evaluate(winner, lookup(sku)))
    decisions.sort(key=lambda d: d.line)
    return Plan(feed_name=feed.name, feed_sha256=feed.sha256, decisions=tuple(decisions))
