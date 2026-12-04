"""Sleeve S: the day's reversal universe, chosen only from what is known at the time of each scan (HYP-0070).

The registered reversal trial (HYP-0019) takes its universe from the completed daily bar of the day being traded
(`scripts/r3_intraday.py rev_superset`): the day's final low, high and volume. No live process can know those.
This module is the same idea without the look-ahead. Every five minutes the whole market's snapshot is read, and a
name joins the day's universe when, at that moment:

  * its last price is between US$15 and US$250;
  * its session low is at least 3% under its session open; and
  * its volume so far is at least the share of 500,000 that the frozen time-of-day curve
    (config/hod_volume_curve.json) gives for the last completed minute.

It is done in two steps. The snapshot picks candidates: its daily bar carries the regular session's open and low,
but its volume counts pre-market trades too (checked against the feed on 2026-11-19), so on volume it can only say
too much. Each candidate is then confirmed on its own closed regular-session minute bars, which give the open, the
low, the last close and the volume so far exactly; only a confirmed name joins.

A name that has joined stays for the day. Nothing here reads a bar that has not closed or a daily bar of another
day, and nothing here places an order.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from wt.core.clock import ET
from wt.core.config import CONFIG_DIR
from wt.data.alpaca import DATA

CURVE_FILE = CONFIG_DIR / "hod_volume_curve.json"
PRICE = (15.0, 250.0)
DROP_MIN = 0.03
DAY_VOLUME = 500_000
SCAN_EVERY_MIN = 5
SNAPSHOT_CHUNK = 1000           # symbols per snapshot request (2,500 answered in one on 2026-11-19)
SESSION_MIN = 390


def load_curve(path: Path = CURVE_FILE) -> np.ndarray:
    """The frozen cumulative share of a session's volume by minute (index 0 = the 09:30 bar). A file that is not
    such a curve raises: a scan on a wrong curve would admit the wrong names without any sign of it."""
    curve = np.asarray(json.loads(path.read_text())["curve"], float)
    if curve.shape != (SESSION_MIN,) or not np.all(np.isfinite(curve)) or np.any(np.diff(curve) < 0) \
            or curve[-1] != 1.0:
        raise ValueError(f"{path.name} is not a cumulative volume curve of {SESSION_MIN} minutes")
    return curve


def completed_minutes(now: dt.datetime, open_dt: dt.datetime) -> int:
    """Whole minutes of the session that have ended by `now` (0 before 09:31)."""
    return max(0, int((now - open_dt).total_seconds() // 60))


def volume_floor(curve: np.ndarray, minutes_done: int) -> float:
    """The volume a name must have traded by now: 500,000 times the curve's share at the last completed minute.
    Before the first minute has ended there is no completed minute, and nothing qualifies."""
    if minutes_done < 1:
        return float("inf")
    return DAY_VOLUME * float(curve[min(minutes_done, SESSION_MIN) - 1])


@dataclass(frozen=True)
class Snap:
    """What one name's snapshot says about today so far."""
    last: float
    open: float
    low: float
    volume: float


def parse_snapshot(snap: Any, day: dt.date) -> Snap | None:
    """Today's figures from one snapshot, or None when it does not carry them. The daily bar must be today's: before
    a name's first print the feed still shows yesterday's bar, and reading that would be yesterday's drop."""
    if not isinstance(snap, Mapping):
        return None
    bar, trade = snap.get("dailyBar"), snap.get("latestTrade")
    if not isinstance(bar, Mapping) or not isinstance(trade, Mapping):
        return None
    try:
        bar_day = pd.Timestamp(bar["t"]).tz_convert(ET).date()
        traded = pd.Timestamp(trade["t"]).tz_convert(ET).date()
        out = Snap(last=float(trade["p"]), open=float(bar["o"]), low=float(bar["l"]), volume=float(bar["v"]))
    except (KeyError, TypeError, ValueError):
        return None
    if bar_day != day or traded != day:
        return None
    if not all(np.isfinite(x) and x > 0 for x in (out.last, out.open, out.low)) or not np.isfinite(out.volume):
        return None
    return out


def from_bars(bars: pd.DataFrame | None, open_dt: dt.datetime, now: dt.datetime) -> Snap | None:
    """The session so far from 1-minute bars: only bars of the regular session whose minute has ended by `now`."""
    if bars is None or not len(bars):
        return None
    t = pd.to_datetime(bars.t, utc=True)
    b = bars[(t >= pd.Timestamp(open_dt)) & (t + pd.Timedelta(minutes=1) <= pd.Timestamp(now))]
    if not len(b):
        return None
    return Snap(last=float(b.c.iloc[-1]), open=float(b.o.iloc[0]), low=float(b.l.min()), volume=float(b.v.sum()))


def qualifies(s: Snap, floor: float) -> bool:
    return PRICE[0] <= s.last <= PRICE[1] and (s.open - s.low) / s.open >= DROP_MIN - 1e-12 and s.volume >= floor


def tradable_symbols(assets: Iterable[Mapping[str, Any]]) -> list[str]:
    """Active, tradable US stock symbols a snapshot request can carry (no class or unit suffix)."""
    out = {str(a["symbol"]) for a in assets
           if a.get("tradable") and a.get("status", "active") == "active" and str(a.get("symbol", "")).isalpha()}
    return sorted(out)


def fetch_snapshots(a: Any, symbols: list[str]) -> dict[str, Any]:
    """The consolidated-tape snapshot of every symbol, in chunks. A chunk that fails raises: half a market read as
    the whole market would be a silent hole in the universe."""
    out: dict[str, Any] = {}
    for i in range(0, len(symbols), SNAPSHOT_CHUNK):
        got = a.get(f"{DATA}/v2/stocks/snapshots", {"symbols": ",".join(symbols[i:i + SNAPSHOT_CHUNK]), "feed": "sip"})
        if not isinstance(got, Mapping):
            raise ValueError("snapshot reply is not an object")
        out.update(got)
    return out


