# Early-Trend Product Screener (v1)

Flags novelty/gadget products that are *about to* trend, before they're
saturated — a VCP-style breakout screener applied to attention data instead
of stock price.

## What's actually built vs. left as a next step

**Built and tested:**
- Full schema (`db/schema.sql`)
- Ingestion framework with a clean per-source interface (`ingestion/sources/base.py`)
- A `MockSource` that generates synthetic contraction→breakout series, so you
  can exercise the whole pipeline with zero API keys
- Breakout scoring module, unit-tested against hand-crafted series (see "Scoring
  design notes" below — this went through two real bug fixes during testing)
- Dashboard (FastAPI + server-rendered HTML, no JS framework needed)

**Stubbed, needs your API keys to go live:**
- `ingestion/sources/google_trends.py` — implemented against pytrends, untested
  against the real API (pytrends is somewhat fragile to Google-side changes,
  so expect to debug a little on first real run)
- `ingestion/sources/youtube.py` — implemented against the real YouTube Data
  API v3, untested against a real key (I didn't have one to test with)

## Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# fill in DATABASE_URL at minimum (free Neon or Supabase Postgres)

python -m db.connection          # applies schema.sql
```

### Try it with mock data first (no API keys needed)

```bash
python -m ingestion.backfill_mock   # seeds 35 days of synthetic history
python -m scoring.run_scoring       # computes scores
uvicorn dashboard.app:app --reload --port 8000
# open http://localhost:8000
```

You should see a handful of items in `early_breakout` (amber), the rest in
`contraction` (blue) — the mock source deterministically scripts breakouts
into about half the tracked items so there's something to look at.

### Going live with real sources

1. Get a free YouTube Data API key (Google Cloud Console → enable "YouTube
   Data API v3" → Credentials → API key) and put it in `.env`.
2. In `ingestion/config.py`, uncomment `"google_trends"` and `"youtube"` in
   `ACTIVE_SOURCES`.
3. In `ingestion/run_ingestion.py`, uncomment the corresponding lines in
   `SOURCE_REGISTRY`.
4. You'll need ~27 days of real daily history before scoring produces
   anything (see below) — either wait it out via cron, or keep leaning on the
   mock source for the tracked items you care about most while real data
   accumulates for the rest.

### Running daily (cron)

```cron
0 6  * * * cd /path/to/trend-screener && python -m ingestion.run_ingestion >> logs/ingestion.log 2>&1
30 6 * * * cd /path/to/trend-screener && python -m scoring.run_scoring >> logs/scoring.log 2>&1
```

## Scoring design notes (read this before tuning thresholds)

`scoring/breakout_score.py` uses **two structurally separate windows**, not
one rolling window:

- **Baseline window** (`WINDOW_DAYS` = 21): the period used to establish
  "what does normal, contracted volatility look like for this item." Uses
  median/MAD instead of mean/stddev, since a single day's outlier barely
  moves a median but can massively distort a mean.
- **Recent-scan window** (`RECENT_SCAN_DAYS` = 5): the most recent days,
  scanned for the single highest-z day, whatever its age within that window.

Why two windows, not one rolling window checking only "today": an early
version of this only checked whether *today* specifically exceeded the
z-score threshold. That silently missed breakouts that spiked a few days ago
and have since flattened — today's day-over-day change looks calm again even
though the metric jumped to a new level days earlier. That's arguably the
*most* important case for a "catch it early" screener, since by the time
you're looking, a real breakout is almost always at least a day or two old.
Scanning a small recent window and keeping it fully separate from the
baseline window (rather than one window covering both jobs) fixes this and
also makes the baseline immune to contamination from the very event it's
trying to detect.

**To tune:** everything you'd want to touch lives as a named constant at the
top of `breakout_score.py` — `Z_SCORE_THRESHOLD`, `LOW_VOLATILITY_STDDEV_CUTOFF`,
`RECENT_SCAN_DAYS`, `CONFIRMATION_MULTIPLIER`, etc. Run
`ingestion/backfill_mock.py` then hand-test `score_single_source()` directly
in a REPL against real snapshot arrays pulled from your DB before changing
defaults — that's the fastest feedback loop, faster than round-tripping
through cron + dashboard.

## Known limitations to keep in mind

- `pytrends` is an unofficial wrapper around Google's own web endpoints. It
  has no SLA and can break when Google changes something server-side. Treat
  failures as expected occasionally, not a bug in this code — that's why
  ingestion catches and skips per-item/per-source rather than crashing.
- Amazon/Flipkart bestseller-page reads are NOT official APIs (there isn't
  one) — they're public pages, kept to 1-2 reads/day per your own scope
  constraint. Not implemented yet since you didn't have a specific page
  structure to build against; happy to add if you want a third source.
- Score comparisons only make sense *within* a metric/source, not across
  sources with wildly different scales — the z-score naturally normalizes
  for this, but sanity-check any cross-source comparisons against the raw
  numbers in `details` before trusting them blindly early on.
# Trendz
