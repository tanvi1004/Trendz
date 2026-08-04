"""
Minimal dashboard. One route, one template. No auth, no JS framework —
server-rendered sparklines as inline SVG so the page works even with JS
disabled, per the "simple dashboard is enough" scope.

Run with:
    uvicorn dashboard.app:app --reload --port 8000
"""
from datetime import date, timedelta

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from db.connection import get_connection

app = FastAPI(title="Early-Trend Product Screener")
templates = Jinja2Templates(directory="dashboard/templates")

STAGE_ORDER = {"early_breakout": 0, "confirmed_breakout": 1, "contraction": 2, "late": 3, "no_signal": 4}


def make_sparkline_path(values: list[float], width: int = 110, height: int = 32, pad: int = 3) -> str:
    """Returns an SVG <polyline points="..."> string normalized to the given box."""
    if not values or len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    n = len(values)
    step = (width - 2 * pad) / (n - 1)

    points = []
    for i, v in enumerate(values):
        x = pad + i * step
        y = pad + (height - 2 * pad) * (1 - (v - lo) / span)
        points.append(f"{x:.1f},{y:.1f}")
    return " ".join(points)


def get_latest_score_date(conn) -> date | None:
    with conn.cursor() as cur:
        cur.execute("SELECT MAX(score_date) AS d FROM scores")
        row = cur.fetchone()
        return row["d"] if row else None


def get_ranked_items(conn, score_date: date):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.item_id, i.name, s.breakout_score, s.stage, s.sources_confirming,
                   s.details, s.computed_at
            FROM scores s
            JOIN items i ON i.item_id = s.item_id
            WHERE s.score_date = %s
            ORDER BY s.breakout_score DESC
            """,
            (score_date,),
        )
        return cur.fetchall()


def get_sparkline_values(conn, item_id: int, days: int = 21) -> list[float]:
    """Pull the most recent `days` values from whichever source has the most data for this item."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT source, COUNT(*) as n
            FROM snapshots
            WHERE item_id = %s
            GROUP BY source
            ORDER BY n DESC
            LIMIT 1
            """,
            (item_id,),
        )
        row = cur.fetchone()
        if not row:
            return []
        top_source = row["source"]

        cur.execute(
            """
            SELECT metric_value FROM snapshots
            WHERE item_id = %s AND source = %s
            ORDER BY snapshot_date ASC
            """,
            (item_id, top_source),
        )
        values = [float(r["metric_value"]) for r in cur.fetchall()]
        return values[-days:]


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    conn = get_connection()
    latest_date = get_latest_score_date(conn)

    rows = []
    if latest_date:
        items = get_ranked_items(conn, latest_date)
        for item in items:
            spark_values = get_sparkline_values(conn, item["item_id"])
            rows.append({
                "name": item["name"],
                "score": float(item["breakout_score"]),
                "stage": item["stage"],
                "sources_confirming": item["sources_confirming"],
                "sparkline_points": make_sparkline_path(spark_values),
                "computed_at": item["computed_at"],
            })
        rows.sort(key=lambda r: (STAGE_ORDER.get(r["stage"], 9), -r["score"]))

    conn.close()

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "rows": rows,
            "latest_date": latest_date,
            "is_stale": latest_date is not None and (date.today() - latest_date) > timedelta(days=2),
        },
    )
