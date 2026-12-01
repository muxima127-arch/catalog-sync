from __future__ import annotations

import pytest

from catalog_sync.feed import FeedError, parse_feed


def test_parses_valid_rows_and_hashes_bytes() -> None:
    data = b"sku,quantity,updated_at\nA,5,2026-11-30T06:00:00Z\nB,0,2026-11-30T06:00:00+01:00\n"
    feed = parse_feed(data, "f.csv")
    assert [(r.line, r.sku, r.quantity) for r in feed.rows] == [(2, "A", 5), (3, "B", 0)]
    assert feed.rows[1].updated_at.hour == 5  # offset converted to UTC
    assert feed.invalid == ()
    assert feed.sha256 == parse_feed(data, "other-name.csv").sha256


def test_different_bytes_give_different_hash() -> None:
    a = parse_feed(b"sku,quantity,updated_at\n", "f.csv")
    b = parse_feed(b"sku,quantity,updated_at\n\n\n ", "f.csv")
    assert a.sha256 != b.sha256


@pytest.mark.parametrize(
    ("row", "fragment"),
    [
        (",5,2026-11-30T06:00:00Z", "empty sku"),
        ("A,abc,2026-11-30T06:00:00Z", "not an integer"),
        ("A,1.5,2026-11-30T06:00:00Z", "not an integer"),
        ("A,-1,2026-11-30T06:00:00Z", "negative"),
        ("A,5,2026-11-30T06:00:00", "no UTC offset"),
        ("A,5,yesterday", "updated_at"),
        ("A,5,2026-11-30T06:00:00Z,extra", "too many columns"),
        ("A,5", "updated_at"),
    ],
)
def test_bad_rows_are_collected_not_raised(row: str, fragment: str) -> None:
    feed = parse_feed(f"sku,quantity,updated_at\n{row}\n".encode(), "f.csv")
    assert feed.rows == ()
    assert len(feed.invalid) == 1
    assert fragment in feed.invalid[0].error
    assert feed.invalid[0].line == 2


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        (b"", "empty"),
        (b"   \n", "empty"),
        (b"code,qty,when\nA,1,2026-11-30T06:00:00Z\n", "missing required column"),
        (b"\xff\xfe\x00", "UTF-8"),
    ],
)
def test_unusable_feed_raises(data: bytes, fragment: str) -> None:
    with pytest.raises(FeedError, match=fragment):
        parse_feed(data, "f.csv")


def test_header_only_feed_is_valid_and_empty() -> None:
    feed = parse_feed(b"SKU, Quantity ,UPDATED_AT\n", "f.csv")
    assert feed.rows == () and feed.invalid == ()