@dataclass
class Universe:
    """The day's universe. `joined[symbol]` is the scan time at which the name qualified; it never leaves."""
    day: dt.date
    open_dt: dt.datetime
    curve: np.ndarray
    joined: dict[str, dt.datetime] = field(default_factory=dict)
    last_scan: dt.datetime | None = None
    scans: int = 0

    def due(self, now: dt.datetime) -> bool:
        """A scan is due once per five-minute mark of the session, from 09:35."""
        if now < self.open_dt + dt.timedelta(minutes=SCAN_EVERY_MIN):
            return False
        mark = completed_minutes(now, self.open_dt) // SCAN_EVERY_MIN
        return self.last_scan is None or completed_minutes(self.last_scan, self.open_dt) // SCAN_EVERY_MIN < mark

    def candidates(self, snapshots: Mapping[str, Any], now: dt.datetime) -> list[str]:
        """Step one of a scan: the names, not yet in the universe, whose snapshot passes. Marks the scan as run."""
        floor = volume_floor(self.curve, completed_minutes(now, self.open_dt))
        out = []
        for sym in sorted(snapshots):
            if sym in self.joined:
                continue
            s = parse_snapshot(snapshots[sym], self.day)
            if s is not None and qualifies(s, floor):
                out.append(sym)
        self.last_scan, self.scans = now, self.scans + 1
        return out

    def admit(self, candidates: list[str], bars: Mapping[str, pd.DataFrame], now: dt.datetime) -> list[str]:
        """Step two: confirm each candidate on its closed regular-session minute bars. Returns the names that
        joined, in symbol order. A candidate with no bars is not confirmed."""
        floor = volume_floor(self.curve, completed_minutes(now, self.open_dt))
        new = []
        for sym in sorted(candidates):
            s = from_bars(bars.get(sym), self.open_dt, now)
            if sym not in self.joined and s is not None and qualifies(s, floor):
                self.joined[sym] = now
                new.append(sym)
        return new


# ---- Gap Hunter v2 (DEC-0086 "The scan", HYP-0076): the whole market each minute, before the open ---------------------
# The reversal universe above is untouched. This reader serves `wt.scanner.momentum`, which holds the rules.
#
# Each minute from 07:00 the snapshot of every name in the DEC-0085 stock universe is read in batches, SIP named on
# every request. The snapshot is a coarse prefilter only: before a name's first print of the day its daily bar can
# still be the previous session's, so it says nothing exact about today's volume. A name passes it when it has traded
# today, its last trade is between $2 and $20, and it is up at least +30% on the previous session's raw close. Every
# rule is then read on the name's own data:
#
#   the prior close  the previous session's daily bar, split-adjusted to now (the session's share basis)
#   bars             its SIP one-minute bars from 04:00, extended hours included (closed bars only): today's volume
#                    so far, dollar volume, the session VWAP on each bar's typical price, the day's high and its minute
#   relative volume  the prior 20 sessions' raw minute bars (04:00-10:00), each summed from 04:00 up to this minute of the day, put
#                    on the session's basis with the split factors (`features.adjust_pm_volume`, DEC-0085)
#   split factors    f(t) = raw close / split-adjusted close over about 400 days of daily bars, with today's f = 1
#                    (corpactions.factor_series; the same factors put the share count on the session's basis)
#   float            data/edgar shares tables (edgar.SharesOutstanding with those factors), read once
#   spread           the snapshot's latest quote
#   buyout           the forward news source (DEC-0081): any headline since 16:00 of the previous session that the
#                    registered catalyst reading calls a buyout offer. Read every minute for the names left; only a
#                    yes or no is kept, never a headline or a category
#   fresh news       the same read (DEC-0088 rule d), from the earlier of that 16:00 and 24 hours before the minute: is
#                    there an item created in the 24 hours before it? A failed read is unknown (`news_unknown`)
#   foreign          the asset list's name (universe.foreign_symbols, DEC-0088 rule c), passed in as `foreign`
#   daily room       DEC-0088 rule a: from the same split-adjusted daily bars, prior sessions only, the 200-day SMA of
#                    the closes (200 sessions or more only) and the highs of up to the last 252 sessions
#                    (setups_live.DailyRoom). No bars at all: unknown, and the entries say `room_unknown`. An entry
#                    check, not a scan rule: it never fails a name here
#   MACD seed        the previous session's one-minute closes, 04:00-20:00, split-adjusted to today's basis, read with
#                    the day context (DEC-0088 choice e). A failed read leaves no seed
#   the leader       DEC-0088 rule b ranks every prefiltered name. A name that leads on its raw previous close and has
#                    no day context yet has its context read, so the leader is ranked on the split basis
#   offering         the name's SEC filings (by its CIK): a 424B1, 424B4 or 424B5 accepted in the last 30 sessions
#                    (today and the 29 before it).
#                    Read once a session per name; unreadable is unknown
# The day context of a name (prior close, factors, baseline bars, float, offering) is read once a session, and only
# for the names today's own bars have not already failed (volume, VWAP, the back side): a name those fail is
# journaled with them and the context-only rules as unread. Context is stored group by group.
MOM_PRICE_PREFILTER = (2.0, 20.0)
MOM_CHANGE_PREFILTER = 0.30
MOM_DAILY_DAYS = 400
MOM_CONTEXT_GROUP = 20               # names whose day context is read (and stored) together
MOM_OFFERING_SESSIONS = 30           # today and the 29 sessions before it
MOM_SCAN_END = "10:00"               # the scan's last minute: the baselines' windows reach as far (DEC-0086 rule 3)
MOM_PM_FROM = "04:00"
MOM_SEED_TO = "20:00"                # the previous session's last minute read for the MACD seed
MOM_SEED_MAX = 390                   # closes kept for the seed
MOM_LEADER_TRIES = 5                 # context reads a minute to put the leader on the split basis
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/"
SEC_UA = {"User-Agent": "wt-research personal-trading-research-bot"}
# DEC-0089 (shadow only): an SEC filing as the news of DEC-0088 rule d, journaled beside the store's answer. It decides
# nothing: the rule still reads DEC-0081's store. The forms are frozen by the record.
SEC_NEWS_FORMS = frozenset({"8-K", "6-K", "425", "SC TO-T", "SC TO-C", "SC14D9C", "424B1", "424B4", "424B5"})
MOM_SHADOW_READS = 10                # SEC reads a minute at most, for the shadow
MOM_SHADOW_TTL_S = 60.0              # a CIK's submissions are read again after this long
MOM_SHADOW_BUDGET_S = 5.0            # the shadow's own time at one scan; past it the rest are skipped


