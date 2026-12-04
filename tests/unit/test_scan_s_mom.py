"""Gap Hunter v2's minute reader (wt.live.scan_s, the v2 section): the snapshot prefilter, the bar facts, relative
volume by time of day on the split basis, and the offering reading. No network: fixtures only."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from wt.live import scan_s as ss
from wt.live.setups_live import DailyRoom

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
        self.adj = getattr(self, "adj", []) + [adjustment]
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
               for (tf, _, e), adj in zip(rest.calls, rest.adj, strict=True) if tf == "1Min" and adj == "raw")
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
# ---- DEC-0088: news, the leader, foreign listings, the MACD seed and the forming minute ---------------------------------
def test_the_forming_minute_volume():
    now = pd.Timestamp(ts(DAY, "08:00")) + pd.Timedelta(seconds=20)
    closed = mb(DAY, [("07:58", 1_000.0), ("07:59", 2_000.0)])
    sn = ss.MomSnap(6.5, 5.0, 6.49, 6.51, minute_bar=(pd.Timestamp(ts(DAY, "08:00")), 700.0), day_volume=4_000.0)
    assert ss.forming_volume(sn, closed, now) == 700.0                   # the snapshot's bar is this minute's
    sn = ss.MomSnap(6.5, 5.0, 6.49, 6.51, minute_bar=(pd.Timestamp(ts(DAY, "07:59")), 2_000.0), day_volume=4_000.0)
    assert ss.forming_volume(sn, closed, now) == 1_000.0                 # the day's volume less the closed bars
    assert ss.forming_volume(ss.MomSnap(6.5, 5.0, 6.49, 6.51), closed, now) is None


def test_the_snapshot_carries_todays_volume_and_the_minute_bar():
    s = {**snap(bar_day=DAY), "prevDailyBar": {"t": ts(PREV, "00:00"), "c": 4.0},
         "minuteBar": {"t": ts(DAY, "07:29"), "v": 500}}
    s["dailyBar"]["v"] = 9_000
    got = ss.parse_mom_snapshot(s, DAY, PREV)
    assert got.day_volume == 9_000.0 and got.minute_bar == (pd.Timestamp(ts(DAY, "07:29")), 500.0)
    assert ss.parse_mom_snapshot(snap(), DAY, PREV).day_volume is None   # yesterday's daily bar: not today's volume


class NewsRest:
    def __init__(self, items=None, fail=False):
        self.items, self.fail, self.asked = items or [], fail, []

    def news(self, symbols, start, end):
        self.asked.append((start, end))
        if self.fail:
            raise ConnectionError("down")
        return self.items


def scanner(rest, **kw):
    return ss.MomScanner(rest, DAY, [PREV], ["A", "B"], lambda: pd.Timestamp(ts(DAY, "08:00")), **kw)


def test_fresh_news_is_an_item_in_the_day_before_the_minute():
    now = pd.Timestamp(ts(DAY, "08:00")).to_pydatetime()
    items = [{"symbols": ["A"], "headline": "x", "created_at": ts(PREV, "08:30")},   # 23.5 hours before
             {"symbols": ["B"], "headline": "y", "created_at": ts(PREV, "07:30")}]   # 24.5 hours before
    rest = NewsRest(items)
    buy, fresh = scanner(rest)._news(["A", "B"], now)
    assert fresh == {"A": True, "B": False} and buy == {"A": False, "B": False}
    assert pd.Timestamp(rest.asked[0][0]) == pd.Timestamp(ts(PREV, "08:00"))       # 24 h back, before 16:00


def test_unread_news_is_unknown():
    buy, fresh = scanner(NewsRest(fail=True))._news(["A"], pd.Timestamp(ts(DAY, "08:00")).to_pydatetime())
    assert buy == {"A": None} and fresh == {"A": None}


def test_the_macd_seed_is_the_previous_session_split_adjusted():
    class SeedRest(FakeRest):
        def bars(self, symbols, tf, start, end, feed=None, adjustment="raw"):
            if tf == "1Min" and adjustment == "split":
                t = pd.date_range(pd.Timestamp(ts(PREV, "15:00")), periods=3, freq="1min")
                return pd.DataFrame({"symbol": "A", "t": t, "c": [1.0, 2.0, 3.0], "v": 1.0})
            return super().bars(symbols, tf, start, end, feed, adjustment)
    sessions = list(pd.bdate_range("2024-01-15", periods=35).date)
    day = sessions.pop()
    sc = ss.MomScanner(SeedRest(sessions), day, sessions, ["A"], lambda: pd.Timestamp(ts(day, "08:00")))
    sc._context(["A"])
    assert sc.names["A"].seed.tolist() == [1.0, 2.0, 3.0]
    assert sc.live_inputs("A", None, pd.Timestamp(ts(day, "08:00")))["seed"].tolist() == [1.0, 2.0, 3.0]


def test_a_failed_seed_read_leaves_no_seed():
    class NoSeed(FakeRest):
        def bars(self, symbols, tf, start, end, feed=None, adjustment="raw"):
            if adjustment == "split" and tf == "1Min":
                raise ConnectionError("down")
            return super().bars(symbols, tf, start, end, feed, adjustment)
    sessions = list(pd.bdate_range("2024-01-15", periods=35).date)
    day = sessions.pop()
    sc = ss.MomScanner(NoSeed(sessions), day, sessions, ["A"], lambda: pd.Timestamp(ts(day, "08:00")))
    sc._context(["A"])
    assert len(sc.names["A"].seed) == 0


def test_foreign_listings_from_the_asset_names():
    from wt.data.universe import foreign_listing, foreign_symbols
    assert foreign_listing("Acme Holdings Ltd Class A Ordinary Shares")
    assert foreign_listing("Foo Corp American Depositary Shares")
    assert foreign_listing("Bar Inc ADR") and foreign_listing("Baz plc Sponsored ADS")
    assert not foreign_listing("Acme Inc Common Stock") and not foreign_listing("Maple Corp Common Shares")
    assert not foreign_listing(None)
    assets = pd.DataFrame({"symbol": ["A", "B"], "name": ["A Ltd Ordinary Shares", "B Inc Common Stock"]})
    assert foreign_symbols(assets) == frozenset({"A"}) and foreign_symbols(assets[["symbol"]]) == frozenset()


SKY = DailyRoom(1.0, ())


class StubScanner(ss.MomScanner):
    """The minute scan with its reads stubbed: today's bars, the day context and the news are given."""
    def __init__(self, snaps, ctx, vol=None, **kw):
        super().__init__(None, DAY, [PREV], sorted(snaps), lambda: pd.Timestamp(ts(DAY, "08:00")), **kw)
        self.snaps_, self.ctx_, self.vol, self.read = snaps, ctx, vol or {}, []
        self.daily_: dict = {}

    def snapshots(self):
        return self.snaps_

    def refresh_bars(self, syms, now):
        for s in syms:                                  # 2M shares (or `vol`) at the last price, from 07:00
            p = self.snaps_[s].last
            self.bars[s] = pd.DataFrame({"t": [pd.Timestamp(ts(DAY, "07:00"))], "o": p, "h": p, "l": p, "c": p,
                                         "v": [self.vol.get(s, 2_000_000.0)]})

    def _context(self, syms):
        for s in syms:
            if s not in self.names:
                self.read.append(s)
                base = pd.DataFrame({"t": [pd.Timestamp(ts(PREV, "07:00"))], "v": [10_000.0]})
                self.names[s] = ss.MomName(self.ctx_[s], base, ss.split_table(pd.DataFrame(), pd.DataFrame(), DAY),
                                           4_000_000.0, False, daily=self.daily_.get(s, SKY))

    def _news(self, syms, now):
        return {s: False for s in syms}, {s: True for s in syms}


