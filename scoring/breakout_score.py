"""
Breakout scoring — the VCP-for-attention-data logic. This is deliberately kept
as pure functions with no DB or API code in this file, so you can:
  - unit test it against hand-crafted series
  - tune the constants below and re-run against history without touching ingestion
  - reason about it independently, the way you'd reason about a screener formula
    in a spreadsheet before wiring it into a trading system

------------------------------------------------------------------------------
TUNABLE CONSTANTS — change these, not the logic below, when iterating.
------------------------------------------------------------------------------
"""
from dataclasses import dataclass
from statistics import median

# Consistency constant to make MAD comparable to stddev under a normal
# distribution (standard scaling factor, ~1/Phi^-1(0.75)).
MAD_SCALE = 1.4826

# Rolling window length (days) used for both the contraction check and the
# breakout baseline. Your brief's suggested default.
WINDOW_DAYS = 21

# How many stddevs above the rolling mean daily % change counts as a breakout.
# Higher = fewer, higher-confidence signals. Lower = more signals, more noise.
Z_SCORE_THRESHOLD = 2.5

# A series only qualifies as "was in contraction" if its pre-breakout daily %
# change stddev was below this. Without this check, an already-choppy series
# can trip the z-score threshold on pure noise and get flagged as a fake
# breakout — this is the volatility-contraction *precondition*, not just the
# breakout trigger itself.
LOW_VOLATILITY_STDDEV_CUTOFF = 3.0  # in percentage points of daily change

# How many of the most recent days count as "still worth surfacing." We scan
# this window for the single highest z-score day and treat THAT as the
# breakout event, whatever its age within the window — see score_single_source
# for why this must be a separate window from the baseline, not just "today."
RECENT_SCAN_DAYS = 5

# "How early" scoring: breakout score decays with age so a breakout that
# started yesterday ranks above one that started 5 days ago, even at a similar
# z-score. This is the day count in the denominator below.
MAX_AGE_FOR_FULL_SCORE_DAYS = 1  # score isn't discounted at all until this age

# Multiplier applied when a second, independent source also broke out within
# this many days of the first source's breakout day.
CONFIRMATION_WINDOW_DAYS = 2
CONFIRMATION_MULTIPLIER = 1.5


@dataclass
class ScoreResult:
    breakout_score: float
    stage: str  # 'no_signal' | 'contraction' | 'early_breakout' | 'confirmed_breakout' | 'late'
    z_score: float
    days_since_breakout: int | None
    pre_breakout_stddev: float
    details: dict


def _pct_changes(values: list[float]) -> list[float]:
    """Day-over-day % change series. First value has no prior day, so it's dropped."""
    changes = []
    for i in range(1, len(values)):
        prev, curr = values[i - 1], values[i]
        if prev == 0:
            changes.append(0.0)
        else:
            changes.append(((curr - prev) / prev) * 100)
    return changes


def _robust_baseline_stats(changes: list[float]) -> tuple[float, float]:
    """
    Median + MAD (median absolute deviation) instead of mean + stddev.

    Why: if a breakout happened a few days ago, that day's huge % change is
    STILL sitting inside the rolling baseline window used to judge more recent
    days (window_days=21 easily spans it). A mean/stddev baseline gets dragged
    around by that one outlier day, which can mask a real, still-recent
    breakout as "baseline was already noisy, so today doesn't qualify."
    Median/MAD barely move when one or two days in the window are extreme,
    which is exactly the robustness property we want here — the same reason
    it's a standard choice for outlier detection in noisy series generally.
    """
    if len(changes) < 2:
        return 0.0, 0.0
    center = median(changes)
    abs_deviations = [abs(c - center) for c in changes]
    mad = median(abs_deviations)
    robust_stddev = mad * MAD_SCALE
    return center, robust_stddev