@dataclass(frozen=True)
class MomSnap:
    last: float
    prev_close_raw: float
    bid: float | None
    ask: float | None
    traded_at: pd.Timestamp | None = None     # the last trade's time (UTC)
    day_volume: float | None = None           # today's daily bar volume, when the daily bar is today's
    minute_bar: tuple[pd.Timestamp, float] | None = None   # the snapshot's minute bar (start, volume)
    split: float = 1.0                        # raw / split-adjusted previous close: a split effective today

    @property
    def prev_close(self) -> float:
        """The previous close on today's share basis (the raw close over today's split factor)."""
        return self.prev_close_raw / self.split


def forming_volume(sn: MomSnap | None, closed: pd.DataFrame | None, now: Any) -> float | None:
    """The volume of the minute now forming (DEC-0088 choice h): the snapshot's minute bar when it is that minute's,
    else today's daily-bar volume less today's closed bars from 04:00 (never under 0), else None (unknown)."""
    if sn is None:
        return None
    start = pd.Timestamp(now).floor("min")
    if sn.minute_bar is not None and sn.minute_bar[0] == start:
        return float(sn.minute_bar[1])
    if sn.day_volume is not None and closed is not None and len(closed):
        return max(0.0, float(sn.day_volume) - float(np.asarray(closed.v, float).sum()))
    return None


def parse_mom_snapshot(snap: Any, day: dt.date, prev: dt.date) -> MomSnap | None:
    """The last trade (today's only), the previous session's raw close and the latest quote from one snapshot."""
    if not isinstance(snap, Mapping):
        return None
    trade, bar, pbar = snap.get("latestTrade"), snap.get("dailyBar"), snap.get("prevDailyBar")
    if not isinstance(trade, Mapping):
        return None
    try:
        traded = pd.Timestamp(trade["t"])
        if traded.tz_convert(ET).date() != day:
            return None
        last = float(trade["p"])
        prev_close = None
        for b in (bar, pbar):                       # the previous session's bar: dailyBar before today's first bar
            if isinstance(b, Mapping) and pd.Timestamp(b["t"]).tz_convert(ET).date() == prev:
                prev_close = float(b["c"])
        q = snap.get("latestQuote")
        bid = float(q["bp"]) if isinstance(q, Mapping) and q.get("bp") else None
        ask = float(q["ap"]) if isinstance(q, Mapping) and q.get("ap") else None
    except (KeyError, TypeError, ValueError):
        return None
    if prev_close is None or not (np.isfinite(last) and last > 0 and np.isfinite(prev_close) and prev_close > 0):
        return None
    day_v: float | None = None
    mbar: tuple[pd.Timestamp, float] | None = None
    try:                                        # optional: the forming minute's volume (DEC-0088 choice h)
        if isinstance(bar, Mapping) and pd.Timestamp(bar["t"]).tz_convert(ET).date() == day:
            day_v = float(bar["v"])
    except (KeyError, TypeError, ValueError):
        day_v = None
    mb = snap.get("minuteBar")
    try:
        if isinstance(mb, Mapping):
            mbar = (pd.Timestamp(mb["t"]).tz_convert("UTC"), float(mb["v"]))
    except (KeyError, TypeError, ValueError):
        mbar = None
    return MomSnap(last, prev_close, bid, ask, traded.tz_convert("UTC"), day_v, mbar)


def mom_prefilter(snaps: Mapping[str, Any], day: dt.date, prev: dt.date,
                  splits: Mapping[str, float] | None = None, rules: Any = None) -> dict[str, MomSnap]:
    """The names priced $2-$20 and up at least +30% on today's share basis (V3: its own price and change, via
    `rules`). `splits`: raw / split-adjusted previous close for the names with a split effective today
    (`split_factors`), so a forward split cannot hide a leader whose raw change reads under +30% (DEC-0088 rule b)."""
    from dataclasses import replace as _replace
    price, change = (MOM_PRICE_PREFILTER, MOM_CHANGE_PREFILTER) if rules is None else (rules.price, rules.change_min)
    out = {}
    for sym in sorted(snaps):
        s = parse_mom_snapshot(snaps[sym], day, prev)
        if s is None:
            continue
        f = (splits or {}).get(sym, 1.0)
        if f != 1.0:
            s = _replace(s, split=f)
        if price[0] <= s.last <= price[1] and s.last / s.prev_close - 1 >= change - 1e-9:
            out[sym] = s
    return out


def split_factors(rest: Any, symbols: list[str], prev: dt.date, day: dt.date) -> dict[str, float]:
    """Raw / split-adjusted close of the previous session for every symbol whose two differ: the splits effective
    since then, today's included. Read once a session, in chunks; a failed read raises (the caller retries)."""
    from wt.core.clock import et, to_utc_iso
    start, end = to_utc_iso(et(prev, "00:00")), to_utc_iso(et(day, "00:00"))
    out: dict[str, float] = {}
    for i in range(0, len(symbols), SNAPSHOT_CHUNK):
        chunk = symbols[i:i + SNAPSHOT_CHUNK]
        raw = rest.bars(chunk, "1Day", start, end, feed="sip", adjustment="raw")
        adj = rest.bars(chunk, "1Day", start, end, feed="sip", adjustment="split")
        if not len(raw) or not len(adj):
            continue
        if "symbol" not in raw:
            raw, adj = raw.assign(symbol=chunk[0]), adj.assign(symbol=chunk[0])
        r = raw.groupby("symbol").c.last()
        a = adj.groupby("symbol").c.last()
        for sym in r.index.intersection(a.index):
            rv, av = float(r[sym]), float(a[sym])
            if rv > 0 and av > 0 and abs(rv / av - 1.0) > 1e-6:
                out[str(sym)] = rv / av
    return out


