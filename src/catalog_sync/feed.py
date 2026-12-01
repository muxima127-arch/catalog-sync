"""Parse a supplier CSV feed. Bad rows are collected, not raised: they become rejections."""

from __future__ import annotations

import csv
import hashlib
import io

from .models import FeedRow, InvalidRow, ParsedFeed, parse_ts

REQUIRED_COLUMNS = ("sku", "quantity", "updated_at")


class FeedError(Exception):
    """The feed as a whole is unusable (empty, wrong header, not UTF-8)."""


def parse_feed(data: bytes, name: str) -> ParsedFeed:
    digest = hashlib.sha256(data).hexdigest()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FeedError(f"{name}: feed is not valid UTF-8") from exc
    if not text.strip():
        raise FeedError(f"{name}: feed is empty")

    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        raise FeedError(
            f"{name}: missing required column(s): {', '.join(missing)} "
            f"(found: {', '.join(header) or 'none'})"
        )
    reader.fieldnames = header

    rows: list[FeedRow] = []
    invalid: list[InvalidRow] = []
    for raw in reader:
        line = reader.line_num
        sku = (raw.get("sku") or "").strip()
        if None in raw:
            invalid.append(InvalidRow(line, sku, "too many columns"))
            continue
        if not sku:
            invalid.append(InvalidRow(line, sku, "empty sku"))
            continue
        qty_text = (raw.get("quantity") or "").strip()
        try:
            quantity = int(qty_text)
        except ValueError:
            invalid.append(InvalidRow(line, sku, f"quantity {qty_text!r} is not an integer"))
            continue
        if quantity < 0:
            invalid.append(InvalidRow(line, sku, f"quantity {quantity} is negative"))
            continue
        try:
            updated_at = parse_ts(raw.get("updated_at") or "")
        except ValueError as exc:
            invalid.append(InvalidRow(line, sku, f"updated_at: {exc}"))
            continue
        rows.append(FeedRow(line, sku, quantity, updated_at))
    return ParsedFeed(name=name, sha256=digest, rows=tuple(rows), invalid=tuple(invalid))
