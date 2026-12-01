"""Plain-text rendering of plans and history."""

from __future__ import annotations

from .models import Decision, Plan, RunRecord, fmt_ts


def _change(d: Decision) -> str:
    if d.old_quantity is None and d.new_quantity is None:
        return "-"
    old = "" if d.old_quantity is None else str(d.old_quantity)
    new = "?" if d.new_quantity is None else str(d.new_quantity)
    return f"{old} -> {new}".strip()


def render_decision(d: Decision) -> str:
    return (
        f"{d.action.value.upper():<9} line {d.line:<3} {d.sku:<15} {_change(d):<10} "
        f"[{d.reason.value}] {d.detail}"
    )


def render_plan(plan: Plan, title: str) -> str:
    lines = [
        f"{title}: {plan.feed_name}  (sha256 {plan.feed_sha256[:12]})",
        *(render_decision(d) for d in plan.decisions),
        f"Summary: {plan.n_accepted} accepted, {plan.n_rejected} rejected, "
        f"{plan.n_unchanged} unchanged",
    ]
    return "\n".join(lines)


def render_run(run: RunRecord) -> str:
    return (
        f"run {run.id:<3} {run.mode.value:<8} {run.status.value:<18} {run.feed_name} "
        f"sha256 {run.feed_hash[:12]}  accepted={run.accepted} rejected={run.rejected} "
        f"unchanged={run.unchanged}  at {fmt_ts(run.created_at)}"
    )


def render_sku_history(entries: list[tuple[RunRecord, Decision]]) -> str:
    if not entries:
        return "no history for this SKU"
    out = []
    for run, d in entries:
        out.append(f"run {run.id} ({run.mode.value}/{run.status.value}) {render_decision(d)}")
    return "\n".join(out)
