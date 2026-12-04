"""Tests for ui/charts.py and the genre bars: every chart bar is one shade, crimson."""

from datetime import date
from pathlib import Path

import pandas as pd

from ui.charts import CRIMSON, revenue_trend

STYLES = (Path(__file__).parent.parent / "ui" / "styles.css").read_text(encoding="utf-8")


def weeks(partial_last: bool) -> pd.DataFrame:
    return pd.DataFrame({
        "bucket_start": [date(2026, 11, 2), date(2026, 11, 9), date(2026, 11, 16)],
        "revenue_paise": [1_742_200, 1_300_000, 400_000],
        "copies": [30, 22, 6],
        "transactions": [18, 12, 4],
        "partial": [False, False, partial_last],
    })


def bar_fill(chart) -> dict:
    spec = chart.to_dict()
    bars = next(layer for layer in spec["layer"] if layer["mark"]["type"] == "bar")
    return bars["encoding"]["fill"]["scale"]


def test_every_finished_bar_is_crimson():
    """One shade for every bar (the owner's call): earlier weeks are not a
    lighter red; the latest one is told by its label, not its colour."""
    scale = bar_fill(revenue_trend(weeks(partial_last=True), "week"))
    fills = dict(zip(scale["domain"], scale["range"]))
    assert fills["earlier"] == fills["latest"] == CRIMSON == "#791A24"


def test_the_week_still_running_is_a_crimson_outline():
    chart = revenue_trend(weeks(partial_last=True), "week").to_dict()
    bars = next(layer for layer in chart["layer"] if layer["mark"]["type"] == "bar")
    assert bars["mark"]["stroke"] == CRIMSON
    assert dict(zip(bar_fill(revenue_trend(weeks(True), "week"))["domain"],
                    bar_fill(revenue_trend(weeks(True), "week"))["range"]))["running"] == "transparent"


def test_genre_bars_are_crimson_even_when_quieter():
    """Choosing a genre quietens the others' words, not their bars' colour."""
    assert ".lekha-genre--muted .lekha-genre__bar" not in STYLES
    assert "--lekha-chart-past" not in STYLES
    assert ".lekha-genre__bar {\n  display: block;\n  height: 12px;\n  min-width: 2px;\n  background: var(--lekha-crimson);" in STYLES