def minute_of_day(t: Any) -> int:
    x = pd.Timestamp(t).tz_convert(ET)
    return int(x.hour * 60 + x.minute)


def window_volumes(bars: pd.DataFrame, sessions: list[dt.date], upto_min: int) -> list[tuple[dt.date, float]]:
    """Each session's volume from 04:00 up to (not including) minute `upto_min` of its New York day. A session with
    no bar in the window counts as zero shares (it did not trade then)."""
    if not len(bars):
        return [(d, 0.0) for d in sessions]
    t = pd.to_datetime(bars.t, utc=True).dt.tz_convert(ET)
    m = (t.dt.hour * 60 + t.dt.minute).to_numpy()
    days = t.dt.date.to_numpy()
    v = bars.v.to_numpy(float)
    start = 4 * 60
    out = []
    for d in sessions:
        sel = (days == d) & (m >= start) & (m < upto_min)
        out.append((d, float(v[sel].sum())))
    return out


def bar_facts(bars: pd.DataFrame) -> tuple[float, float, float | None, float, int]:
    """(volume, dollar volume, VWAP on the typical price, the day's high, its minute) of today's closed bars."""
    if not len(bars):
        return 0.0, 0.0, None, 0.0, 0
    v = bars.v.to_numpy(float)
    tp = (bars.h.to_numpy(float) + bars.l.to_numpy(float) + bars.c.to_numpy(float)) / 3
    vw = float((tp * v).sum() / v.sum()) if v.sum() > 0 else None
    i = int(np.argmax(bars.h.to_numpy(float)))                    # the first bar to reach the day's high
    return float(v.sum()), float((tp * v).sum()), vw, float(bars.h.iloc[i]), minute_of_day(bars.t.iloc[i])


def split_table(raw: pd.DataFrame, adj: pd.DataFrame, day: dt.date) -> Any:
    """SplitFactors from raw and split-adjusted daily bars (columns symbol, t, c), with f = 1 on `day` itself: the
    adjusted series is on today's basis, and today's bars are too (DEC-0085)."""
    from wt.data.corpactions import SplitFactors, factor_series

    def dated(b: pd.DataFrame) -> pd.DataFrame:
        if not len(b):
            return pd.DataFrame(columns=["symbol", "date", "c"])
        return b.assign(date=pd.to_datetime(b.t, utc=True).dt.tz_convert(ET).dt.date)[["symbol", "date", "c"]]
    f = factor_series(dated(raw), dated(adj))
    syms = sorted(set(f.symbol)) if len(f) else []
    today = pd.DataFrame({"symbol": syms, "date": [day] * len(syms), "f": [1.0] * len(syms)})
    return SplitFactors(pd.concat([f, today], ignore_index=True) if len(f) else today)


def offering_recent(filings: Any, since: pd.Timestamp, until: pd.Timestamp) -> bool | None:
    """Was a 424B1, 424B4 or 424B5 accepted in [since, until)? From an SEC submissions JSON's recent block."""
    from wt.scanner.edgar_catalyst import OFFERING
    try:
        recent = filings["filings"]["recent"]
        forms, times = list(recent["form"]), list(recent["acceptanceDateTime"])
    except (KeyError, TypeError):
        return None
    for f, a in zip(forms, times, strict=False):
        if f in OFFERING:
            try:
                t = pd.Timestamp(a)
                t = t.tz_localize("UTC") if t.tzinfo is None else t
            except (TypeError, ValueError):
                continue
            if since <= t < until:
                return True
    return False


def sec_news_recent(filings: Any, since: pd.Timestamp, until: pd.Timestamp) -> bool | None:
    """DEC-0089: was a form of SEC_NEWS_FORMS accepted in [since, until]? From an SEC submissions JSON's recent block;
    None when the block cannot be read."""
    try:
        recent = filings["filings"]["recent"]
        forms, times = list(recent["form"]), list(recent["acceptanceDateTime"])
    except (KeyError, TypeError):
        return None
    for f, a in zip(forms, times, strict=False):
        if f in SEC_NEWS_FORMS:
            try:
                t = pd.Timestamp(a)
                t = t.tz_localize("UTC") if t.tzinfo is None else t
            except (TypeError, ValueError):
                continue
            if since <= t <= until:
                return True
    return False


def sec_get(cik: int) -> Any:
    """The SEC submissions JSON of one CIK, or None. One try, short timeouts: a live scan never waits on backoff, and
    inside a caller's deadline (`alpaca.call_deadline`) the timeouts are cut to the time left."""
    import requests

    from wt.data.alpaca import time_left
    left = time_left()
    if left is not None and left < 1.0:
        return None                                   # too little time left to be worth a try
    if left is None:
        connect, read = 3.05, 8.0
    else:                                             # requests times each phase apart: the two sum to the time left
        connect = min(3.05, left / 3)
        read = min(8.0, left - connect)
    try:
        r = requests.get(f"{SEC_SUBMISSIONS}CIK{int(cik):010d}.json", headers=SEC_UA, timeout=(connect, read))
    except requests.RequestException:
        return None
    return r.json() if r.status_code == 200 else None


@dataclass
class MomName:
    """A name's day context, read once a session."""
    prev_close: float | None
    base: pd.DataFrame                   # raw minute bars of the prior sessions, 04:00-10:00
    splits: Any                          # corpactions.SplitFactors
    float_shares: float | None
    offering: bool | None
    seed: np.ndarray = field(default_factory=lambda: np.zeros(0))   # MACD seed closes (DEC-0088 choice e)
    daily: Any = None                    # setups_live.DailyRoom, or None: unknown (DEC-0088 rule a)


