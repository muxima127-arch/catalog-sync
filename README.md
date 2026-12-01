# catalog-sync

Reconcile the stock of a shop with a supplier CSV feed. It proposes changes first, explains
every rejection, never applies the same feed twice, and keeps a history of every decision.

Status: early prototype. The shop is **simulated** (a JSON file). There is no adapter for a
real shop platform. Not production-ready.

## The problem

A supplier sends a stock feed every day. The feed is messy in ways that cost money:

- the same SKU appears twice with different quantities;
- it lists products the shop does not sell;
- some rows are older than what the shop already knows (someone corrected the stock by hand
  this morning, and the feed was exported at dawn);
- the same file gets imported twice because a job was retried.

Blindly writing the feed into the shop overwrites good data with stale data and double-applies
retries. `catalog-sync` turns each feed into a **plan**: every row gets one decision, accepted or
rejected, with a reason code and a sentence of justification. Only accepted rows touch the
shop, and only in `apply` mode. Every run and decision is stored, so you can answer "why is this
SKU at 33?" later.

This is about syncing sources, resolving conflicts and keeping history. It is not an order or
fulfilment tool.

## Rules

For each SKU in the feed, in this order:

| Case | Decision | Reason code |
| --- | --- | --- |
| Row cannot be parsed (empty SKU, non-integer or negative quantity, timestamp without offset) | reject | `invalid_row` |
| SKU repeated, rows have different timestamps | newest wins; older rows rejected | `duplicate_superseded` |
| SKU repeated, newest rows share a timestamp but disagree on quantity | all rows for the SKU rejected | `duplicate_conflict` |
| SKU not in the shop | reject (products are never created) | `unknown_sku` |
| Feed timestamp older than the shop's stock timestamp | reject | `stale_update` |
| Same timestamp as the shop, different quantity | reject | `timestamp_tie_conflict` |
| Same timestamp and quantity as the shop | nothing to do | `no_change` |
| Newer timestamp, same quantity | accept, only the timestamp moves | `timestamp_refresh` |
| Newer timestamp, different quantity | accept | `ok` |

Feed format: UTF-8 CSV with the columns `sku`, `quantity`, `updated_at` (ISO 8601 **with** a UTC
offset, for example `2026-11-30T07:30:00Z`).

## Install

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). Dependencies are locked in `uv.lock`.

```bash
uv sync --locked --all-extras     # creates .venv; add --no-dev to skip the test tools
uv run catalog-sync --help
```

The core has no runtime dependencies. `psycopg` is only needed for the PostgreSQL store; it is
installed by `--all-extras` (or `--extra postgres`). The package is not published to PyPI, so
there is no `pip install catalog-sync`: work from a clone.

## Usage

```bash
catalog-sync preview FEED.csv --shop shop.json [--shop-id NAME] [--state FILE | --database-url URL] [--json]
catalog-sync apply   FEED.csv --shop shop.json [--shop-id NAME] [--state FILE | --database-url URL] [--json]
catalog-sync history [--run N | --sku SKU]     [--state state.json | --database-url URL]
catalog-sync init-db --database-url URL        # creates the PostgreSQL tables
```

History store, in order of precedence: `--database-url` or the `CATALOG_SYNC_DATABASE_URL`
environment variable (PostgreSQL), `--state FILE` (JSON file), otherwise in memory (lost when
the process exits). A feed is "already applied" per shop: the shop is identified by `--shop-id`,
or by the resolved path of the `--shop` file when that is not given (so moving the file changes
its identity; pass `--shop-id` to keep it). `--now ISO_TIMESTAMP` overrides the clock so demos are reproducible.

## Reproducible example (synthetic data)

`examples/shop.json` is a 7-product simulated shop. `examples/feed_2026-11-30.csv` is a feed
with a repeated SKU, a timestamp tie, an unknown product, a stale row and an invalid row. The
script below uses the JSON-file store, so it needs no database and no network.

```bash
uv sync --locked --all-extras
bash examples/demo.sh
```

Real output of that command (run on macOS arm64, Apple M2, uv-managed CPython 3.12.13):

