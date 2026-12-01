"""Gap Hunter v2's minute reader (wt.live.scan_s, the v2 section): the snapshot prefilter, the bar facts, relative
volume by time of day on the split basis, and the offering reading. No network: fixtures only."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from wt.live import scan_s as ss

DAY, PREV = dt.date(2024, 3, 1), dt.date(2024, 2, 29)


def ts(d: dt.date, hhmm: str) -> str:
    return pd.Timestamp(f"{d} {hhmm}", tz="America/New_York").tz_convert("UTC").isoformat()


def snap(last=6.5, prev=5.0, traded=DAY, bar_day=PREV, bid=6.49, ask=6.51):
    return {"latestTrade": {"t": ts(traded, "07:30"), "p": last},
            "dailyBar": {"t": ts(bar_day, "00:00"), "c": prev},
            "latestQuote": {"bp": bid, "ap": ask}}


def test_the_prefilter_reads_the_previous_close_from_either_bar():
    assert ss.parse_mom_snapshot(snap(), DAY, PREV) == ss.MomSnap(6.5, 5.0, 6.49, 6.51)
    s = {**snap(bar_day=DAY), "prevDailyBar": {"t": ts(PREV, "00:00"), "c": 4.0}}
    assert ss.parse_mom_snapshot(s, DAY, PREV).prev_close_raw == 4.0


def test_the_prefilter_drops_names_not_traded_today_out_of_band_or_not_up_thirty():
    snaps = {"A": snap(), "B": snap(traded=PREV), "C": snap(last=1.5, prev=1.0), "D": snap(last=6.4),
             "E": snap(last=25.0, prev=10.0), "F": {"latestTrade": "x"}}
    assert sorted(ss.mom_prefilter(snaps, DAY, PREV)) == ["A"]


def mb(d: dt.date, rows: list[tuple[str, float]]) -> pd.DataFrame:
    return pd.DataFrame({"t": [pd.Timestamp(ts(d, h)) for h, _ in rows], "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0,
                         "v": [v for _, v in rows]})


def test_window_volumes_from_four_to_the_minute():
    b = pd.concat([mb(PREV, [("03:59", 9.0), ("04:00", 1.0), ("07:29", 2.0), ("07:30", 4.0)]),
                   mb(dt.date(2024, 2, 28), [("05:00", 3.0)])])
    got = dict(ss.window_volumes(b, [dt.date(2024, 2, 27), dt.date(2024, 2, 28), PREV], 7 * 60 + 30))
    assert got == {dt.date(2024, 2, 27): 0.0, dt.date(2024, 2, 28): 3.0, PREV: 3.0}


def test_bar_facts():
    b = pd.DataFrame({"t": [pd.Timestamp(ts(DAY, h)) for h in ("06:00", "06:01", "07:10")],
                      "o": [5, 6, 6], "h": [6.0, 7.0, 6.5], "l": [5.0, 6.0, 6.0], "c": [6.0, 6.5, 6.2],
                      "v": [100.0, 300.0, 100.0]})
    vol, dvol, vw, hod, hod_min = ss.bar_facts(b)
    assert (vol, hod, hod_min) == (500.0, 7.0, 6 * 60 + 1)
    assert vw == pytest.approx(dvol / vol)


def test_split_factors_from_raw_and_adjusted_daily_bars_put_volume_on_todays_basis():
    from wt.scanner.features import adjust_pm_volume
    days = [dt.date(2024, 2, 27), dt.date(2024, 2, 28), PREV]
    raw = pd.DataFrame({"symbol": "A", "t": [pd.Timestamp(ts(d, "00:00")) for d in days], "c": [0.2, 0.2, 2.0]})
    adj = raw.assign(c=[2.0, 2.0, 2.0])                       # a 1:10 reverse split effective on PREV
    sf = ss.split_table(raw, adj, DAY)
    base = pd.DataFrame({"symbol": "A", "date": days, "pm_volume": [1_000_000.0, 500_000.0, 80_000.0]})
    got = adjust_pm_volume(base, sf, DAY).pm_volume.tolist()
    assert got == pytest.approx([100_000.0, 50_000.0, 80_000.0])


def test_offering_recent():
    since, until = pd.Timestamp(ts(dt.date(2024, 1, 18), "00:00")), pd.Timestamp(ts(DAY, "08:00"))
    sub = {"filings": {"recent": {"form": ["8-K", "424B5", "424B4"],
                                  "acceptanceDateTime": ["2024-02-20T21:00:00.000Z", "2024-02-21T21:00:00.000Z",
                                                         "2023-12-01T21:00:00.000Z"]}}}
    assert ss.offering_recent(sub, since, until) is True
    sub["filings"]["recent"]["form"][1] = "S-1"
    assert ss.offering_recent(sub, since, until) is False
    assert ss.offering_recent({"nope": 1}, since, until) is None
