"""
Mock source — generates a synthetic time series with a deliberate contraction
period followed by a breakout for some items, and flat noise for others. This
lets you exercise ingestion -> scoring -> dashboard end-to-end with zero API
keys, and sanity-check the scoring math against series where you *know* what
the "right" answer should look like.

Not used in production — swap real sources in once keys are set up. Kept
around after that point too, since it's genuinely useful for testing scoring
threshold changes without burning real API quota.
"""
import random
from datetime import date, timedelta

from .base import DataSource, Snapshot


class MockSource(DataSource):
    name = "mock"

    def __init__(self, metric_name: str = "mock_metric", seed: int = 42):
        self.metric_name = metric_name
        self._rng = random.Random(seed)

    def _generate_series(self, item_name: str, run_date: date, days: int = 30) -> list[float]:
        """
        Deterministic per-item series (seeded by item name) so repeated runs
        are stable for testing. About half the items get a scripted breakout
        near the end; the rest stay flat/noisy the whole time.
        """
        item_rng = random.Random(f"{item_name}-{self._rng.random()}")
        has_breakout = item_rng.random() > 0.5
        values = []
        level = item_rng.uniform(20, 40)

        for day_idx in range(days):
            days_from_end = days - day_idx
            if has_breakout and days_from_end <= 3:
                # sharp jump in the last few days
                level *= item_rng.uniform(1.4, 1.9)
            else:
                # low-variance drift during "contraction"
                level *= item_rng.uniform(0.97, 1.03)
            values.append(round(level, 2))
        return values

    def fetch_snapshots(self, item_names: list[str], run_date: date) -> list[Snapshot]:
        snapshots = []
        for item_name in item_names:
            series = self._generate_series(item_name, run_date)
            # only emit today's point — run_ingestion.py is called once/day,
            # but for backfilling test data see generate_backfill() below
            snapshots.append(
                Snapshot(
                    item_name=item_name,
                    source=self.name,
                    snapshot_date=run_date,
                    metric_name=self.metric_name,
                    metric_value=series[-1],
                    raw_payload={"note": "synthetic mock data for testing"},
                )
            )
        return snapshots

    def generate_backfill(self, item_names: list[str], end_date: date, days: int = 30) -> list[Snapshot]:
        """
        Use this once to seed 30 days of history so the scoring module (which
        needs a rolling window) has something to compute against immediately,
        instead of waiting 21+ real days for enough real snapshots to build up.
        """
        snapshots = []
        for item_name in item_names:
            series = self._generate_series(item_name, end_date, days=days)
            for offset, value in enumerate(series):
                snap_date = end_date - timedelta(days=(days - 1 - offset))
                snapshots.append(
                    Snapshot(
                        item_name=item_name,
                        source=self.name,
                        snapshot_date=snap_date,
                        metric_name=self.metric_name,
                        metric_value=value,
                        raw_payload={"note": "synthetic backfill"},
                    )
                )
        return snapshots