def test_the_leader_is_ranked_on_the_split_basis_and_foreign_names_are_marked():
    snaps = {"K": ss.MomSnap(6.5, 5.0, 6.49, 6.51), "L": ss.MomSnap(9.0, 3.0, 8.99, 9.01)}
    # L: +200% on its raw close, +12.5% on the split basis, and too thin for today's-bars rules (no context read)
    sc = StubScanner(snaps, {"K": 5.0, "L": 8.0}, vol={"L": 500_000.0}, foreign=frozenset({"K"}))
    res, _ = sc.minute(pd.Timestamp(ts(DAY, "08:00")).to_pydatetime())
    assert [(c.symbol, c.foreign) for c in res.candidates] == [("K", True)]
    assert "leader_failed" not in res.notes and sc.read == ["K", "L"]          # L's context read for the leader
    sc = StubScanner(snaps, {"K": 5.0, "L": 3.0}, vol={"L": 500_000.0})          # a real +200%: it leads, and fails
    res, _ = sc.minute(pd.Timestamp(ts(DAY, "08:00")).to_pydatetime())
    assert res.candidates == () and res.notes.get("leader_volume") == 1


def test_a_leader_failing_a_rule_sits_the_scan_out():
    snaps = {"K": ss.MomSnap(6.5, 5.0, 6.49, 6.51), "L": ss.MomSnap(9.0, 5.0, 8.80, 9.01)}   # L: a 21-cent spread
    sc = StubScanner(snaps, {"K": 5.0, "L": 5.0})
    res, _ = sc.minute(pd.Timestamp(ts(DAY, "08:00")).to_pydatetime())
    assert res.candidates == () and res.notes.get("leader_spread") == 1


