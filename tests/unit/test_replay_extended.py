"""The replay doubles hold the broker's extended-hours rule and serve pre-market snapshots (wt.live.replay)."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from spec_bars import minute_bars
from wt.core.clock import ET
from wt.core.types import Order
from wt.live.replay import BarFillBroker, ReplayClock, ReplayREST, Tape

DAY, PREV = dt.date(2024, 3, 1), dt.date(2024, 2, 29)
SESS = {PREV: ("09:30", "16:00"), DAY: ("09:30", "16:00")}


def tape() -> Tape:
    pm = minute_bars([(5.0, 5.05, 4.95, 5.0, 10_000)] * 400, start_et="04:00", day=str(DAY))
    prev = minute_bars([(4.0, 4.01, 3.99, 4.0, 1_000)] * 390, day=str(PREV))
    q = pd.DataFrame({"t": pm.t, "bp": 4.99, "ap": 5.01})
    return Tape({"A": pd.concat([prev, pm], ignore_index=True)}, {"A": q},
                news=[{"created_at": "2024-03-01T12:00:00Z", "symbols": ["A"], "headline": "x"}])


def at(h, m):
    return dt.datetime.combine(DAY, dt.time(h, m), tzinfo=ET)


def test_only_an_extended_hours_limit_fills_before_the_open():
    clock = ReplayClock(at(8, 0))
    b = BarFillBroker(clock, tape(), SESS)
    b.place(Order("plain", "A", "buy", 10, "limit", limit_price=5.02))
    b.place(Order("ext", "A", "buy", 10, "limit", limit_price=5.02, extended_hours=True))
    assert b.orders["ext"].filled_qty == 10 and b.orders["plain"].filled_qty == 0
    while clock.now() < at(9, 31):
        clock.sleep(30)
    assert b.orders["plain"].filled_qty == 10                  # it waited for the regular session


def test_a_pre_market_snapshot_and_the_news():
    clock = ReplayClock(at(8, 0))
    rest = ReplayREST(clock, tape(), SESS)
    s = rest.get("https://data.alpaca.markets/v2/stocks/snapshots", {"symbols": "A", "feed": "sip"})["A"]
    assert pd.Timestamp(s["dailyBar"]["t"]).tz_convert(ET).date() == PREV and s["dailyBar"]["c"] == 4.0
    assert s["latestTrade"]["p"] == 5.0 and s["latestQuote"]["ap"] == 5.01
    assert len(rest.news(["A"], "2024-03-01T00:00:00Z", "2024-03-01T23:00:00Z")) == 1
    assert rest.news(["B"], "2024-03-01T00:00:00Z", "2024-03-01T23:00:00Z") == []
