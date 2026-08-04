"""
Run this ONCE to seed 30 days of synthetic history for the mock source, so you
can test scoring immediately instead of waiting for 21+ real daily runs to
accumulate. Not part of the daily cron — a one-time (or on-demand) utility.

Usage:
    python -m ingestion.backfill_mock
"""
import logging
from datetime import date

from ingestion.config import TRACKED_ITEMS
from ingestion.sources.mock import MockSource
from ingestion.run_ingestion import get_or_create_item_ids, write_snapshots
from db.connection import get_connection

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def run(days: int = 35):
    conn = get_connection()
    item_id_by_name = get_or_create_item_ids(conn, TRACKED_ITEMS)

    source = MockSource()
    snapshots = source.generate_backfill(TRACKED_ITEMS, end_date=date.today(), days=days)

    written, skipped = write_snapshots(conn, snapshots, item_id_by_name)
    logger.info("Backfill complete: %d written, %d skipped (across %d days)", written, skipped, days)
    conn.close()


if __name__ == "__main__":
    run()
