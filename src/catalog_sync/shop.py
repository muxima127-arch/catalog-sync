"""Shop adapter interface plus a simulated shop kept in memory or in a JSON file.

A real adapter (Shopify, WooCommerce, ...) would implement the same two methods. None is
included: this project only ships the simulation.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Protocol

from ._io import atomic_write_json
from .models import ShopItem, fmt_ts, parse_ts


class ShopAdapter(Protocol):
    @property
    def shop_id(self) -> str:
        """Stable identity of the shop; feed idempotency is tracked per shop."""
        ...

    def get_item(self, sku: str) -> ShopItem | None: ...

    def set_stock(self, sku: str, quantity: int, stock_updated_at: datetime) -> None: ...


class SimulatedShop:
    """In-memory shop. With a path, every write is saved atomically (temp file + rename)."""

    def __init__(
        self,
        items: dict[str, ShopItem],
        path: Path | None = None,
        shop_id: str | None = None,
    ) -> None:
        self._items = dict(items)
        self._path = path
        # Default identity: the resolved file path (or "memory" when there is no file).
        self._shop_id = shop_id or (str(path.resolve()) if path else "memory")

    @property
    def shop_id(self) -> str:
        return self._shop_id

    @classmethod
    def from_file(cls, path: Path, shop_id: str | None = None) -> SimulatedShop:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items: dict[str, ShopItem] = {}
        for sku, entry in raw["items"].items():
            items[sku] = ShopItem(
                sku=sku,
                name=entry["name"],
                quantity=int(entry["quantity"]),
                stock_updated_at=parse_ts(entry["stock_updated_at"]),
            )
        return cls(items, path, shop_id)

    def get_item(self, sku: str) -> ShopItem | None:
        return self._items.get(sku)

    def set_stock(self, sku: str, quantity: int, stock_updated_at: datetime) -> None:
        current = self._items.get(sku)
        if current is None:
            raise KeyError(f"unknown SKU {sku!r}")
        self._items[sku] = ShopItem(
            sku=sku,
            name=current.name,
            quantity=quantity,
            stock_updated_at=stock_updated_at,
        )
        self._save()

    def snapshot(self) -> dict[str, tuple[int, str]]:
        return {s: (i.quantity, fmt_ts(i.stock_updated_at)) for s, i in self._items.items()}

    def _save(self) -> None:
        if self._path is None:
            return
        payload = {
            "items": {
                sku: {
                    "name": i.name,
                    "quantity": i.quantity,
                    "stock_updated_at": fmt_ts(i.stock_updated_at),
                }
                for sku, i in sorted(self._items.items())
            }
        }
        atomic_write_json(self._path, payload)