def test_a_leader_without_room_or_with_room_unknown_keeps_the_minute_live():
    snaps = {"K": ss.MomSnap(6.5, 5.0, 6.49, 6.51)}
    for daily in (None, DailyRoom(6.55, (6.6,))):                 # unknown, and resistance 5 cents over the price
        sc = StubScanner(snaps, {"K": 5.0})
        sc.daily_ = {"K": daily}
        res, _ = sc.minute(pd.Timestamp(ts(DAY, "08:00")).to_pydatetime())
        assert [c.symbol for c in res.candidates] == ["K"] and res.failed == {} and "leader_failed" not in res.notes
        assert sc.live_inputs("K", None, pd.Timestamp(ts(DAY, "08:00")))["daily"] == daily   # the entries decide


def test_daily_room_from_split_adjusted_prior_sessions():
    days = list(pd.bdate_range(end=str(PREV), periods=260).date)
    adj = pd.DataFrame({"t": [pd.Timestamp(ts(d, "00:00")) for d in days + [DAY]],
                        "c": [4.0] * 59 + [5.0] * 201 + [99.0], "h": [9.0] * 8 + [6.0] * 252 + [99.0]})
    d = ss.daily_room(adj, DAY)                                    # today's row is not read
    assert d.sma200 == pytest.approx(5.0) and len(d.highs) == 252 and max(d.highs) == 6.0
    young = ss.daily_room(adj.iloc[-51:], DAY)                     # 50 prior sessions: no SMA, the highs it has
    assert young.sma200 is None and len(young.highs) == 50
    assert ss.daily_room(adj.iloc[-1:], DAY) is None                # today's row only: no prior bar, unknown
    assert ss.daily_room(adj[["t", "c"]], DAY) is None and ss.daily_room(None, DAY) is None


def test_a_forward_split_today_does_not_hide_the_leader():
    # 2-for-1 effective today: the raw previous close 10.00 is 5.00 on today's basis; 6.50 is +30%, not -35%
    snaps = {"S": snap(last=6.5, prev=10.0)}
    assert ss.mom_prefilter(snaps, DAY, PREV) == {}
    got = ss.mom_prefilter(snaps, DAY, PREV, {"S": 2.0})
    assert got["S"].prev_close == pytest.approx(5.0) and got["S"].prev_close_raw == 10.0