```text
$ catalog-sync preview examples/feed_2026-11-30.csv
PREVIEW (shop not modified): feed_2026-11-30.csv  (sha256 fa3dbe11e85a)
REJECT    line 2   MUG-BLUE        -> 35      [duplicate_superseded] superseded by line 3 (feed timestamp 2026-11-30T07:30:00Z vs 2026-11-30T06:00:00Z)
ACCEPT    line 3   MUG-BLUE        40 -> 33   [ok] feed is newer than the shop (2026-11-30T07:30:00Z > 2026-11-28T09:00:00Z)
ACCEPT    line 4   MUG-RED         25 -> 25   [timestamp_refresh] quantity already matches; only the stock timestamp moves forward
REJECT    line 5   TEA-GREEN-100   12 -> 20   [stale_update] feed timestamp 2026-11-30T06:00:00Z is older than the shop's stock timestamp 2026-11-30T08:30:00Z
ACCEPT    line 6   TEA-BLACK-100   30 -> 18   [ok] feed is newer than the shop (2026-11-30T06:00:00Z > 2026-11-28T09:00:00Z)
REJECT    line 7   GHOST-SKU-9     -> 5       [unknown_sku] SKU is not in the shop catalog; this tool never creates products
REJECT    line 8   NOTEBOOK-A5     -> 48      [duplicate_conflict] lines 8, 9 share timestamp 2026-11-30T05:00:00Z with different quantities; cannot pick one, needs a human
REJECT    line 9   NOTEBOOK-A5     -> 52      [duplicate_conflict] lines 8, 9 share timestamp 2026-11-30T05:00:00Z with different quantities; cannot pick one, needs a human
REJECT    line 10  PEN-BLACK       -          [invalid_row] quantity -3 is negative
UNCHANGED line 11  TOTE-NAT        15 -> 15   [no_change] same quantity and same timestamp as the shop
Summary: 3 accepted, 6 rejected, 1 unchanged

$ catalog-sync apply examples/feed_2026-11-30.csv
Summary: 3 accepted, 6 rejected, 1 unchanged

$ catalog-sync apply examples/feed_2026-11-30.csv   # same file again
SKIPPED: feed feed_2026-11-30.csv (sha256 fa3dbe11e85a) was already applied in run 2. Nothing changed.

$ catalog-sync apply examples/feed_bad_header.csv   # provoked failure
error: feed_bad_header.csv: missing required column(s): sku, quantity, updated_at (found: code, qty, when)
exit code: 2

$ catalog-sync history
run 1   preview  previewed          feed_2026-11-30.csv sha256 fa3dbe11e85a  accepted=3 rejected=6 unchanged=1  at 2026-11-30T12:00:00Z
run 2   apply    applied            feed_2026-11-30.csv sha256 fa3dbe11e85a  accepted=3 rejected=6 unchanged=1  at 2026-11-30T12:01:00Z
run 3   apply    skipped_duplicate  feed_2026-11-30.csv sha256 fa3dbe11e85a  accepted=0 rejected=0 unchanged=0  at 2026-11-30T12:02:00Z

$ catalog-sync history --sku MUG-BLUE
run 1 (preview/previewed) REJECT    line 2   MUG-BLUE        -> 35      [duplicate_superseded] superseded by line 3 (feed timestamp 2026-11-30T07:30:00Z vs 2026-11-30T06:00:00Z)
run 1 (preview/previewed) ACCEPT    line 3   MUG-BLUE        40 -> 33   [ok] feed is newer than the shop (2026-11-30T07:30:00Z > 2026-11-28T09:00:00Z)
run 2 (apply/applied) REJECT    line 2   MUG-BLUE        -> 35      [duplicate_superseded] superseded by line 3 (feed timestamp 2026-11-30T07:30:00Z vs 2026-11-30T06:00:00Z)
run 2 (apply/applied) ACCEPT    line 3   MUG-BLUE        40 -> 33   [ok] feed is newer than the shop (2026-11-30T07:30:00Z > 2026-11-28T09:00:00Z)
```

How to read it:

- `MUG-BLUE` appears twice. Line 3 is newer, so line 3 is accepted (40 -> 33) and line 2 is
  rejected as superseded, with the winning line named.
- `TEA-GREEN-100` is **rejected as stale**: the shop was updated at 08:30 and the feed row is
  from 06:00. The shop keeps its 12 units.
- `GHOST-SKU-9` is unknown and is not created.
- `NOTEBOOK-A5` has two rows with the same timestamp and different quantities (48 and 52).
  Neither can be trusted, so both are rejected for a human to look at.
- `PEN-BLACK` has a negative quantity and is rejected as an invalid row.
- `MUG-RED` already had 25 units: only its stock timestamp moves forward, so an older row for
  the same SKU in a later feed cannot sneak in.
- Preview (run 1) wrote nothing to the shop but logged all decisions. Apply (run 2) changed the
  shop. The second apply of the same file (run 3) was skipped by the feed hash.

## Provoked failure

The demo feeds `examples/feed_bad_header.csv`, whose header is `code,qty,when`. The expected
result is that the whole feed is refused before any row is evaluated, the shop is not touched,
and the exit code is 2. The real output is in the block above:

```text
error: feed_bad_header.csv: missing required column(s): sku, quantity, updated_at (found: code, qty, when)
exit code: 2
```

Row-level problems (the stale, unknown, conflicting and invalid rows in the main feed) are
different: they do not abort the run; they become rejections with reasons.

## Technical decision: two layers of idempotency

Re-applying a feed must not duplicate updates. I used two independent guards:

1. **Feed hash.** The SHA-256 of the file bytes is stored with the run. A second `apply` of the
   same bytes **for the same shop** is skipped and logged as `skipped_duplicate`. In PostgreSQL
   a partial unique index on `(shop_id, feed_hash) WHERE status = 'applied'` guarantees there is
   never a second applied *record*. It does not lock the shop: if two processes race, both
   write the shop (the same values, since they computed the same plan), the loser's insert is
   rejected by the index, and the loser reports the run as skipped instead of crashing.
2. **Per-row timestamps.** A row is only accepted if its `updated_at` is newer than the shop's
   stock timestamp. A re-exported file with new bytes but the same rows (unit-tested) changes
   nothing, because the rows are no longer newer than the shop.

Alternatives considered: a hash only (cheap, but a re-export with a different byte order or
trailing newline would apply twice, and out-of-order feeds could overwrite newer data), or
timestamps only (correct, but it re-evaluates every row on each retry and leaves no record that
a replay happened).

Trade-offs accepted: the run is recorded **after** the shop writes (this is also why a lost
race still writes the shop once more), so a crash in between leaves
the feed unrecorded; retrying is safe because the already-applied rows are now `no_change`. The
shop writes themselves are not transactional (a real shop API would not be either). And once a
feed is applied, the same bytes are never re-evaluated, even if you later want to force them.

A second, smaller decision: the history store sits behind a `Store` protocol with memory, JSON
file and PostgreSQL implementations, so the reconciliation logic is tested without a database
and the PostgreSQL code is covered by a shared contract test.

## Tests

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                       # PostgreSQL cases are skipped
```

PostgreSQL integration tests run when `CATALOG_SYNC_DATABASE_URL` points at a database (the
tests create and drop their own schema):

```bash
CATALOG_SYNC_DATABASE_URL=postgresql://your_user_here:your_password_here@localhost:5432/your_database_here uv run pytest
```

What was actually run (macOS arm64, Apple M2, CPython 3.12.13, psycopg 3.3.9, pytest 9.2.0):

| Run | Result |
| --- | --- |
| ruff check, ruff format --check, mypy (strict), after a clean reinstall from `uv.lock` | all clean |
| `uv run pytest`, no database | 63 passed, 10 skipped (the 10 are the PostgreSQL cases) |

PostgreSQL status, stated narrowly: an earlier revision of the code (before per-shop
idempotency added the `shop_id` column and changed the unique index) passed all 64 tests against
a local PostgreSQL 16.2, a throwaway server from the `pgserver` PyPI package started outside this
repository (no Docker daemon or system PostgreSQL was available; the package is not a project
dependency). **The current revision of `pg_store.py` and `schema.sql` has not been run against
any PostgreSQL server.** PENDING: run the suite with `CATALOG_SYNC_DATABASE_URL` set (the CI
job below does that), and check the schema upgrade path on a database created by the old
schema. The CI workflow has not run either (nothing was pushed), so also PENDING: the first
green run on GitHub and the Python 3.11 and 3.13 matrix entries (only 3.12 was run locally).

CI (`.github/workflows/ci.yml`): a lint/types/tests job on Python 3.11 to 3.13, and a job with a
`postgres:16` service container that runs the whole suite including the PostgreSQL cases.

## Integrations: real versus mocked

- Shop: simulated only (`SimulatedShop`, JSON file). No real shop platform was ever
  contacted. The `ShopAdapter` protocol has two methods (`get_item`, `set_stock`).
- PostgreSQL: the store is written for a real server and its tests use one when
  `CATALOG_SYNC_DATABASE_URL` is set; no mocks are used for it. Verification of the current code
  against a real server is PENDING (see Tests); the 10 PostgreSQL cases were skipped in
  the latest run.
- No network access is used anywhere in the tests.

## Limitations

- One quantity per SKU: no warehouses, variants, reserved stock or prices.
- SKUs are matched exactly (case-sensitive, after trimming spaces).
- The "current state" timestamp is the one the simulated shop stores. Real shops often do not
  expose when stock last changed; a real adapter would need to keep that watermark itself.
- Timestamps must carry a UTC offset; naive timestamps are rejected on purpose.
- No locking between concurrent `apply` runs against the same shop. The database prevents two
  applied *records* for one feed and shop, but it does not stop a second process from writing
  the shop (identical values for the same feed), and two different feeds applied at once can
  interleave.
- Shop identity is the resolved file path unless `--shop-id` is given. History written by
  versions before shops were tracked is labelled `default`, so such a feed can be applied once
  more under the new identity (the per-row timestamp rule still prevents double updates).
- The JSON-file store and shop file are for demos and single-user use.
- No retention policy for history, no authentication, no scheduler.
- No performance measurements were made, so none are claimed.

## License

MIT, see `LICENSE`.
