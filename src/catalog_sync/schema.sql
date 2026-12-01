CREATE TABLE IF NOT EXISTS sync_runs (
    id          BIGSERIAL PRIMARY KEY,
    feed_hash   TEXT        NOT NULL,
    feed_name   TEXT        NOT NULL,
    mode        TEXT        NOT NULL CHECK (mode IN ('preview', 'apply')),
    status      TEXT        NOT NULL CHECK (status IN ('previewed', 'applied', 'skipped_duplicate')),
    created_at  TIMESTAMPTZ NOT NULL,
    accepted    INTEGER     NOT NULL,
    rejected    INTEGER     NOT NULL,
    unchanged   INTEGER     NOT NULL
);

-- Upgrade path for databases created before shops were tracked per run.
ALTER TABLE sync_runs ADD COLUMN IF NOT EXISTS shop_id TEXT NOT NULL DEFAULT 'default';
DROP INDEX IF EXISTS sync_runs_one_applied_per_feed;

-- At most one applied run per feed hash and shop. This protects the history table only:
-- the shop itself is written before the run is recorded (see service.apply).
CREATE UNIQUE INDEX IF NOT EXISTS sync_runs_one_applied_per_feed_and_shop
    ON sync_runs (shop_id, feed_hash) WHERE status = 'applied';

CREATE TABLE IF NOT EXISTS sync_decisions (
    id               BIGSERIAL PRIMARY KEY,
    run_id           BIGINT      NOT NULL REFERENCES sync_runs (id) ON DELETE CASCADE,
    line             INTEGER     NOT NULL,
    sku              TEXT        NOT NULL,
    action           TEXT        NOT NULL CHECK (action IN ('accept', 'reject', 'unchanged')),
    reason           TEXT        NOT NULL,
    detail           TEXT        NOT NULL,
    old_quantity     INTEGER,
    new_quantity     INTEGER,
    feed_updated_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS sync_decisions_sku ON sync_decisions (sku, run_id);