def test_split_factors_from_raw_and_adjusted_previous_closes():
    class DailyRest:
        def bars(self, symbols, tf, start, end, feed=None, adjustment="raw"):
            c = {"A": 10.0, "B": 4.0} if adjustment == "raw" else {"A": 5.0, "B": 4.0}
            return pd.DataFrame({"symbol": list(c), "t": pd.Timestamp(ts(PREV, "00:00")), "c": list(c.values())})
    assert ss.split_factors(DailyRest(), ["A", "B"], PREV, DAY) == {"A": 2.0}


def test_unknown_foreign_classification_sizes_every_name_as_foreign():
    snaps = {"K": ss.MomSnap(6.5, 5.0, 6.49, 6.51)}
    res, _ = StubScanner(snaps, {"K": 5.0}, foreign=None).minute(pd.Timestamp(ts(DAY, "08:00")).to_pydatetime())
    assert [(c.symbol, c.foreign) for c in res.candidates] == [("K", True)]


# ---- DEC-0089: the SEC reading of rule d, journaled beside the store's (shadow only) -------------------------------
def subs(*filed):
    """An SEC submissions JSON whose recent block holds (form, acceptance time UTC ISO) pairs."""
    return {"filings": {"recent": {"form": [f for f, _ in filed], "acceptanceDateTime": [a for _, a in filed]}}}


def reading(sym, fresh=False, last=6.5):
    from wt.scanner import momentum as mom
    return mom.Reading(symbol=sym, last=last, prev_close=4.0, volume=2e6, dollar_volume=1.3e7, rvol=20.0,
                       float_shares=1e6, bid=6.49, ask=6.51, buyout=False, offering_recent=False, hod=last,
                       hod_min=8 * 60, vwap=6.0, minute=8 * 60, fresh_news=fresh, foreign=False)


class Res:
    def __init__(self, candidates=()):
        self.candidates, self.notes = tuple(candidates), {}


def test_an_sec_news_form_in_the_window_is_news():
    now = pd.Timestamp(ts(DAY, "08:00"))
    since = now - pd.Timedelta(hours=24)
    assert ss.sec_news_recent(subs(("6-K", ts(DAY, "07:30"))), since, now) is True
    assert ss.sec_news_recent(subs(("6-K", ts(DAY, "08:01"))), since, now) is False        # after the minute
    assert ss.sec_news_recent(subs(("6-K", ts(PREV, "07:59"))), since, now) is False       # 24 h + 1 min before
    assert ss.sec_news_recent(subs(("10-Q", ts(DAY, "07:30"))), since, now) is False       # not a news form
    assert ss.sec_news_recent({"filings": {}}, since, now) is None


def test_the_shadow_counts_sec_beside_the_store_and_never_changes_the_rule():
    now = pd.Timestamp(ts(DAY, "08:00")).to_pydatetime()
    js = {1: subs(("8-K", ts(DAY, "07:00"))), 2: subs(), 3: subs(("6-K", ts(DAY, "06:00")))}
    asked = []

    def sec(cik):
        asked.append(cik)
        return js[cik]
    sc = scanner(NewsRest(), cik_of={"A": 1, "B": 2, "C": 3, "D": None}.get, sec=sec, news_shadow=True)
    readings = {"A": reading("A"), "B": reading("B", fresh=True), "C": reading("C", fresh=True), "D": reading("D")}
    fresh = {"A": False, "B": True, "C": True, "D": False}
    got = sc.news_shadow_notes(Res(), readings, fresh, now)
    assert got == {"news_sole": 2, "news_sole_sec": 1, "news_shadow_sec_only": 1, "news_shadow_store_only": 1,
                   "news_shadow_both": 1, "news_shadow_unknown": 1}
    assert fresh == {"A": False, "B": True, "C": True, "D": False}                          # the rule's input is untouched
    sc.news_shadow_notes(Res(), readings, fresh, now)
    assert sorted(asked) == [1, 2, 3]                                                       # read once a minute at most


