"""
YouTube Data API v3 source — official, free-tier API (10,000 quota units/day
by default, plenty for a once-daily pull across a small tracked-item list).

Metric: 'view_count_growth' — sum of view counts across the top N most recent
videos matching the item name as a search term, compared day-over-day. This is
a proxy for "is content about this thing suddenly getting watched more,"
independent of Google Trends' search-interest signal — which is exactly the
kind of second, independent source the confirmation logic wants.

Requires: YOUTUBE_API_KEY env var (create one free in Google Cloud Console —
enable "YouTube Data API v3", no billing required for this quota tier).
"""
import logging
import os
from datetime import date

from googleapiclient.discovery import build

from .base import DataSource, Snapshot

logger = logging.getLogger(__name__)


class YouTubeSource(DataSource):
    name = "youtube"

    def __init__(self, max_results: int = 10, published_within_days: int = 7):
        api_key = os.environ.get("YOUTUBE_API_KEY")
        if not api_key:
            raise RuntimeError("YOUTUBE_API_KEY is not set — get a free key from Google Cloud Console.")
        self._client = build("youtube", "v3", developerKey=api_key)
        self.max_results = max_results
        self.published_within_days = published_within_days

    def fetch_snapshots(self, item_names: list[str], run_date: date) -> list[Snapshot]:
        snapshots = []
        for item_name in item_names:
            try:
                search_resp = self._client.search().list(
                    q=item_name,
                    part="id",
                    type="video",
                    order="date",
                    maxResults=self.max_results,
                    regionCode="IN",
                ).execute()

                video_ids = [item["id"]["videoId"] for item in search_resp.get("items", [])]
                if not video_ids:
                    logger.warning("No YouTube videos found for '%s' — skipping", item_name)
                    continue

                stats_resp = self._client.videos().list(
                    part="statistics",
                    id=",".join(video_ids),
                ).execute()

                total_views = sum(
                    int(v["statistics"].get("viewCount", 0)) for v in stats_resp.get("items", [])
                )

                snapshots.append(
                    Snapshot(
                        item_name=item_name,
                        source=self.name,
                        snapshot_date=run_date,
                        metric_name="view_count_growth",
                        metric_value=float(total_views),
                        raw_payload={"video_ids": video_ids, "total_views": total_views},
                    )
                )
            except Exception as e:
                logger.warning("YouTube fetch failed for '%s': %s", item_name, e)
        return snapshots
