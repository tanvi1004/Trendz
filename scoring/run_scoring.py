"""
Nightly scoring entrypoint. Run via cron after ingestion completes, e.g.:

    30 6 * * * cd /path/to/trend-screener && python -m scoring.run_scoring >> logs/scoring.log 2>&1

Reads recent snapshots per item per source, computes a per-source breakout
score, combines across sources (confirmation logic), and writes one row per
item per day to the `scores` table.
"""
import json
import logging
from datetime import date

from db.connection import get_connection
from scoring.breakout_score import score_single_source, combine_sources, WINDOW_DAYS, RECENT_SCAN_DAYS

MIN_HISTORY_DAYS = WINDOW_DAYS + RECENT_SCAN_DAYS + 1

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def fetch_recent_series(conn, item_id: int, source: str, metric_name: str, up_to_date: date, lookback_days: int):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT snapshot_date, metric_value
            FROM snapshots
            WHERE item_id = %s AND source = %s AND metric_name = %s
              AND snapshot_date <= %s
            ORDER BY snapshot_date ASC
            """,
            (item_id, source, metric_name, up_to_date),
        )
        rows = cur.fetchall()
    # keep only the trailing lookback window (+ a little slack for gaps)
    return [float(r["metric_value"]) for r in rows[-(lookback_days + 5):]]


def get_all_items(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT item_id, name FROM items WHERE is_active = TRUE")
        return cur.fetchall()


def get_distinct_source_metrics(conn, item_id: int):
    """Returns list of (source, metric_name) pairs that have data for this item."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT source, metric_name FROM snapshots WHERE item_id = %s",
            (item_id,),
        )
        return [(r["source"], r["metric_name"]) for r in cur.fetchall()]


def write_score(conn, item_id: int, score_date: date, result):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO scores (item_id, score_date, breakout_score, stage, sources_confirming, details)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (item_id, score_date) DO UPDATE
                SET breakout_score = EXCLUDED.breakout_score,
                    stage = EXCLUDED.stage,
                    sources_confirming = EXCLUDED.sources_confirming,
                    details = EXCLUDED.details,
                    computed_at = now()
            """,
            (
                item_id,
                score_date,
                result.breakout_score,
                result.stage,
                result.details.get("sources_confirming_count", 1 if result.days_since_breakout is not None else 0),
                json.dumps(result.details),
            ),
        )
    conn.commit()


def run(run_date: date = None):
    run_date = run_date or date.today()
    logger.info("Starting scoring run for %s", run_date)

    conn = get_connection()
    items = get_all_items(conn)

    scored, skipped = 0, 0
    for item in items:
        item_id, name = item["item_id"], item["name"]
        source_metric_pairs = get_distinct_source_metrics(conn, item_id)

        if not source_metric_pairs:
            skipped += 1
            continue

        per_source_results = {}
        for source, metric_name in source_metric_pairs:
            series = fetch_recent_series(conn, item_id, source, metric_name, run_date, WINDOW_DAYS + RECENT_SCAN_DAYS)
            if len(series) < MIN_HISTORY_DAYS:
                logger.info("'%s'/%s: not enough history yet (%d points, need %d)",
                            name, source, len(series), MIN_HISTORY_DAYS)
                continue
            per_source_results[source] = score_single_source(series)

        if not per_source_results:
            skipped += 1
            continue

        combined = combine_sources(per_source_results)
        write_score(conn, item_id, run_date, combined)
        scored += 1
        logger.info("'%s': score=%.3f stage=%s", name, combined.breakout_score, combined.stage)

    conn.close()
    logger.info("Scoring run complete: %d scored, %d skipped (insufficient data)", scored, skipped)


if __name__ == "__main__":
    run()