def test_the_shadow_waits_for_no_entry_and_stops_at_its_cap():
    now = pd.Timestamp(ts(DAY, "08:00")).to_pydatetime()
    calls = []
    sc = scanner(NewsRest(), cik_of=lambda s: ord(s), sec=lambda c: calls.append(c) or subs(), news_shadow=True)
    fresh = {chr(65 + i): False for i in range(ss.MOM_SHADOW_READS + 3)}
    readings = {s: reading(s) for s in fresh}
    assert sc.news_shadow_notes(Res(candidates=[object()]), readings, fresh, now) == {
        "news_sole": len(fresh), "news_shadow_skipped": len(fresh)}                        # a candidate: no SEC read
    assert calls == []
    got = sc.news_shadow_notes(Res(), readings, fresh, now)
    assert len(calls) == ss.MOM_SHADOW_READS and got["news_shadow_skipped"] == 3 and got["news_shadow_neither"] == 10


def test_the_shadow_is_off_from_0930_and_unless_asked():
    late = pd.Timestamp(ts(DAY, "09:30")).to_pydatetime()
    sc = scanner(NewsRest(), cik_of=lambda s: 1, sec=lambda c: subs(), news_shadow=True)
    assert sc.news_shadow_notes(Res(), {"A": reading("A")}, {"A": False}, late) == {}
    assert ss.MomScanner(NewsRest(), DAY, [PREV], ["A"], lambda: None).news_shadow is False  # replay and tests: off


def test_a_shadow_failure_never_fails_the_scan():
    from wt.scanner import momentum as mom
    now = pd.Timestamp(ts(DAY, "08:00")).to_pydatetime()
    res = mom.scan([reading("A")])

    def boom(cik):
        raise ValueError("not json")
    odd = {"filings": {"recent": {"form": [["x"]], "acceptanceDateTime": [ts(DAY, "07:00")]}}}   # unhashable form
    for sec in (boom, lambda c: odd):
        sc = scanner(NewsRest(), cik_of=lambda s: 1, sec=sec, news_shadow=True)
        got = sc.with_news_shadow(res, {"A": reading("A")}, {"A": False}, now)
        assert got.notes == {**res.notes, "news_shadow_error": 1}
        assert got.candidates == res.candidates and got.failed == res.failed and got.qualifying == res.qualifying
    off = scanner(NewsRest(), cik_of=lambda s: 1, sec=boom)
    assert off.with_news_shadow(res, {"A": reading("A")}, {"A": False}, now) is res


def test_each_shadow_read_runs_under_its_budget():
    from wt.data.alpaca import time_left
    now = pd.Timestamp(ts(DAY, "08:00")).to_pydatetime()
    seen = []
    sc = scanner(NewsRest(), cik_of=lambda s: 1, sec=lambda c: seen.append(time_left()) or subs(), news_shadow=True)
    sc.news_shadow_notes(Res(), {"A": reading("A")}, {"A": False}, now)
    assert seen and seen[0] is not None and 0 < seen[0] <= ss.MOM_SHADOW_BUDGET_S


def test_a_slow_shadow_read_is_not_waited_for(monkeypatch):
    import threading
    import time as _t
    monkeypatch.setattr(ss, "MOM_SHADOW_BUDGET_S", 0.2)
    now = pd.Timestamp(ts(DAY, "08:00")).to_pydatetime()
    gate = threading.Event()

    def slow(cik):
        gate.wait(5)                                       # a body that trickles past the budget
        return subs()
    sc = scanner(NewsRest(), cik_of=lambda s: ord(s), sec=slow, news_shadow=True)
    fresh = {"A": False, "B": False}
    t0 = _t.monotonic()
    got = sc.news_shadow_notes(Res(), {s: reading(s) for s in fresh}, fresh, now)
    assert _t.monotonic() - t0 < 1.0 and got["news_shadow_skipped"] == 2
    again = sc.news_shadow_notes(Res(), {s: reading(s) for s in fresh}, fresh, now)
    assert again["news_shadow_skipped"] == 2                # the read still in flight: no second one is started
    gate.set()
