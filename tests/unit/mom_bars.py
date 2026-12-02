"""Synthetic pre-market minute bars for the Gap Hunter v2 tests (DEC-0086): a warm-up climb, then an m1 or an m2.
The day is spec_bars.DAY (2024-03-01, EST). Prices are made up; no symbol or market data is read."""
from __future__ import annotations

from spec_bars import minute_bars


def warm(n: int = 40, px: float = 5.0, step: float = 0.01, v: float = 20_000) -> list[tuple]:
    """A steady climb with wide-ish bars (ATR about 8 cents), MACD over its signal."""
    out = []
    for i in range(n):
        o = px + i * step
        c = o + step
        out.append((round(o, 4), round(c + 0.01, 4), round(o - 0.06, 4), round(c, 4), v))
    return out


def m1_rows() -> list[tuple]:
    """warm-up, a four-bar leg on high volume, then a two-bar pullback on light volume. m1: trigger 5.71, stop 5.62."""
    rows = warm()
    p = rows[-1][3]
    for _ in range(4):
        o, c = p, round(p + 0.08, 4)
        rows.append((o, round(c + 0.01, 4), round(o - 0.01, 4), c, 60_000))
        p = c
    rows += [(p, round(p - 0.005, 4), round(p - 0.08, 4), round(p - 0.06, 4), 15_000),
             (round(p - 0.06, 4), round(p - 0.02, 4), round(p - 0.09, 4), round(p - 0.05, 4), 12_000)]
    return rows


def m2_rows() -> list[tuple]:
    """warm-up to 5.40, two bars to 5.50 that close under it, and a heavy newest bar. m2: trigger 5.51, stop 5.45."""
    return warm() + [(5.40, 5.50, 5.38, 5.46, 30_000), (5.46, 5.50, 5.42, 5.47, 30_000),
                     (5.47, 5.49, 5.44, 5.48, 60_000)]


def bars(rows: list[tuple], start: str = "07:00"):
    return minute_bars(rows, start_et=start)
