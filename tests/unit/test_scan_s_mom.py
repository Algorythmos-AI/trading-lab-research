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
    assert ss.parse_mom_snapshot(snap(), DAY, PREV) == ss.MomSnap(6.5, 5.0, 6.49, 6.51, pd.Timestamp(ts(DAY, "07:30")))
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


class FakeRest:
    """Records every bars request; serves one prior session's bars from 04:00 to 10:00 and flat daily bars."""
    def __init__(self, sessions):
        self.sessions, self.calls = sessions, []

    def bars(self, symbols, tf, start, end, feed=None, adjustment="raw"):
        self.calls.append((tf, start, end))
        if tf == "1Day":
            return pd.DataFrame({"symbol": "A", "t": [pd.Timestamp(ts(d, "00:00")) for d in self.sessions], "c": 4.0})
        d = pd.Timestamp(start).tz_convert("America/New_York").date()
        t = pd.date_range(pd.Timestamp(ts(d, "04:00")), pd.Timestamp(ts(d, "09:59")), freq="1min")
        t = t[(t >= pd.Timestamp(start)) & (t < pd.Timestamp(end))]
        return pd.DataFrame({"symbol": "A", "t": t, "v": 100.0})


def test_the_baseline_reaches_ten_and_the_offering_window_is_thirty_sessions_with_today():
    sessions = list(pd.bdate_range("2024-01-15", periods=35).date)
    day = sessions.pop()
    rest = FakeRest(sessions)
    seen = {}

    def sec(cik):
        return {"filings": {"recent": {"form": ["424B5"], "acceptanceDateTime": [seen["at"]]}}}
    sc = ss.MomScanner(rest, day, sessions, ["A"], lambda: pd.Timestamp(ts(day, "08:00")).to_pydatetime(),
                       cik_of=lambda s: 1, sec=sec)
    seen["at"] = ts(sessions[-30], "12:00")                                  # the 31st session counting today
    sc._context(["A"])
    assert sc.names["A"].offering is False
    assert all(pd.Timestamp(e).tz_convert("America/New_York").strftime("%H:%M") == "10:00"
               for tf, _, e in rest.calls if tf == "1Min")
    win = dict(ss.window_volumes(sc.names["A"].base, sessions[-20:], 9 * 60 + 45))
    assert win[sessions[-1]] == 100.0 * (5 * 60 + 45)                        # 04:00 to 09:45, past the open
    sc.names.clear()
    sc.sec_cache.clear()                                                     # a new session's read
    seen["at"] = ts(sessions[-29], "12:00")                                  # the 30th
    sc._context(["A"])
    assert sc.names["A"].offering is True


def test_fix7_a_scan_past_its_deadline_drops_the_names_left_and_stores_nothing_half_read():
    import time
    sessions = list(pd.bdate_range("2024-01-15", periods=35).date)
    day = sessions.pop()
    calls = []

    def sec(cik):
        calls.append(cik)
        return {"filings": {"recent": {"form": [], "acceptanceDateTime": []}}}
    sc = ss.MomScanner(FakeRest(sessions), day, sessions, ["A"], lambda: pd.Timestamp(ts(day, "08:00")).to_pydatetime(),
                       cik_of=lambda s: 1, sec=sec)
    sc.end = time.monotonic() - 1.0
    sc._context(["A"])
    assert sc.dropped == ["A"] and "A" not in sc.names and calls == []
    sc.end, sc.dropped = None, []
    sc._context(["A"])
    assert sc.names["A"].offering is False and calls == [1]
    sc.names.clear()
    sc._context(["A"])                                       # the same CIK again: read once a session
    assert calls == [1]


def test_fix7_the_sec_read_sits_inside_the_callers_deadline(monkeypatch):
    import time

    import requests

    from wt.data.alpaca import call_deadline
    seen = []

    class R:
        status_code = 200

        def json(self):
            return {}

    def get(url, headers=None, timeout=None):
        seen.append(timeout)
        return R()
    monkeypatch.setattr(requests, "get", get)
    with call_deadline(time.monotonic() + 2.0):
        ss.sec_get(1)
    with call_deadline(time.monotonic() + 0.9):
        assert ss.sec_get(1) is None                         # under a second left: not even tried
    assert len(seen) == 1 and sum(seen[0]) <= 2.0            # connect and read together fit the time left


def test_a_bar_read_that_answers_late_never_drops_a_newer_closed_bar():
    """Review: the scan's thread and the held name's poll both refresh the bar cache. A read made for an earlier
    `now` that lands after a later one must not cut the later one's closed bars, and the merge is serialised."""
    day = DAY
    t = [pd.Timestamp(ts(day, h)) for h in ("07:00", "07:01", "07:02")]

    class Rest:
        def bars(self, symbols, tf, start, end, feed=None, adjustment="raw"):
            e = pd.Timestamp(end)
            keep = [x for x in t if x + pd.Timedelta(minutes=1) <= e]
            return pd.DataFrame({"symbol": "A", "t": keep, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0})
    sc = ss.MomScanner(Rest(), day, [PREV], ["A"], lambda: None)
    sc.refresh_bars(["A"], pd.Timestamp(ts(day, "07:03:10")).to_pydatetime())       # the poll: three closed bars
    sc.bars["A"] = sc.bars["A"].iloc[:1]                                               # the scan read began earlier ...
    sc.refresh_bars(["A"], pd.Timestamp(ts(day, "07:03:10")).to_pydatetime())
    sc.refresh_bars(["A"], pd.Timestamp(ts(day, "07:02:10")).to_pydatetime())       # ... and answers last
    assert list(sc.bars["A"].t) == t and hasattr(sc, "bars_lock")