def daily_room(adj: pd.DataFrame | None, day: dt.date) -> Any:
    """A name's daily resistance (DEC-0088 rule a) from its split-adjusted daily bars before `day`: the 200-day SMA of
    the closes (left out under 200 sessions) and the highs of up to the last 252 sessions. None only when there is no
    prior daily bar to read."""
    from wt.live.setups_live import ROOM_HIGHS_N, ROOM_SMA_N, DailyRoom
    if adj is None or not len(adj) or "h" not in adj or "c" not in adj:
        return None
    b = adj.assign(date=pd.to_datetime(adj.t, utc=True).dt.tz_convert(ET).dt.date).sort_values("date")
    b = b[b.date < day].drop_duplicates("date", keep="last")
    c, h = np.asarray(b.c, float), np.asarray(b.h, float)
    if not len(c):
        return None
    sma = float(c[-ROOM_SMA_N:].mean()) if len(c) >= ROOM_SMA_N and np.all(np.isfinite(c[-ROOM_SMA_N:])) else None
    highs = tuple(float(x) for x in h[-ROOM_HIGHS_N:] if np.isfinite(x))
    return DailyRoom(sma, highs)


def seed_closes(bars: pd.DataFrame | None) -> np.ndarray:
    """The last MOM_SEED_MAX closes of a name's previous-session bars, oldest first (none: an empty array)."""
    if bars is None or not len(bars) or "c" not in bars:
        return np.zeros(0)
    b = bars.assign(t=pd.to_datetime(bars.t, utc=True)).sort_values("t")
    return np.asarray(b.c, float)[-MOM_SEED_MAX:]


class ScanLate(Exception):
    """The scan's own deadline passed between two reads (MomScanner.minute's `end`): it ends with what it has."""


def v2_notes(readings: list[Any]) -> dict[str, int]:
    """Counts of what V2 (HYP-0076's rules) makes of the same minute, beside a V3 scan (DEC-0090): over the names
    V2's prefilter keeps, its qualifying and candidate counts, its leader sit-out and its one-rule failures. Codes
    and counts only."""
    from wt.scanner import momentum as mom
    pool = [r for r in readings if mom.leader_pool(r, mom.V2)]
    res = mom.scan(pool, mom.V2)
    out = {"v2_qualifying": len(res.qualifying), "v2_candidates": len(res.candidates)}
    if res.notes.get("leader_failed"):
        out["v2_leader_failed"] = 1
    for r in pool:
        why = mom.failures(r, mom.V2)
        if len(why) == 1:
            out[f"v2_sole_{why[0]}"] = out.get(f"v2_sole_{why[0]}", 0) + 1
    return out


