"""
Google Trends source, via pytrends (unofficial but widely-used wrapper around
the public Trends web UI's own endpoints — read-only, no login, no scraping of
rendered HTML). We pull once/day per item, well within reasonable-use territory.

Metric: 'search_index' — Google's own 0-100 relative interest score for the
trailing period. This is already a normalized rate-of-interest number, which is
convenient: the scoring module cares about *changes* in this value, not its
absolute level.

NOTE: pytrends can be flaky/rate-limited by Google with no formal SLA. That's
expected and fine for v1 — we catch and skip per item rather than retry-storm it.
"""
import logging
import time
from datetime import date

from pytrends.request import TrendReq

from .base import DataSource, Snapshot

logger = logging.getLogger(__name__)


class GoogleTrendsSource(DataSource):
    name = "google_trends"

    def __init__(self, request_delay_seconds: float = 2.0):
        # small delay between items to be a polite, low-frequency caller
        self.request_delay_seconds = request_delay_seconds
        self._pytrends = TrendReq(hl="en-IN", tz=330)  # IST offset

    def fetch_snapshots(self, item_names: list[str], run_date: date) -> list[Snapshot]:
        snapshots = []
        for item_name in item_names:
            try:
                self._pytrends.build_payload([item_name], timeframe="now 7-d", geo="IN")
                df = self._pytrends.interest_over_time()
                if df.empty:
                    logger.warning("No Google Trends data for '%s' — skipping", item_name)
                    continue

                latest_value = float(df[item_name].iloc[-1])
                snapshots.append(
                    Snapshot(
                        item_name=item_name,
                        source=self.name,
                        snapshot_date=run_date,
                        metric_name="search_index",
                        metric_value=latest_value,
                        raw_payload={"last_7d": df[item_name].to_dict()},
                    )
                )
            except Exception as e:
                # Per-item failure: log and move on. A single item tripping a
                # rate limit shouldn't take down the rest of the run.
                logger.warning("Google Trends fetch failed for '%s': %s", item_name, e)
            time.sleep(self.request_delay_seconds)
        return snapshots
