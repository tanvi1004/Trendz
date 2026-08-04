"""
Daily ingestion entrypoint. Run via cron once/day, e.g.:

    0 6 * * * cd /path/to/trend-screener && python -m ingestion.run_ingestion >> logs/ingestion.log 2>&1

Loops over ACTIVE_SOURCES, pulls a snapshot per tracked item from each, and
writes to the `snapshots` table. A failure in one source (or one item within
a source) is logged and skipped — never crashes the whole run, per the brief.
"""
import logging
import sys
from datetime import date

sys.path.insert(0, "..")  # allow running as a script from ingestion/ directly too

from ingestion.config import TRACKED_ITEMS, ACTIVE_SOURCES
from ingestion.sources.mock import MockSource
from db.connection import get_connection

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

SOURCE_REGISTRY = {
    "mock": lambda: MockSource(),
    # Uncomment once API keys are set in .env:
    # "google_trends": lambda: __import__("ingestion.sources.google_trends", fromlist=["GoogleTrendsSource"]).GoogleTrendsSource(),
    # "youtube": lambda: __import__("ingestion.sources.youtube", fromlist=["YouTubeSource"]).YouTubeSource(),
}


def get_or_create_item_ids(conn, item_names: list[str]) -> dict[str, int]:
    """Ensure every tracked item exists in `items`, return name -> item_id map."""
    with conn.cursor() as cur:
        for name in item_names:
            cur.execute(
                """
                INSERT INTO items (name) VALUES (%s)
                ON CONFLICT (name) DO NOTHING
                """,
                (name,),
            )
        conn.commit()

        cur.execute(
            "SELECT item_id, name FROM items WHERE name = ANY(%s)",
            (item_names,),
        )
        return {row["name"]: row["item_id"] for row in cur.fetchall()}


def write_snapshots(conn, snapshots, item_id_by_name: dict[str, int]):
    written, skipped = 0, 0
    with conn.cursor() as cur:
        for snap in snapshots:
            item_id = item_id_by_name.get(snap.item_name)
            if item_id is None:
                logger.warning("No item_id for '%s' — skipping snapshot", snap.item_name)
                skipped += 1
                continue
            try:
                cur.execute(
                    """
                    INSERT INTO snapshots (item_id, source, snapshot_date, metric_name, metric_value, raw_payload)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (item_id, source, snapshot_date, metric_name) DO UPDATE
                        SET metric_value = EXCLUDED.metric_value,
                            raw_payload = EXCLUDED.raw_payload,
                            fetched_at = now()
                    """,
                    (
                        item_id,
                        snap.source,
                        snap.snapshot_date,
                        snap.metric_name,
                        snap.metric_value,
                        __import__("json").dumps(snap.raw_payload) if snap.raw_payload else None,
                    ),
                )
                written += 1
            except Exception as e:
                logger.warning("Failed to write snapshot for '%s'/%s: %s", snap.item_name, snap.source, e)
                skipped += 1
    conn.commit()
    return written, skipped


def run(run_date: date = None):
    run_date = run_date or date.today()
    logger.info("Starting ingestion run for %s", run_date)

    conn = get_connection()
    item_id_by_name = get_or_create_item_ids(conn, TRACKED_ITEMS)

    total_written, total_skipped = 0, 0
    for source_key in ACTIVE_SOURCES:
        factory = SOURCE_REGISTRY.get(source_key)
        if factory is None:
            logger.warning("Unknown source '%s' in ACTIVE_SOURCES — skipping", source_key)
            continue
        try:
            source = factory()
        except Exception as e:
            # e.g. missing API key — log and skip this whole source, don't crash the run
            logger.error("Could not initialize source '%s': %s", source_key, e)
            continue

        logger.info("Fetching from source: %s", source_key)
        try:
            snapshots = source.fetch_snapshots(TRACKED_ITEMS, run_date)
        except Exception as e:
            logger.error("Source '%s' failed entirely: %s", source_key, e)
            continue

        written, skipped = write_snapshots(conn, snapshots, item_id_by_name)
        total_written += written
        total_skipped += skipped
        logger.info("Source '%s': wrote %d snapshots, skipped %d", source_key, written, skipped)

    conn.close()
    logger.info("Ingestion run complete: %d written, %d skipped", total_written, total_skipped)


if __name__ == "__main__":
    run()
