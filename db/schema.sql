-- Early-Trend Product Screener — schema (v1)
-- Run this once against your Postgres instance (Neon / Supabase free tier both work).

CREATE TABLE IF NOT EXISTS items (
    item_id     SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,          -- e.g. "fidget slug toy"
    category    TEXT NOT NULL DEFAULT 'novelty_gadget_kids',
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id   BIGSERIAL PRIMARY KEY,
    item_id       INT NOT NULL REFERENCES items(item_id) ON DELETE CASCADE,
    source        TEXT NOT NULL,               -- 'google_trends' | 'youtube' | 'marketplace_amazon_in'
    snapshot_date DATE NOT NULL,
    metric_name   TEXT NOT NULL,               -- 'search_index' | 'view_count_growth' | 'bsr_rank'
    metric_value  NUMERIC NOT NULL,
    raw_payload   JSONB,                       -- raw API response, kept for debugging/reprocessing
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (item_id, source, snapshot_date, metric_name)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_item_date ON snapshots (item_id, snapshot_date);
CREATE INDEX IF NOT EXISTS idx_snapshots_source_date ON snapshots (source, snapshot_date);

CREATE TABLE IF NOT EXISTS scores (
    score_id            BIGSERIAL PRIMARY KEY,
    item_id             INT NOT NULL REFERENCES items(item_id) ON DELETE CASCADE,
    score_date          DATE NOT NULL,
    breakout_score      NUMERIC NOT NULL,
    stage               TEXT NOT NULL,          -- 'contraction' | 'early_breakout' | 'confirmed_breakout' | 'late' | 'no_signal'
    sources_confirming  INT NOT NULL DEFAULT 0,
    details             JSONB,                  -- per-source z-scores, stddevs etc — for tuning/debugging
    computed_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (item_id, score_date)
);

CREATE INDEX IF NOT EXISTS idx_scores_date ON scores (score_date, breakout_score DESC);