def score_single_source(
    values: list[float],
    window_days: int = WINDOW_DAYS,
    recent_scan_days: int = RECENT_SCAN_DAYS,
) -> ScoreResult:
    """
    values: chronologically ordered metric values, oldest first, most recent last.
    Needs at least window_days + recent_scan_days + 1 points.

    This mirrors a stock VCP check: is there a preceding tight, low-volatility
    base, and did some recent day move up sharply relative to *that* base's
    own noise level (not some fixed universal threshold)?

    Two windows, kept structurally separate:
      - baseline window: the window_days immediately BEFORE the recent-scan
        window. This can never contain the breakout day itself, so it can't
        be contaminated by the very thing we're trying to detect — no need
        to rely on median/MAD robustness to paper over that (we still use
        median/MAD anyway, as a second layer of protection against ordinary
        noise, but contamination from the breakout itself is now structurally
        impossible rather than just dampened).
      - recent-scan window: the most recent `recent_scan_days` days. We scan
        ALL of them for the single highest z-score day, not just check
        whether *today* individually qualifies. This is what correctly
        catches a breakout that spiked 3 days ago and has since flattened —
        checking only today would miss it entirely, since today's day-over-day
        change looks calm again even though the metric jumped to a new level
        3 days ago.
    """
    pct_changes = _pct_changes(values)
    min_needed = window_days + recent_scan_days + 1
    if len(pct_changes) < min_needed:
        return ScoreResult(0.0, "no_signal", 0.0, None, 0.0, {"reason": "insufficient_history"})

    baseline_changes = pct_changes[-(window_days + recent_scan_days): -recent_scan_days]
    recent_changes = pct_changes[-recent_scan_days:]  # oldest-to-newest within this slice

    baseline_center, baseline_stddev = _robust_baseline_stats(baseline_changes)
    was_in_contraction = baseline_stddev < LOW_VOLATILITY_STDDEV_CUTOFF

    def z_of(change: float) -> float:
        return (change - baseline_center) / baseline_stddev if baseline_stddev else 0.0

    today_z = z_of(recent_changes[-1])

    # Scan the recent window for the best breakout candidate: highest z-score
    # day that clears the threshold. Ties go to the more recent day (the loop
    # order + strict ">" comparison naturally prefers whichever is found
    # first when scanning oldest-to-newest and only replacing on strictly
    # higher z, so the most recent of equal peaks wins).
    best_age = None
    best_z = 0.0
    for offset, change in enumerate(recent_changes):
        age = len(recent_changes) - 1 - offset  # 0 = today, increases going backward
        z = z_of(change)
        if z > Z_SCORE_THRESHOLD and z >= best_z:
            best_z = z
            best_age = age

    if best_age is not None and was_in_contraction:
        magnitude = max(best_z, 0.1)
        age_penalty = 1 + max(best_age - MAX_AGE_FOR_FULL_SCORE_DAYS, 0)
        raw_score = magnitude / age_penalty

        if best_age <= MAX_AGE_FOR_FULL_SCORE_DAYS:
            stage = "early_breakout"
        elif best_age <= recent_scan_days // 2:
            stage = "confirmed_breakout"
        else:
            stage = "late"

        return ScoreResult(
            breakout_score=round(raw_score, 3),
            stage=stage,
            z_score=round(best_z, 3),
            days_since_breakout=best_age,
            pre_breakout_stddev=round(baseline_stddev, 3),
            details={
                "today_pct_change": round(recent_changes[-1], 3),
                "baseline_center_pct_change": round(baseline_center, 3),
                "was_in_contraction": was_in_contraction,
            },
        )

    stage = "contraction" if was_in_contraction else "no_signal"
    return ScoreResult(
        breakout_score=0.0,
        stage=stage,
        z_score=round(today_z, 3),
        days_since_breakout=None,
        pre_breakout_stddev=round(baseline_stddev, 3),
        details={"today_pct_change": round(recent_changes[-1], 3), "was_in_contraction": was_in_contraction},
    )


def combine_sources(single_source_results: dict[str, ScoreResult]) -> ScoreResult:
    """
    Combine per-source ScoreResults for one item into a single item-level score.
    Confirmation logic: if 2+ sources show a breakout within CONFIRMATION_WINDOW_DAYS
    of each other, apply the confirmation multiplier. A single-source breakout
    isn't discarded — it's just ranked lower, per the brief (an early single-source
    signal shouldn't vanish while waiting for a second source to catch up).
    """
    breakout_sources = {
        src: res for src, res in single_source_results.items()
        if res.days_since_breakout is not None
    }

    if not breakout_sources:
        # No breakout anywhere — report the best "contraction" signal if any,
        # so contraction-stage items still surface as "worth watching."
        best = max(single_source_results.values(), key=lambda r: r.breakout_score, default=None)
        if best is None:
            return ScoreResult(0.0, "no_signal", 0.0, None, 0.0, {"sources": {}})
        return ScoreResult(
            best.breakout_score, best.stage, best.z_score, best.days_since_breakout,
            best.pre_breakout_stddev, {"sources": {k: vars(v) for k, v in single_source_results.items()}}
        )

    top_source, top_result = max(breakout_sources.items(), key=lambda kv: kv[1].breakout_score)

    confirming = [
        src for src, res in breakout_sources.items()
        if src != top_source and abs(res.days_since_breakout - top_result.days_since_breakout) <= CONFIRMATION_WINDOW_DAYS
    ]

    multiplier = CONFIRMATION_MULTIPLIER if confirming else 1.0
    final_score = round(top_result.breakout_score * multiplier, 3)

    return ScoreResult(
        breakout_score=final_score,
        stage=top_result.stage,
        z_score=top_result.z_score,
        days_since_breakout=top_result.days_since_breakout,
        pre_breakout_stddev=top_result.pre_breakout_stddev,
        details={
            "primary_source": top_source,
            "confirming_sources": confirming,
            "sources_confirming_count": len(confirming) + 1,
            "confirmation_multiplier_applied": multiplier,
            "sources": {k: vars(v) for k, v in single_source_results.items()},
        },
    )