@dataclass
class MomScanner:
    """Gap Hunter v2's minute scan. `rest`: the market-data client (AlpacaREST, or the replay's). `universe`: the
    DEC-0085 stock universe. `sessions`: the market calendar's sessions before today, oldest first. `shares`: an
    edgar.SharesOutstanding built with `split_factors` reading this scanner's per-name factors, or None. `cik_of`
    and `sec`: the CIK map and the SEC reader (injected by the tests)."""
    rest: Any
    day: dt.date
    sessions: list[dt.date]
    universe: list[str]
    clock: Any
    shares_asof: Any = None              # (symbol, date, SplitFactors) -> float | None
    cik_of: Any = None                   # symbol -> int | None
    sec: Any = sec_get
    foreign: frozenset[str] | None = frozenset()   # DEC-0088 rule c: universe.foreign_symbols; None: unknown, all foreign
    splits: dict[str, float] | None = None   # today's split factors (split_factors), read once a session
    names: dict[str, MomName] = field(default_factory=dict)
    bars: dict[str, pd.DataFrame] = field(default_factory=dict)
    scans: int = 0
    lock: Any = field(default_factory=threading.Lock)
    bars_lock: Any = field(default_factory=threading.Lock)     # the bar cache: refreshed from two threads
    sec_cache: dict[int, Any] = field(default_factory=dict)     # CIK -> submissions JSON, read once a session
    news_shadow: bool = False            # DEC-0089: journal the SEC reading of rule d beside the store's (live runner)
    rules: Any = None                    # momentum.Rules of the switched-on trial; None: V2 (HYP-0076)
    shadow_pool: Any = None              # one worker for the shadow's SEC reads (made on first use)
    shadow_job: Any = None               # its read in flight, if any
    sec_live: dict[int, tuple[float, Any]] = field(default_factory=dict)   # CIK -> (monotonic read time, JSON)
    dropped: list[str] = field(default_factory=list)            # names the last scan's deadline cut short
    end: float | None = None                                    # the running scan's own deadline (time.monotonic)

    def late(self) -> bool:
        return self.end is not None and time.monotonic() >= self.end

    @property
    def prev(self) -> dt.date:
        return self.sessions[-1]

    def snapshots(self) -> dict[str, MomSnap]:
        if self.splits is None:                          # once a session; a failed read fails this scan, retried next
            self.splits = split_factors(self.rest, self.universe, self.prev, self.day)
        return mom_prefilter(fetch_snapshots(self.rest, self.universe), self.day, self.prev, self.splits, self.rules)

    def _context(self, syms: list[str]) -> None:
        """Read the day context of names new to the scan. Each group of names is stored as soon as it is read, so a
        scan cut short by its deadline keeps what it finished and the next minute starts from there."""
        from wt.core.clock import et, to_utc_iso
        new = [s for s in syms if s not in self.names]
        for i in range(0, len(new), MOM_CONTEXT_GROUP):
            try:
                if self.late():
                    raise ScanLate
                self._context_group(new[i:i + MOM_CONTEXT_GROUP], et, to_utc_iso)
            except (ScanLate, TimeoutError):
                # the deadline: the names left have no context this minute (unread, so they fail as unknown) and
                # are read first next minute; nothing half-read is stored
                self.dropped += new[i:]
                return

    def _context_group(self, new: list[str], et: Any, to_utc_iso: Any) -> None:
        start = to_utc_iso(et(self.day - dt.timedelta(days=MOM_DAILY_DAYS), "00:00"))
        end = to_utc_iso(et(self.day, "00:00"))

        def tagged(b: pd.DataFrame) -> pd.DataFrame:
            return b.assign(symbol=new[0]) if len(b) and "symbol" not in b else b
        raw = tagged(self.rest.bars(new, "1Day", start, end, feed="sip", adjustment="raw"))
        adj = tagged(self.rest.bars(new, "1Day", start, end, feed="sip", adjustment="split"))
        sf = split_table(raw, adj, self.day)
        parts = []                                    # each prior session's 04:00-10:00 only, raw shares
        for d in self.sessions[-20:]:
            pm = self.rest.bars(new, "1Min", to_utc_iso(et(d, MOM_PM_FROM)), to_utc_iso(et(d, MOM_SCAN_END)),
                                feed="sip", adjustment="raw")
            if len(pm):
                parts.append(tagged(pm))
        pm = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["symbol", "t", "v"])
        try:                                          # DEC-0088 choice e: the MACD seed; unread is no seed, no veto
            seed = tagged(self.rest.bars(new, "1Min", to_utc_iso(et(self.prev, MOM_PM_FROM)),
                                         to_utc_iso(et(self.prev, MOM_SEED_TO)), feed="sip", adjustment="split"))
        except (ScanLate, TimeoutError):
            raise                                     # out of time: nothing half-read is kept, read again next minute
        except Exception:  # noqa: BLE001
            seed = pd.DataFrame(columns=["symbol", "t", "c"])
        first = self.sessions[-(MOM_OFFERING_SESSIONS - 1)] if len(self.sessions) >= MOM_OFFERING_SESSIONS - 1 \
            else self.sessions[0]
        since = pd.Timestamp(et(first, "00:00"))
        for s in new:
            a = adj[adj.symbol == s] if len(adj) else adj
            pa = a[pd.to_datetime(a.t, utc=True).dt.tz_convert(ET).dt.date == self.prev] if len(a) else a
            prev_close = float(pa.c.iloc[-1]) if len(pa) else None
            fl = None
            if self.shares_asof is not None:
                try:
                    fl = self.shares_asof(s, self.day, sf)
                except Exception:  # noqa: BLE001 — an unreadable count is an unknown one
                    fl = None
            off: bool | None = None
            cik = self.cik_of(s) if self.cik_of is not None else None
            if cik is not None:
                got = self.sec_cache.get(cik)
                if got is None:
                    if self.late():
                        raise ScanLate                    # never stored as "unknown" for the day: read next minute
                    got = self.sec(cik)
                    if got is not None:
                        self.sec_cache[cik] = got
                off = offering_recent(got, since, pd.Timestamp(self.clock())) if got is not None else None
            base = pm[pm.symbol == s].reset_index(drop=True) if len(pm) else pd.DataFrame(columns=["t", "v"])
            sb = seed[seed.symbol == s] if len(seed) and "symbol" in seed else seed
            self.names[s] = MomName(prev_close, base, sf, fl, off, seed_closes(sb), daily_room(a, self.day))

    def refresh_bars(self, syms: list[str], now: dt.datetime) -> None:
        """Today's closed one-minute bars from 04:00 for these names: new names whole, the rest from their last bar."""
        from wt.core.clock import et, to_utc_iso
        cut = pd.Timestamp(now).floor("min")
        groups: dict[str, list[str]] = {}
        for s in syms:
            have = self.bars.get(s)
            start = to_utc_iso(et(self.day, MOM_PM_FROM)) if have is None or not len(have) \
                else to_utc_iso(pd.Timestamp(have.t.iloc[-1]).to_pydatetime())
            groups.setdefault(start, []).append(s)
        for start, group in groups.items():
            got = self.rest.bars(group, "1Min", start, to_utc_iso(now), feed="sip", adjustment="raw")
            if len(got) and "symbol" not in got:
                got = got.assign(symbol=group[0])
            for s in group:
                g = got[got.symbol == s][["t", "o", "h", "l", "c", "v"]] if len(got) else got
                if len(g):                             # this read's closed bars only: its own `now` cuts only them
                    g = g.assign(t=pd.to_datetime(g.t, utc=True))
                    g = g[g.t + pd.Timedelta(minutes=1) <= cut]
                # The scan's thread and the held name's poll both refresh: the cache is merged by bar time under a
                # lock, so a read that answers later but saw less never drops a newer closed bar.
                with self.bars_lock:
                    old = self.bars.get(s)
                    df = pd.concat([old, g], ignore_index=True) if old is not None and len(old) else g
                    if len(df):
                        df = df.assign(t=pd.to_datetime(df.t, utc=True)).drop_duplicates("t", keep="last") \
                            .sort_values("t").reset_index(drop=True)
                    self.bars[s] = df

    def _buyouts(self, syms: list[str], now: dt.datetime) -> dict[str, bool | None]:
        return self._news(syms, now)[0]

    def _news(self, syms: list[str], now: dt.datetime) -> tuple[dict[str, bool | None], dict[str, bool | None]]:
        """(buyout, fresh news) per name from one read of DEC-0081's store. Buyout: a headline since 16:00 of the
        previous session that the catalyst reading calls a buyout offer. Fresh news (DEC-0088 rule d): an item created
        in the 24 hours before `now`. A failed read leaves both unknown (None)."""
        from wt.core.clock import et, to_utc_iso
        from wt.scanner import momentum as mom
        from wt.scanner.catalyst import best_catalyst_spec
        close = pd.Timestamp(et(self.prev, "16:00"))
        fresh_from = pd.Timestamp(now) - pd.Timedelta(hours=mom.NEWS_HOURS)
        try:
            news = self.rest.news(syms, to_utc_iso(min(close, fresh_from).to_pydatetime()), to_utc_iso(now))
        except Exception:  # noqa: BLE001 — unread news is unknown
            return {s: None for s in syms}, {s: None for s in syms}
        heads: dict[str, list[str]] = {s: [] for s in syms}
        fresh: dict[str, bool | None] = {s: False for s in syms}
        for n in news:
            try:
                made = pd.Timestamp(n.get("created_at"))
                made = made.tz_localize("UTC") if made.tzinfo is None else made
            except (TypeError, ValueError):
                made = None
            for s in n.get("symbols", []) or []:
                if s not in heads:
                    continue
                if made is not None and made >= close and n.get("headline"):
                    heads[s].append(str(n["headline"]))
                if made is not None and fresh_from <= made <= pd.Timestamp(now):
                    fresh[s] = True
        return {s: best_catalyst_spec(heads[s])[1] == "buyout_offer" for s in syms}, fresh

    def live_inputs(self, sym: str, sn: MomSnap | None, now: Any) -> dict[str, Any]:
        """What the entries read live beside the closed bars (DEC-0088 choices e and h): the MACD seed and the forming
        minute's volume, as keyword arguments of setups_live.mom_signals."""
        ctx = self.names.get(sym)
        return {"seed": ctx.seed if ctx is not None else None,
                "live_volume": forming_volume(sn, self.bars.get(sym), now), "daily": self.daily_room(sym)}

    def daily_room(self, sym: str) -> Any:
        """The name's daily resistance (DEC-0088 rule a), or None when unknown."""
        ctx = self.names.get(sym)
        return ctx.daily if ctx is not None else None

    def minute(self, now: dt.datetime, end: float | None = None) -> tuple[Any, dict[str, MomSnap]]:
        """One scan at `now`: (momentum.Scan, the prefilter's snapshots). Raises when a read fails, or while an
        earlier scan is still running: the caller journals it and scans next minute. `end` (time.monotonic): the
        scan's own deadline, checked between reads. Past it the scan ends with what it has; the names it could not
        read are in `dropped` and fail this minute's rules as unread."""
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("the previous scan is still running")
        try:
            self.end, self.dropped = end, []
            return self._minute(now)
        finally:
            self.end = None
            self.lock.release()

    def _minute(self, now: dt.datetime) -> tuple[Any, dict[str, MomSnap]]:
        from wt.scanner import features
        from wt.scanner import momentum as mom
        rules = self.rules or mom.V2
        snaps = self.snapshots()
        syms = sorted(snaps)
        self.scans += 1
        if not syms:
            empty = mom.scan([], rules)
            if rules is not mom.V2:
                empty = replace(empty, notes=dict(sorted({**empty.notes, **v2_notes([])}.items())))
            return empty, snaps
        self.refresh_bars(syms, now)
        now_min = minute_of_day(now)
        # what today's bars already decide (volume, VWAP, the back side) is read before any day context is fetched
        facts = {}
        for s in syms:
            b = self.bars.get(s)
            if b is None or not len(b):
                continue
            facts[s] = bar_facts(b)
        early = {s for s, (vol, _, vw, hod, hod_min) in facts.items()
                 if vol >= rules.volume_floor(now_min) and vw is not None and snaps[s].last >= vw
                 and not (hod_min < mom.BACK_SIDE_BEFORE_MIN and snaps[s].last < max(hod, snaps[s].last)
                          * (1 - mom.BACK_SIDE_DROP))}
        self._context(sorted(early))
        if early and self.late():
            self.dropped = sorted(set(self.dropped) | early)      # no news read: every one fails as unknown
            buy: dict[str, bool | None] = {}
            fresh: dict[str, bool | None] = {}
        else:
            buy, fresh = self._news(sorted(early), now) if early else ({}, {})
        sec: dict[str, bool | None] = {}
        if not rules.news_gate and now_min < mom.NEWS_UNTIL_MIN and not self.late():
            # V3: no fresh news is half size; an SEC filing may say what the late store does not (never a failure)
            sec = self.sec_recent(sorted(x for x in early if fresh.get(x) is not True), now)

        def reading(s: str) -> Any:
            if s in facts:
                vol, dvol, vw, hod, hod_min = facts[s]
            else:                                     # no closed bar yet today: still ranked for the leader check
                vol, dvol, vw, hod, hod_min = 0.0, 0.0, None, 0.0, now_min
            sn = snaps[s]
            last = max(sn.last, 0.0)
            ctx = self.names.get(s)
            rvol: float | None = None
            fl: float | None = None
            off: bool | None = None
            bo: bool | None = False
            fr: bool | None = True                    # not read: the name fails on today's bars already
            prev_close = ctx.prev_close if ctx is not None and ctx.prev_close is not None else sn.prev_close
            if s in early and ctx is not None and ctx.prev_close is not None:
                win = window_volumes(ctx.base, self.sessions[-mom.RVOL_SESSIONS:], now_min)
                base = pd.DataFrame({"symbol": [s] * len(win), "date": [d for d, _ in win],
                                     "pm_volume": [v for _, v in win]})
                base = features.adjust_pm_volume(base, ctx.splits, self.day)
                rvol = mom.rvol_tod(vol, [float(x) for x in base.pm_volume]) if len(ctx.base) else None
                fl, off, bo, fr = ctx.float_shares, ctx.offering, buy.get(s), fresh.get(s)
            return mom.Reading(symbol=s, last=last, prev_close=prev_close, volume=vol, dollar_volume=dvol,
                               rvol=rvol, float_shares=fl, bid=sn.bid, ask=sn.ask, buyout=bo,
                               offering_recent=off, hod=max(hod, last),
                               hod_min=hod_min if hod >= last else now_min,
                               vwap=vw if vw is not None else float("inf"), minute=now_min, fresh_news=fr,
                               foreign=self.foreign is None or s in self.foreign,   # unknown: half size
                               sec_news=sec.get(s), context_read=s in early)
        readings = {s: reading(s) for s in syms}
        for _ in range(MOM_LEADER_TRIES):             # DEC-0088 rule b: rank the leader on the split basis
            pool = [r for r in readings.values() if mom.leader_pool(r)]
            if not pool:
                break
            lead = min(pool, key=mom.rank_key).symbol
            if lead in self.names:
                break
            self._context([lead])
            readings[lead] = reading(lead)
        readings_ = [readings[s] for s in syms]
        res = mom.scan(readings_, rules)
        if rules is not mom.V2:
            res = replace(res, notes=dict(sorted({**res.notes, **v2_notes(readings_)}.items())))
        return self.with_news_shadow(res, readings, fresh, now), snaps

    def sec_recent(self, syms: list[str], now: dt.datetime) -> dict[str, bool | None]:
        """V3: did an SEC filing of SEC_NEWS_FORMS land in the 24 hours before `now`, per name (None: not read)? The
        same single worker, cache and budget as DEC-0089's shadow (whose reads then come from this cache)."""
        from wt.scanner import momentum as mom
        until = pd.Timestamp(now)
        until = until.tz_localize("UTC") if until.tzinfo is None else until
        since = until - pd.Timedelta(hours=mom.NEWS_HOURS)
        out: dict[str, bool | None] = {}
        t0, reads = time.monotonic(), 0
        for s in syms:
            cik = self.cik_of(s) if self.cik_of is not None else None
            if cik is None:
                continue
            got = self.sec_live.get(cik)
            if got is None or time.monotonic() - got[0] >= MOM_SHADOW_TTL_S:
                if reads >= MOM_SHADOW_READS or self.late() or time.monotonic() - t0 >= MOM_SHADOW_BUDGET_S:
                    continue
                reads += 1
                stop = t0 + MOM_SHADOW_BUDGET_S if self.end is None else min(t0 + MOM_SHADOW_BUDGET_S, self.end)
                try:
                    ok, js = self._shadow_read(cik, stop)
                except Exception:  # noqa: BLE001 — unread is unknown: half size, as no news
                    ok, js = False, None
                if not ok:
                    break
                got = (time.monotonic(), js) if js is not None else None
                if got is None:
                    continue
                self.sec_live[cik] = got
            out[s] = sec_news_recent(got[1], since, until)
        return out

    def with_news_shadow(self, res: Any, readings: Mapping[str, Any], fresh: Mapping[str, bool | None],
                         now: dt.datetime) -> Any:
        """The scan with DEC-0089's counts merged into its notes (unchanged when the shadow is off). A failure of the
        shadow is one `news_shadow_error` count: a measurement never fails the live scan."""
        if not self.news_shadow:
            return res
        try:
            extra = self.news_shadow_notes(res, readings, fresh, now)
        except Exception:  # noqa: BLE001
            extra = {"news_shadow_error": 1}
        return replace(res, notes=dict(sorted({**res.notes, **extra}.items()))) if extra else res

    def _shadow_read(self, cik: int, stop: float) -> tuple[bool, Any]:
        """(finished, the SEC JSON or None) for one shadow read, waited for until `stop` (time.monotonic) at most.
        Requests' read timeout bounds silence, not a slow body, so the read runs on the shadow's own single worker and
        the scan stops waiting at `stop`. A read still running from before means no new one (not finished)."""
        import concurrent.futures as cf

        from wt.data.alpaca import call_deadline
        if self.shadow_job is not None and not self.shadow_job.done():
            return False, None
        if self.shadow_pool is None:
            self.shadow_pool = cf.ThreadPoolExecutor(1, thread_name_prefix="sec-shadow")

        def run() -> Any:
            with call_deadline(stop):                    # its connect and read timeouts are cut to the time left
                return self.sec(cik)
        self.shadow_job = self.shadow_pool.submit(run)
        try:
            return True, self.shadow_job.result(timeout=max(stop - time.monotonic(), 0.0))
        except cf.TimeoutError:
            return False, None

    def news_shadow_notes(self, res: Any, readings: Mapping[str, Any], fresh: Mapping[str, bool | None],
                          now: dt.datetime) -> dict[str, int]:
        """DEC-0089's counts for one scan before 09:30: for each name whose news was read from the store (`fresh`),
        did an SEC filing of SEC_NEWS_FORMS land in the same 24 hours? Counts only, merged into the scan's notes; the
        rule's answer is untouched. Read only at a scan with no candidate (an entry never waits on it), at most
        MOM_SHADOW_READS SEC reads within MOM_SHADOW_BUDGET_S and the scan's deadline; the names left are skipped.
        `news_sole`: names whose only failing code is `news`; `news_sole_sec`: of those, the ones SEC says are fresh."""
        from wt.scanner import momentum as mom
        if minute_of_day(now) >= mom.NEWS_UNTIL_MIN or not fresh:
            return {}
        out: dict[str, int] = {}

        def add(k: str, n: int = 1) -> None:
            out[k] = out.get(k, 0) + n
        sole = {s for s in fresh if s in readings and mom.failures(readings[s]) == ["news"]}
        if sole:
            add("news_sole", len(sole))
        if res.candidates:
            add("news_shadow_skipped", len(fresh))
            return out
        until = pd.Timestamp(now)
        until = until.tz_localize("UTC") if until.tzinfo is None else until
        since = until - pd.Timedelta(hours=mom.NEWS_HOURS)
        t0, reads = time.monotonic(), 0
        for s in sorted(fresh, key=lambda x: (x not in sole, x)):        # the names news alone holds back first
            cik = self.cik_of(s) if self.cik_of is not None else None
            sec: bool | None = None
            if cik is not None:
                got = self.sec_live.get(cik)
                if got is None or time.monotonic() - got[0] >= MOM_SHADOW_TTL_S:
                    if reads >= MOM_SHADOW_READS or self.late() or time.monotonic() - t0 >= MOM_SHADOW_BUDGET_S:
                        add("news_shadow_skipped")
                        continue
                    reads += 1
                    stop = t0 + MOM_SHADOW_BUDGET_S if self.end is None else min(t0 + MOM_SHADOW_BUDGET_S, self.end)
                    ok, js = self._shadow_read(cik, stop)
                    if not ok:                           # still reading at the budget: the rest are skipped
                        add("news_shadow_skipped")
                        reads = MOM_SHADOW_READS
                        continue
                    got = (time.monotonic(), js) if js is not None else None
                    if got is not None:
                        self.sec_live[cik] = got
                sec = sec_news_recent(got[1], since, until) if got is not None else None
            store = fresh[s]
            if sec is None or store is None:
                add("news_shadow_unknown")
            else:
                add("news_shadow_" + {(True, True): "both", (True, False): "sec_only", (False, True): "store_only",
                                      (False, False): "neither"}[(sec, store)])
            if s in sole and sec:
                add("news_sole_sec")
        return out
