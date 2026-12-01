"""Command line interface: preview, apply, history, init-db."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from . import service
from .feed import FeedError
from .models import parse_ts
from .report import render_decision, render_plan, render_run, render_sku_history
from .shop import SimulatedShop
from .store import JsonFileStore, MemoryStore, Store

ENV_DB = "CATALOG_SYNC_DATABASE_URL"


def _store_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--state", type=Path, help="JSON file used as the history store")
    parser.add_argument(
        "--database-url", help=f"PostgreSQL URL for the history store (or set {ENV_DB})"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="catalog-sync", description=__doc__)
    parser.add_argument(
        "--now", help="override the clock (ISO 8601 with offset); for reproducible demos"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("preview", "propose changes and log decisions; the shop is not modified"),
        ("apply", "apply accepted changes to the shop and record the run"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("feed", type=Path)
        p.add_argument("--shop", type=Path, required=True, help="simulated shop JSON file")
        p.add_argument("--json", action="store_true", help="print the plan as JSON")
        p.add_argument(
            "--shop-id",
            help="name of this shop in the history (default: the resolved path of --shop); "
            "a feed already applied to one shop id is only skipped for that shop id",
        )
        _store_args(p)
    hist = sub.add_parser("history", help="show recorded runs and decisions")
    hist.add_argument("--run", type=int, help="show the decisions of one run")
    hist.add_argument("--sku", help="show every decision recorded for one SKU")
    _store_args(hist)
    init = sub.add_parser("init-db", help="create the PostgreSQL tables")
    init.add_argument("--database-url")
    return parser


def _open_store(args: argparse.Namespace) -> Store:
    url = args.database_url or os.environ.get(ENV_DB)
    if url and args.state:
        raise SystemExit("error: use either --state or a database URL, not both")
    if url:
        from .pg_store import PostgresStore

        return PostgresStore.connect(url)
    if args.state:
        return JsonFileStore(args.state)
    return MemoryStore()


def _database_errors() -> tuple[type[BaseException], ...]:
    try:
        import psycopg
    except ImportError:
        return ()
    return (psycopg.Error,)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    now = parse_ts(args.now) if args.now else datetime.now(UTC)
    try:
        if args.command == "init-db":
            from .pg_store import PostgresStore

            url = args.database_url or os.environ.get(ENV_DB)
            if not url:
                print(f"error: pass --database-url or set {ENV_DB}", file=sys.stderr)
                return 2
            PostgresStore.connect(url).init_schema()
            print("schema ready")
            return 0

        store = _open_store(args)
        if args.command == "history":
            if args.run is not None:
                for d in store.decisions_for_run(args.run):
                    print(render_decision(d))
            elif args.sku:
                print(render_sku_history(store.history_for_sku(args.sku)))
            else:
                for run in store.list_runs():
                    print(render_run(run))
            return 0

        shop = SimulatedShop.from_file(args.shop, args.shop_id)
        data = args.feed.read_bytes()
        if args.command == "preview":
            result = service.preview(data, args.feed.name, shop, store, now)
            title = "PREVIEW (shop not modified)"
        else:
            result = service.apply(data, args.feed.name, shop, store, now)
            title = "APPLIED"
        if result.already_applied is not None:
            prev = result.already_applied
            print(
                f"SKIPPED: feed {args.feed.name} (sha256 {prev.feed_hash[:12]}) was already "
                f"applied in run {prev.id}. Nothing changed."
            )
            return 0
        if args.json:
            print(json.dumps(result.plan.to_dict(), indent=2))
        else:
            print(render_plan(result.plan, title))
        return 0
    except FeedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except _database_errors() as exc:
        # The message is not printed: a malformed URL error can echo part of the URL,
        # including a password.
        print(
            f"error: could not use the PostgreSQL database ({type(exc).__name__}). "
            "Check the URL and that the server is reachable.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
