from __future__ import annotations

from catalog_sync.feed import parse_feed
from catalog_sync.models import Action, Decision, Plan, Reason
from catalog_sync.reconcile import build_plan
from catalog_sync.shop import SimulatedShop


def plan_for(shop: SimulatedShop, *rows: str) -> Plan:
    data = "sku,quantity,updated_at\n" + "\n".join(rows) + "\n"
    return build_plan(parse_feed(data.encode(), "f.csv"), shop.get_item)


def only(plan: Plan) -> Decision:
    assert len(plan.decisions) == 1
    return plan.decisions[0]


def test_newer_row_is_accepted(shop: SimulatedShop) -> None:
    d = only(plan_for(shop, "A,7,2026-11-30T06:00:00Z"))
    assert (d.action, d.reason, d.old_quantity, d.new_quantity) == (Action.ACCEPT, Reason.OK, 10, 7)


def test_unknown_sku_is_rejected_with_reason(shop: SimulatedShop) -> None:
    d = only(plan_for(shop, "ZZZ,7,2026-11-30T06:00:00Z"))
    assert d.action is Action.REJECT and d.reason is Reason.UNKNOWN_SKU
    assert "never creates products" in d.detail


def test_update_older_than_shop_state_is_stale(shop: SimulatedShop) -> None:
    # B was last updated in the shop at 08:00 on 2026-11-30
    d = only(plan_for(shop, "B,99,2026-11-30T07:59:59Z"))
    assert d.action is Action.REJECT and d.reason is Reason.STALE_UPDATE
    assert "2026-11-30T08:00:00Z" in d.detail


def test_same_timestamp_same_quantity_is_unchanged(shop: SimulatedShop) -> None:
    d = only(plan_for(shop, "B,20,2026-11-30T08:00:00Z"))
    assert d.action is Action.UNCHANGED and d.reason is Reason.NO_CHANGE


def test_same_timestamp_different_quantity_is_a_tie_conflict(shop: SimulatedShop) -> None:
    d = only(plan_for(shop, "B,21,2026-11-30T08:00:00Z"))
    assert d.action is Action.REJECT and d.reason is Reason.TIMESTAMP_TIE_CONFLICT


def test_newer_timestamp_same_quantity_only_refreshes_timestamp(shop: SimulatedShop) -> None:
    d = only(plan_for(shop, "A,10,2026-11-30T06:00:00Z"))
    assert d.action is Action.ACCEPT and d.reason is Reason.TIMESTAMP_REFRESH
    assert d.old_quantity == d.new_quantity == 10


def test_duplicate_sku_latest_timestamp_wins_and_older_is_superseded(shop: SimulatedShop) -> None:
    plan = plan_for(shop, "A,7,2026-11-30T06:00:00Z", "A,3,2026-11-30T07:00:00Z")
    first, second = plan.decisions
    assert first.reason is Reason.DUPLICATE_SUPERSEDED and "line 3" in first.detail
    assert second.action is Action.ACCEPT and second.new_quantity == 3


def test_duplicate_order_in_file_does_not_matter(shop: SimulatedShop) -> None:
    plan = plan_for(shop, "A,3,2026-11-30T07:00:00Z", "A,7,2026-11-30T06:00:00Z")
    assert plan.decisions[0].action is Action.ACCEPT and plan.decisions[0].new_quantity == 3
    assert plan.decisions[1].reason is Reason.DUPLICATE_SUPERSEDED


def test_duplicate_with_equal_timestamp_and_equal_quantity_collapses(shop: SimulatedShop) -> None:
    plan = plan_for(shop, "A,7,2026-11-30T06:00:00Z", "A,7,2026-11-30T06:00:00Z")
    assert [d.action for d in plan.decisions] == [Action.ACCEPT, Action.REJECT]
    assert plan.decisions[1].reason is Reason.DUPLICATE_SUPERSEDED


def test_duplicate_with_equal_timestamp_and_different_quantity_rejects_all(
    shop: SimulatedShop,
) -> None:
    plan = plan_for(shop, "A,7,2026-11-30T06:00:00Z", "A,8,2026-11-30T06:00:00Z")
    assert [d.reason for d in plan.decisions] == [Reason.DUPLICATE_CONFLICT] * 2
    assert plan.n_accepted == 0


def test_invalid_rows_become_rejections_with_line_numbers(shop: SimulatedShop) -> None:
    plan = plan_for(shop, "A,oops,2026-11-30T06:00:00Z", "C,1,2026-11-30T06:00:00Z")
    assert [(d.line, d.reason) for d in plan.decisions] == [
        (2, Reason.INVALID_ROW),
        (3, Reason.OK),
    ]


def test_empty_feed_gives_empty_plan(shop: SimulatedShop) -> None:
    plan = build_plan(parse_feed(b"sku,quantity,updated_at\n", "f.csv"), shop.get_item)
    assert plan.decisions == () and plan.n_accepted == 0


def test_every_row_gets_exactly_one_decision(shop: SimulatedShop) -> None:
    plan = plan_for(
        shop,
        "A,7,2026-11-30T06:00:00Z",
        "A,3,2026-11-30T07:00:00Z",
        "ZZZ,1,2026-11-30T06:00:00Z",
        "B,1,2026-11-29T00:00:00Z",
        "C,x,2026-11-30T06:00:00Z",
    )
    assert [d.line for d in plan.decisions] == [2, 3, 4, 5, 6]
