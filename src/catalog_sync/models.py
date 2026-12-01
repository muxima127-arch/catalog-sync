"""Plain data types shared by every module. No I/O here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def fmt_ts(value: datetime) -> str:
    """Format an aware datetime as UTC, e.g. 2026-11-30T07:30:00Z."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(text: str) -> datetime:
    """Parse an ISO 8601 timestamp that carries a UTC offset. Naive values are refused."""
    value = datetime.fromisoformat(text.strip())
    if value.tzinfo is None:
        raise ValueError("timestamp has no UTC offset (use e.g. 2026-11-30T07:30:00Z)")
    return value.astimezone(UTC)


class Action(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    UNCHANGED = "unchanged"


class Reason(StrEnum):
    OK = "ok"
    TIMESTAMP_REFRESH = "timestamp_refresh"
    NO_CHANGE = "no_change"
    INVALID_ROW = "invalid_row"
    UNKNOWN_SKU = "unknown_sku"
    STALE_UPDATE = "stale_update"
    TIMESTAMP_TIE_CONFLICT = "timestamp_tie_conflict"
    DUPLICATE_SUPERSEDED = "duplicate_superseded"
    DUPLICATE_CONFLICT = "duplicate_conflict"


@dataclass(frozen=True)
class FeedRow:
    line: int
    sku: str
    quantity: int
    updated_at: datetime


@dataclass(frozen=True)
class InvalidRow:
    line: int
    sku: str
    error: str


@dataclass(frozen=True)
class ParsedFeed:
    name: str
    sha256: str
    rows: tuple[FeedRow, ...]
    invalid: tuple[InvalidRow, ...]


@dataclass(frozen=True)
class ShopItem:
    sku: str
    name: str
    quantity: int
    stock_updated_at: datetime


@dataclass(frozen=True)
class Decision:
    line: int
    sku: str
    action: Action
    reason: Reason
    detail: str
    old_quantity: int | None = None
    new_quantity: int | None = None
    feed_updated_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "line": self.line,
            "sku": self.sku,
            "action": self.action.value,
            "reason": self.reason.value,
            "detail": self.detail,
            "old_quantity": self.old_quantity,
            "new_quantity": self.new_quantity,
            "feed_updated_at": fmt_ts(self.feed_updated_at) if self.feed_updated_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Decision:
        ts = data["feed_updated_at"]
        return cls(
            line=data["line"],
            sku=data["sku"],
            action=Action(data["action"]),
            reason=Reason(data["reason"]),
            detail=data["detail"],
            old_quantity=data["old_quantity"],
            new_quantity=data["new_quantity"],
            feed_updated_at=parse_ts(ts) if ts else None,
        )


@dataclass(frozen=True)
class Plan:
    feed_name: str
    feed_sha256: str
    decisions: tuple[Decision, ...]

    def _count(self, action: Action) -> int:
        return sum(1 for d in self.decisions if d.action is action)

    @property
    def accepted(self) -> tuple[Decision, ...]:
        return tuple(d for d in self.decisions if d.action is Action.ACCEPT)

    @property
    def n_accepted(self) -> int:
        return self._count(Action.ACCEPT)

    @property
    def n_rejected(self) -> int:
        return self._count(Action.REJECT)

    @property
    def n_unchanged(self) -> int:
        return self._count(Action.UNCHANGED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "feed_name": self.feed_name,
            "feed_sha256": self.feed_sha256,
            "summary": {
                "accepted": self.n_accepted,
                "rejected": self.n_rejected,
                "unchanged": self.n_unchanged,
            },
            "decisions": [d.to_dict() for d in self.decisions],
        }


class RunMode(StrEnum):
    PREVIEW = "preview"
    APPLY = "apply"


class RunStatus(StrEnum):
    PREVIEWED = "previewed"
    APPLIED = "applied"
    SKIPPED_DUPLICATE = "skipped_duplicate"


@dataclass(frozen=True)
class RunRecord:
    id: int | None
    feed_hash: str
    feed_name: str
    mode: RunMode
    status: RunStatus
    created_at: datetime
    accepted: int
    rejected: int
    unchanged: int
    shop_id: str = "default"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "feed_hash": self.feed_hash,
            "feed_name": self.feed_name,
            "mode": self.mode.value,
            "status": self.status.value,
            "created_at": fmt_ts(self.created_at),
            "accepted": self.accepted,
            "rejected": self.rejected,
            "unchanged": self.unchanged,
            "shop_id": self.shop_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunRecord:
        return cls(
            id=data["id"],
            feed_hash=data["feed_hash"],
            feed_name=data["feed_name"],
            mode=RunMode(data["mode"]),
            status=RunStatus(data["status"]),
            created_at=parse_ts(data["created_at"]),
            accepted=data["accepted"],
            rejected=data["rejected"],
            unchanged=data["unchanged"],
            shop_id=data.get("shop_id", "default"),
        )
