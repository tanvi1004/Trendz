"""
Every source (Google Trends, YouTube, marketplace pages, ...) implements this
same interface. run_ingestion.py doesn't need to know anything source-specific —
it just loops over registered sources and calls fetch_snapshots().

This is the seam where a new source gets added later without touching scoring
or the dashboard at all.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass
class Snapshot:
    item_name: str          # matches items.name — resolved to item_id by the caller
    source: str              # 'google_trends' | 'youtube' | 'marketplace_amazon_in'
    snapshot_date: date
    metric_name: str         # 'search_index' | 'view_count_growth' | 'bsr_rank'
    metric_value: float
    raw_payload: Optional[dict] = None


class DataSource(ABC):
    """Subclass this for each new source."""

    name: str  # must match the `source` value used in snapshots table

    @abstractmethod
    def fetch_snapshots(self, item_names: list[str], run_date: date) -> list[Snapshot]:
        """
        Fetch today's metric for each tracked item.

        MUST NOT raise on a per-item failure — catch, log, and skip that item so
        one bad API response doesn't kill the whole ingestion run. Only raise for
        genuinely fatal issues (e.g. auth completely broken for the whole source).
        """
        raise NotImplementedError
