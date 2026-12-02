"""EXP-0061: Gap Hunter v2's scan and entry triggers against the method's 2026 traded names. Counts only.

For each traded row with an entry minute from 07:00 to 09:59 New York time, the session is rebuilt from the
consolidated tape (SIP) and v2's own functions are run on it, unchanged, as of a replay clock:

  a  qualified    wt.scanner.momentum.failures at the entry minute (else every failing code, and the first)
  b  top three    in the scan's candidates at any minute from 07:00 to the entry minute (and, apart, ranked 1-3)
  c  trigger      an m1 or m2 mom_signal "ok" within five minutes of the entry minute
  d  blocker      when not c, the first veto found nearest the entry minute (else the m1 and m2 reasons there)

and per day, how many distinct names v2 listed in its candidates from 07:00 to 09:29 that the trader did not trade.
The approximations are frozen in research/experiments/EXP-0061-gap-hunter-v2-coverage-replay/config.yaml.

Nothing here builds a broker or sends an order. No exit is simulated and no R or P&L is computed. The trades file is
read through a whitelist (KEEP): its result, exit and every other field are never read. Outputs carry counts and codes,
never a symbol, a price or a headline; an error is reported by its class name only (a request error names symbols).

  run     WT_ENV_FILE=<.env> PYTHONPATH=src python scripts/replay_check_v2.py run --trades <file> --out <dir>
            [--days N | --date YYYY-MM-DD] [--data-dir <data>]
  smoke   ... run --live-check YYYY-MM-DD --trades <file> --out <dir>     one recent session, a plumbing check
  summary ... summary --out <dir> [--results <path>]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from wt.core.clock import ET, et, to_utc_iso  # noqa: E402
from wt.live.replay import ReplayClock, ReplayREST, Tape, _utc  # noqa: E402

FROZEN_SHA256 = "a5091e5954e7305675b04c7c9fc2782027c7811486122a070881e07f37a53598"
FROZEN_ROWS = 398
KEEP = ("date", "sym", "entry_et", "first_alert_et", "tape_check")     # the only fields ever read from a trade row
WIN_START, WIN_END, LATE_END = 7 * 60, 9 * 60 + 30, 10 * 60
SCAN_LAST_DEFAULT = WIN_END - 1
SPAN = 5                                    # minutes either side of the entry minute for (c)
SETTLE_S = 5                                # wt.live.runner_s.SETTLE_S: a minute is scanned this long after it opens
CAND_CHANGE = 1.30
CAND_PRICE = (2.0, 20.0)
NEWS_FROM = dt.date(2026, 4, 29)            # Alpaca serves no news item before this day (wt.data.alpaca docstring)
DAILY_COLS = ["symbol", "date", "o", "h", "l", "c", "v"]


# ---- the trades: a whitelist at load -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Row:
    day: dt.date | None
    sym: str
    minute: int | None
    source: str                              # entry | alert | none
    tape: str                                # the tape_check code (its first word), or "none"


def hhmm(s: Any) -> int | None:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", s) if isinstance(s, str) else None
    return int(m[1]) * 60 + int(m[2]) if m else None


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_trades(path: Path) -> list[Row]:
    """One Row per line. Only the KEEP fields are touched; the parsed object is dropped at once."""
    out = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        kept = {k: raw.get(k) for k in KEEP}
        del raw
        try:
            day = dt.date.fromisoformat(str(kept["date"])[:10]) if kept["date"] else None
        except ValueError:
            day = None
        e, a = hhmm(kept["entry_et"]), hhmm(kept["first_alert_et"])
        minute, source = (e, "entry") if e is not None else ((a, "alert") if a is not None else (None, "none"))
        tape = str(kept["tape_check"]).split()[0] if kept["tape_check"] else "none"
        out.append(Row(day, str(kept["sym"] or "").upper().strip(), minute, source, tape))
    return out


def window(r: Row) -> str:
    if r.day is None:
        return "no_date"
    if r.minute is None:
        return "no_time"
    if WIN_START <= r.minute < WIN_END:
        return "in"
    if WIN_END <= r.minute < LATE_END:
        return "late"
    return "out"


# ---- the v2 adapter: the only place v2's rules are called ----------------------------------------------------------
# DEC-0088 (concurrent) amends momentum and setups_live. When their signatures change, this block is what changes.
class V2:
    @staticmethod
    def scanner(rest: Any, day: dt.date, sessions: list[dt.date], universe: list[str], clock: Any,
                shares_asof: Any, cik_of: Any, sec: Any, names: dict[str, Any] | None = None) -> Any:
        from wt.live.scan_s import MomScanner
        return MomScanner(rest, day, sessions, universe, clock, shares_asof=shares_asof, cik_of=cik_of, sec=sec,
                          names=dict(names or {}))

    @staticmethod
    def minute(scanner: Any, now: dt.datetime) -> tuple[Any, dict[str, Any]]:
        """(the scan, every reading it ranked, by symbol). The readings are taken as the scanner hands them to
        momentum.scan, which is wrapped for the call and restored after it."""
        from wt.scanner import momentum as mom
        seen: list[Any] = []
        orig = mom.scan

        def capture(readings: Iterable[Any], *a: Any, **k: Any) -> Any:
            rs = list(readings)
            seen.extend(rs)
            return orig(rs, *a, **k)
        mom.scan = capture  # type: ignore[assignment]
        try:
            res, _ = scanner.minute(now)
        finally:
            mom.scan = orig  # type: ignore[assignment]
        return res, {r.symbol: r for r in seen}

    @staticmethod
    def failures(reading: Any) -> list[str]:
        from wt.scanner import momentum as mom
        return list(mom.failures(reading))

    @staticmethod
    def codes() -> tuple[str, ...]:
        from wt.live import setups_live as sl
        return tuple(sl.MOM_CODES)

    @staticmethod
    def signal(code: str, bars: pd.DataFrame, price: float | None, now_min_s: tuple[int, int],
               daily: Any = None) -> Any:
        from wt.live import setups_live as sl
        return sl.mom_signal(code, bars, price, now_min_s, daily=daily)

    @staticmethod
    def daily(daily_bars: pd.DataFrame | None, day: dt.date) -> Any:
        """DEC-0088 rule a's daily reading, as the live scanner builds it (scan_s.daily_room) from the tape's daily
        bars before `day`. They are the recorded raw bars: no split adjustment (an approximation on a split name)."""
        from wt.live import scan_s
        return scan_s.daily_room(daily_bars, day)

    @staticmethod
    def prefilter_code(snap: Any, day: dt.date, prev: dt.date) -> str:
        """Why the minute reader's prefilter left a name out (it journals nothing for these)."""
        from wt.live import scan_s
        s = scan_s.parse_mom_snapshot(snap, day, prev)
        if s is None:
            return "prefilter_no_print"
        if not scan_s.MOM_PRICE_PREFILTER[0] <= s.last <= scan_s.MOM_PRICE_PREFILTER[1]:
            return "prefilter_price"
        if s.last / s.prev_close_raw - 1 < scan_s.MOM_CHANGE_PREFILTER - 1e-9:
            return "prefilter_change"
        return "prefilter_other"


# ---- the replay data -----------------------------------------------------------------------------------------------
@dataclass
class DayTape(Tape):
    """A Tape whose quotes are the as-of quotes fetched for exact scan minutes: a minute without one has none."""
    asof: dict[tuple[str, int], tuple[float, float, pd.Timestamp]] = field(default_factory=dict)
    day: dt.date | None = None

    def quote_at(self, symbol: str, now: Any) -> tuple[float, float, pd.Timestamp] | None:
        return self.asof.get((symbol, minute_of(now)))


def minute_of(now: Any) -> int:
    x = pd.Timestamp(now).tz_convert(ET)
    return int(x.hour * 60 + x.minute)


class HistREST(ReplayREST):
    """ReplayREST for one historical day. Windows that end by the day's midnight (the scanner's day context: daily
    bars raw and split, prior sessions' minutes) go to the real client, memoized; they are closed history, so nothing
    leaks. Today's minutes, snapshots, quotes and news are the tape's, as of the clock. The previous session's daily
    bar in a snapshot is the recorded raw one, not a sum of minutes."""

    def __init__(self, clock: ReplayClock, tape: DayTape, sessions: Mapping[dt.date, tuple[str, str]], real: Any,
                 day: dt.date, memo: dict[Any, pd.DataFrame]) -> None:
        super().__init__(clock, tape, sessions)
        self.real, self.day, self.memo = real, day, memo
        self.day_start = _utc(et(day, "00:00"))

    def bars(self, symbols: list[str] | str, tf: str, start: Any, end: Any, feed: str | None = None,
             adjustment: str = "raw") -> pd.DataFrame:
        if _utc(end) <= self.day_start:
            syms = [symbols] if isinstance(symbols, str) else list(symbols)
            key = (tuple(syms), tf, str(start), str(end), feed, adjustment)
            if key not in self.memo:
                self.memo[key] = self.real.bars(syms, tf, start, end, feed=feed or "sip", adjustment=adjustment)
            return self.memo[key].copy()
        return super().bars(symbols, tf, start, end, feed=feed, adjustment=adjustment)

    def _session_bar(self, sym: str, day: dt.date) -> dict[str, Any] | None:
        d = self.tape.daily.get(sym)
        if d is None or not len(d):
            return None
        want = _utc(dt.datetime.combine(day, dt.time(0), tzinfo=ET))
        r = d[d.t == want]
        if not len(r):
            return None
        x = r.iloc[-1]
        return {"t": want.isoformat(), "o": float(x.o), "h": float(x.h), "l": float(x.l), "c": float(x.c),
                "v": float(x.v)}


class Counted:
    """Wraps the real market-data client and counts its requests (AlpacaREST.get is what every read goes through)."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.n = inner, 0
        orig = inner.get

        def get(url: str, params: dict[str, Any] | None = None, tries: int = 8) -> Any:
            self.n += 1
            return orig(url, params, tries)
        inner.get = get

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def memo_sec(counter: Counter[str], fetch: Callable[[int], Any] | None = None) -> Callable[[int], Any]:
    """The scanner's SEC reader, one read per CIK per run (the SEC asks for at most ten requests a second)."""
    cache: dict[int, Any] = {}

    def sec(cik: int) -> Any:
        if cik not in cache:
            f = fetch
            if f is None:
                from wt.live.scan_s import sec_get
                f = sec_get
            time.sleep(0.12)
            cache[cik] = f(cik)
            counter["sec_requests"] += 1
        return cache[cik]
    return sec


def daily_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Daily bars with their New York session date."""
    if not len(raw):
        return pd.DataFrame(columns=DAILY_COLS)
    d = raw.assign(date=pd.to_datetime(raw.t, utc=True).dt.tz_convert(ET).dt.date)
    return d[DAILY_COLS].reset_index(drop=True)


def candidates_from(daily: pd.DataFrame, hourly: pd.DataFrame, day: dt.date, prev: dt.date) -> tuple[set[str], set[str]]:
    """(rule a, rule b) of config.yaml `approximations.candidate_set`, before the trader's own names are added.
    A name can be listed only if at some minute its last trade is $2-20 and +30% on the previous raw close, so the
    previous close is at most $20 / 1.30 and the day reached both $2 and 1.30x that close with a low of at most $20."""
    pc = daily[daily.date == prev].groupby("symbol").c.last()
    pc = pc[(pc > 0) & (pc <= CAND_PRICE[1] / CAND_CHANGE + 1e-9)]
    today = daily[daily.date == day].groupby("symbol").agg(h=("h", "max"), l=("l", "min"))
    a = today.join(pc, how="inner")
    rule_a = set(a[(a.h >= CAND_CHANGE * a.c - 1e-9) & (a.h >= CAND_PRICE[0]) & (a.l <= CAND_PRICE[1])].index)
    rule_b: set[str] = set()
    if len(hourly):
        hb = hourly.groupby("symbol").agg(h=("h", "max"), l=("l", "min")).join(pc, how="inner")
        rule_b = set(hb[(hb.h >= CAND_CHANGE * hb.c - 1e-9) & (hb.h >= CAND_PRICE[0]) & (hb.l <= CAND_PRICE[1])].index)
    return rule_a, rule_b


# ---- one day ------------------------------------------------------------------------------------------------------
@dataclass
class DayInputs:
    day: dt.date
    sessions: dict[dt.date, tuple[str, str]]     # the market calendar around the day
    daily: pd.DataFrame                           # raw daily bars of the universe (DAILY_COLS)
    rows: list[Row]                               # the trader's rows on this day (all windows)
    shares_asof: Any = None
    cik_of: Any = None
    float_table: bool = False


def scan_end(rows: list[Row]) -> int:
    ev = [r.minute for r in rows if window(r) in ("in", "late") and r.minute is not None]
    return max(SCAN_LAST_DEFAULT, min(LATE_END - 1, max((m + SPAN for m in ev), default=0)))


def asof_quote(real: Any, sym: str, day: dt.date, now: dt.datetime) -> tuple[float, float, pd.Timestamp] | None:
    from wt.data.alpaca import DATA
    j = real.get(f"{DATA}/v2/stocks/quotes", {"symbols": sym, "start": to_utc_iso(et(day, "04:00")),
                                              "end": to_utc_iso(now), "limit": 1, "sort": "desc", "feed": "sip"})
    q = ((j or {}).get("quotes") or {}).get(sym) or []
    if q and q[0].get("bp") and q[0].get("ap"):
        return float(q[0]["bp"]), float(q[0]["ap"]), pd.Timestamp(q[0]["t"])
    return None


def scan_time(day: dt.date, m: int) -> dt.datetime:
    return et(day, f"{m // 60:02d}:{m % 60:02d}") + dt.timedelta(seconds=SETTLE_S)


def run_day(real: Any, inp: DayInputs, sec: Callable[[int], Any], tally: Counter[str]) -> dict[str, Any]:
    """Every count of one day, with no symbol in it."""
    day, sessions = inp.day, inp.sessions
    ordered = sorted(sessions)
    prev = max(d for d in ordered if d < day)
    prior = [d for d in ordered if d < day]
    traded = {r.sym for r in inp.rows if r.sym}
    # one measure per registered event key (date, symbol, minute); the first row's source and tape code are kept
    first_of: dict[tuple[str, int], tuple[str, str]] = {}
    for r in sorted((r for r in inp.rows if window(r) in ("in", "late") and r.sym and r.minute is not None),
                    key=lambda r: (r.minute, r.sym, r.source, r.tape)):
        first_of.setdefault((r.sym, int(r.minute)), (r.source, r.tape))  # type: ignore[arg-type]
    evalrows = sorted(((s, m, src, tp) for (s, m), (src, tp) in first_of.items()), key=lambda x: (x[1], x[0]))
    dupes = sum(1 for r in inp.rows if window(r) in ("in", "late")) - len(evalrows)

    # the candidate set: rule a from daily bars, rule b from 04:00-10:00 hourly bars, plus the trader's names
    pc = inp.daily[(inp.daily.date == prev) & (inp.daily.c > 0) & (inp.daily.c <= CAND_PRICE[1] / CAND_CHANGE + 1e-9)]
    hourly_syms = sorted(set(pc.symbol))
    hourly = real.bars(hourly_syms, "1Hour", to_utc_iso(et(day, "04:00")), to_utc_iso(et(day, "10:00")),
                       feed="sip", adjustment="raw") if hourly_syms else pd.DataFrame()
    rule_a, rule_b = candidates_from(inp.daily, hourly, day, prev)
    cand = sorted(rule_a | rule_b | traded)
    minutes = real.bars(cand, "1Min", to_utc_iso(et(day, "04:00")), to_utc_iso(et(day, "10:05")), feed="sip",
                        adjustment="raw") if cand else pd.DataFrame(columns=["symbol", "t", "o", "h", "l", "c", "v"])
    bars = {str(s): g[["t", "o", "h", "l", "c", "v"]].reset_index(drop=True) for s, g in minutes.groupby("symbol")} \
        if len(minutes) else {}
    dly = inp.daily[inp.daily.symbol.isin(cand) & (inp.daily.date < day)]
    daily = {str(s): g.assign(t=[_utc(dt.datetime.combine(d, dt.time(0), tzinfo=ET)) for d in g.date])
             [["t", "o", "h", "l", "c", "v"]].reset_index(drop=True) for s, g in dly.groupby("symbol")}
    news_raw = real.news(cand, to_utc_iso(et(prev, "16:00")), to_utc_iso(et(day, "10:00"))) if cand else []
    news = [{"created_at": n["created_at"], "symbols": list(n.get("symbols") or []), "headline": n.get("headline")}
            for n in news_raw if n.get("created_at")]
    tape = DayTape(bars=bars, daily=daily, news=news, day=day)

    last_min = scan_end(inp.rows)
    memo: dict[Any, pd.DataFrame] = {}

    def one_pass(names: dict[str, Any] | None) -> tuple[Any, dict[int, tuple[Any, dict[str, Any]]], Counter[str]]:
        clock = ReplayClock(scan_time(day, WIN_START))
        rest = HistREST(clock, tape, sessions, real, day, memo)
        sc = V2.scanner(rest, day, prior, cand, clock.now, inp.shares_asof, inp.cik_of, sec, names)
        out: dict[int, tuple[Any, dict[str, Any]]] = {}
        errs: Counter[str] = Counter()
        for m in range(WIN_START, last_min + 1):
            clock.t = scan_time(day, m)
            try:
                out[m] = V2.minute(sc, clock.t)
            except Exception as e:  # noqa: BLE001 — a failed scan has no candidate that minute, as live
                errs[e.__class__.__name__] += 1
        return sc, out, errs

    # pass 1: no quotes. The name-minutes a quote can change, and the traded names at their minutes, get one.
    sc1, scans1, _ = one_pass(None)
    want: set[tuple[str, int]] = set()
    for m, (_, readings) in scans1.items():
        for s, r in readings.items():
            if V2.failures(r) == ["spread_unknown"]:
                want.add((s, m))
    for s, m, _, _ in evalrows:
        if m in scans1 and s in scans1[m][1]:
            want.add((s, m))
    for s, m in sorted(want, key=lambda x: (x[1], x[0])):
        q = asof_quote(real, s, day, scan_time(day, m))
        tally["quote_requests"] += 1
        if q is not None:
            tape.asof[(s, m)] = q
    # pass 2: the same day with those quotes; the day context read in pass 1 is reused, not read again
    sc, scans, errs = one_pass(sc1.names)

    cands_at = {m: [c.symbol for c in res.candidates] for m, (res, _) in scans.items()}
    top3_at = {m: [r.symbol for r in res.qualifying[:3]] for m, (res, _) in scans.items()}
    listed = {s for m, ss in cands_at.items() if m < WIN_END for s in ss}
    notes: Counter[str] = Counter()
    failed: Counter[str] = Counter()
    for res, _ in scans.values():
        notes.update(res.notes)
        failed.update(res.failed)

    rows_out = []
    for sym, m, source, tapec in evalrows:
        rows_out.append(row_measures(sym, m, source, tapec, day, prev, tape, scans, cands_at, top3_at, sessions))
    pre_news = day < NEWS_FROM
    return {
        "day": day.isoformat(), "news_era": "before" if pre_news else "from", "float_table": inp.float_table,
        "candidate_set": {"rule_a": len(rule_a), "rule_b": len(rule_b), "only_b": len(rule_b - rule_a),
                          "union": len(rule_a | rule_b), "traded_added": len(traded - (rule_a | rule_b)),
                          "with_bars": len(bars)},
        "news_items": len(news), "minutes_scanned": len(scans), "scan_errors": dict(sorted(errs.items())),
        "minutes_with_qualifying": sum(1 for res, _ in scans.values() if res.qualifying),
        "minutes_with_candidates": sum(1 for res, _ in scans.values() if res.candidates),
        "distinct_listed_in_window": len(listed), "distinct_listed_not_traded": len(listed - traded),
        "failed": dict(sorted(failed.items())), "notes": dict(sorted(notes.items())),
        "quotes_fetched": len(tape.asof), "rows": rows_out, "repeated_rows": dupes,
        "context_names": len(sc.names),
    }


def row_measures(sym: str, m: int, source: str, tapec: str, day: dt.date, prev: dt.date, tape: DayTape,
                 scans: Mapping[int, tuple[Any, dict[str, Any]]], cands_at: Mapping[int, list[str]],
                 top3_at: Mapping[int, list[str]], sessions: Mapping[dt.date, tuple[str, str]]) -> dict[str, Any]:
    out: dict[str, Any] = {"window": "in" if m < WIN_END else "late", "source": source, "tape": tapec}
    # (a) qualified at the entry minute
    got = scans.get(m)
    if got is None:
        out.update(a=False, a_first="scan_failed", a_codes=["scan_failed"], float_unknown=None)
    else:
        reading = got[1].get(sym)
        if reading is None:
            clock = ReplayClock(scan_time(day, m))      # the snapshot the scan read, served from the tape alone
            snap = HistREST(clock, tape, sessions, None, day, {})._snapshot(sym, clock.t)
            code = V2.prefilter_code(snap, day, prev)
            out.update(a=False, a_first=code, a_codes=[code], float_unknown=None)
        else:
            f = V2.failures(reading)
            out.update(a=not f, a_first=f[0] if f else None, a_codes=f, float_unknown=reading.float_shares is None)
    # (b) listed at or before the entry minute
    out["b"] = any(sym in cands_at.get(t, []) for t in range(WIN_START, m + 1))
    out["b_rank3"] = any(sym in top3_at.get(t, []) for t in range(WIN_START, m + 1))
    # (c) a live trigger within SPAN minutes; (d) what blocked it
    whys: dict[int, dict[str, str]] = {}
    ok_at: list[int] = []
    for t in range(max(WIN_START, m - SPAN), min(LATE_END - 1, m + SPAN) + 1):
        whys[t] = {}
        for code in V2.codes():
            why = trigger_why(code, sym, t, day, tape)
            whys[t][code] = why
            if why == "ok":
                ok_at.append(t)
    out["c"] = bool(ok_at)
    out["c_and_b"] = any(sym in cands_at.get(t, []) for t in ok_at)
    out["d"] = None
    if not ok_at:
        order = sorted(whys, key=lambda t: (abs(t - m), t > m))
        veto = next((w for t in order for w in whys[t].values() if w.startswith("veto_")), None)
        out["d"] = veto
    at = whys.get(m, {})
    out["m_at"] = {k: at.get(k) for k in V2.codes()}
    return out


def trigger_why(code: str, sym: str, t: int, day: dt.date, tape: DayTape) -> str:
    """mom_signal's answer at minute t on bars closed through t-1; the price is the trigger when bar t reached it
    (or bar t's open when it opened above), else bar t-1's close (config.yaml `approximations.trigger_price`)."""
    now = et(day, f"{t // 60:02d}:{t % 60:02d}")
    b = tape.closed_bars(sym, et(day, "04:00"), now)
    if not len(b):
        return "no_bars"
    daily = V2.daily(tape.daily.get(sym), day)
    first = V2.signal(code, b, None, (t, SETTLE_S), daily)
    if first.why != "no_price" or first.trigger is None:
        return str(first.why)
    full = tape.bars.get(sym)
    cur = full[full.t == _utc(now)] if full is not None and len(full) else None
    if cur is not None and len(cur) and float(cur.h.iloc[0]) >= first.trigger - 1e-9:
        price = max(float(first.trigger), float(cur.o.iloc[0]))
    else:
        price = float(b.c.iloc[-1])
    return str(V2.signal(code, b, price, (t, SETTLE_S), daily).why)


# ---- the summary ---------------------------------------------------------------------------------------------------
def summarize(days: list[dict[str, Any]], excluded: Mapping[str, int] | None = None) -> dict[str, Any]:
    def block(rows: list[dict[str, Any]]) -> dict[str, Any]:
        return {"rows": len(rows),
                "a_qualified": sum(r["a"] for r in rows),
                "b_top3": sum(r["b"] for r in rows),
                "b_rank3_among_qualifying": sum(r["b_rank3"] for r in rows),
                "c_trigger": sum(r["c"] for r in rows),
                "c_and_b": sum(r["c_and_b"] for r in rows),
                "a_first": dict(Counter(str(r["a_first"]) for r in rows if not r["a"]).most_common()),
                "a_codes": dict(Counter(c for r in rows for c in r["a_codes"]).most_common()),
                "a_float_unknown": sum(1 for r in rows if r.get("float_unknown")),
                "d_veto": dict(Counter(str(r["d"]) for r in rows if not r["c"]).most_common()),
                "m_at_entry": {k: dict(Counter(str(r["m_at"].get(k)) for r in rows).most_common())
                               for k in sorted({k for r in rows for k in r["m_at"]})}}
    rows = [dict(r, news_era=d["news_era"]) for d in days for r in d["rows"]]
    out: dict[str, Any] = {"days": len(days), "excluded": dict(excluded or {})}
    for w in ("in", "late"):
        sel = [r for r in rows if r["window"] == w]
        out[w] = block(sel)
        out[w]["by_source"] = {s: block([r for r in sel if r["source"] == s]) for s in sorted({r["source"] for r in sel})}
        out[w]["by_tape"] = {s: block([r for r in sel if r["tape"] == s])["rows"] for s in sorted({r["tape"] for r in sel})}
        out[w]["by_news_era"] = {s: block([r for r in sel if r["news_era"] == s]) for s in ("before", "from")}
    nl = [d["distinct_listed_not_traded"] for d in days]
    out["per_day"] = {"distinct_listed_not_traded_total": sum(nl),
                      "distinct_listed_not_traded_by_day": dict(Counter(nl).most_common()),
                      "days_float_table": sum(1 for d in days if d["float_table"]),
                      "minutes_scanned": sum(d["minutes_scanned"] for d in days),
                      "minutes_with_candidates": sum(d["minutes_with_candidates"] for d in days),
                      "scan_errors": dict(sum((Counter(d["scan_errors"]) for d in days), Counter())),
                      "candidate_set_only_b": sum(d["candidate_set"]["only_b"] for d in days),
                      "candidate_set_union": sum(d["candidate_set"]["union"] for d in days),
                      "repeated_rows": sum(d["repeated_rows"] for d in days),
                      "notes": dict(sum((Counter(d["notes"]) for d in days), Counter()))}
    return out


# ---- the run ------------------------------------------------------------------------------------------------------
def point_data(data_dir: Path) -> None:
    """Read the shares tables and the asset list from `data_dir` (read only)."""
    from wt.data import edgar, universe
    edgar.OUT = data_dir / "edgar" / "shares_outstanding.parquet"
    edgar.MAP = data_dir / "edgar" / "ticker_cik.parquet"
    universe.ASSETS = data_dir / "daily" / "assets.parquet"


def float_readers(data_dir: Path) -> tuple[Any, Any, bool]:
    point_data(data_dir)
    try:
        from wt.live.runner_s import mom_inputs
        _, shares_asof, cik_of = mom_inputs()
    except Exception as e:  # noqa: BLE001 — no table: unknown floats
        print(f"float tables unreadable ({e.__class__.__name__}): floats unknown, offerings unread", flush=True)
        return None, None, False
    return shares_asof, cik_of, shares_asof is not None


def universe_daily(real: Any, first: dt.date, last: dt.date, out: Path, keep: set[str]) -> pd.DataFrame:
    """Raw daily bars of the universe from 10 days before `first` to `last`, cached in `out` for a resumed run. Only
    the rows a candidate can need are kept (a low of at most $20: the previous close of a name that can be listed is
    under $20 / 1.30, and its day touched $20 or less), and every row of the trader's names `keep`."""
    f = out / f"daily_{first}_{last}.parquet"
    if f.exists():
        return pd.read_parquet(f)
    from wt.data.universe import stock_universe
    assets = pd.DataFrame(list(real.assets("active")) + list(real.assets("inactive")))
    syms = sorted(stock_universe(assets))
    print(f"universe: {len(syms)} names in the asset list", flush=True)
    raw = real.bars(syms, "1Day", to_utc_iso(et(first - dt.timedelta(days=10), "00:00")),
                    to_utc_iso(et(last, "23:59")), feed="sip", adjustment="raw")
    d = daily_frame(raw)
    d = d[(d.l <= CAND_PRICE[1]) | d.symbol.isin(keep)].reset_index(drop=True)
    for c in ("o", "h", "l", "c", "v"):
        d[c] = d[c].astype("float64")
    d.to_parquet(f)
    return d


def purge_cache(out: Path) -> None:
    """Delete the scratch cache: the per-day count files and the universe's daily bars (symbols and prices)."""
    for f in list(out.glob("daily_*.parquet")) + list((out / "days").glob("*.json")) + [out / "excluded.json"]:
        f.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--trades", type=Path)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--data-dir", type=Path, default=None)
    r.add_argument("--days", type=int, default=None)
    r.add_argument("--date", default=None)
    r.add_argument("--live-check", default=None, metavar="DATE")
    r.add_argument("--per-minute", type=int, default=900)
    r.add_argument("--shard", default=None, help="k/n: run the k-th of n contiguous slices of the days (0-based)")
    r.add_argument("--any-input", action="store_true", help="accept a trades file other than the frozen one")
    s = sub.add_parser("summary")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--results", type=Path, default=None)
    args = ap.parse_args(argv)

    if args.cmd == "summary":
        days = [json.loads(p.read_text()) for p in sorted((args.out / "days").glob("*.json"))]
        ex = json.loads((args.out / "excluded.json").read_text()) if (args.out / "excluded.json").exists() else {}
        res = summarize(days, ex)
        text = json.dumps(res, indent=1, sort_keys=True)
        if args.results:
            args.results.write_text(text + "\n")
            purge_cache(args.out)   # the registered cache contract: deleted once results.json is written
        print(text)
        return 0

    if args.per_minute > 1000:
        raise SystemExit("at most 1,000 requests a minute (config.yaml rate_limit)")
    rows: list[Row] = []
    if args.trades is not None:
        sha = file_sha(args.trades)
        rows = load_trades(args.trades)
        frozen = sha == FROZEN_SHA256 and len(rows) == FROZEN_ROWS
        print(f"trades: {len(rows)} rows, sha256 {'is' if frozen else 'is NOT'} the frozen one", flush=True)
        if not frozen and not args.any_input:
            raise SystemExit("the trades file is not the frozen input (pass --any-input for a test file)")
    elif not args.live_check:
        raise SystemExit("--trades is required except with --live-check")

    from wt.core.config import DATA_DIR
    from wt.data.alpaca import AlpacaREST
    data_dir = args.data_dir or DATA_DIR
    shards = int(args.shard.split("/")[1]) if args.shard else 1
    # the 1,000-a-minute cap is the run's, not each process's: n shards side by side share it
    real = Counted(AlpacaREST(per_minute=max(1, args.per_minute // shards)))
    tally: Counter[str] = Counter()
    sec = memo_sec(tally)
    shares_asof, cik_of, has_float = float_readers(data_dir)
    print(f"float table: {'present' if has_float else 'absent: every float unknown'}", flush=True)

    excluded = Counter(window(x) for x in rows if window(x) in ("no_date", "no_time", "out"))
    by_day: dict[dt.date, list[Row]] = {}
    for x in rows:
        if x.day is not None:
            by_day.setdefault(x.day, []).append(x)
    if args.live_check:
        todo = [dt.date.fromisoformat(args.live_check)]
        out = args.out / "smoke"
    elif args.date:
        todo = [dt.date.fromisoformat(args.date)]
        out = args.out
    else:
        todo = sorted(d for d, rs in by_day.items() if any(window(x) in ("in", "late") for x in rs))
        out = args.out
    (out / "days").mkdir(parents=True, exist_ok=True)
    cal = real.calendar((min(todo) - dt.timedelta(days=70)).isoformat(), (max(todo) + dt.timedelta(days=5)).isoformat())
    sessions = {x.date: (str(x.open)[:5], str(x.close)[:5]) for x in cal.itertuples()}
    not_session = [d for d in todo if d not in sessions]
    excluded["not_a_session"] += sum(1 for d in not_session for x in by_day.get(d, []) if window(x) in ("in", "late"))
    todo = [d for d in todo if d in sessions]
    if args.shard:
        # sliced before the cache is consulted, so a shard keeps its own days on a resume
        k, n = (int(v) for v in args.shard.split("/"))
        size = -(-len(todo) // n)
        todo = todo[k * size:(k + 1) * size]                      # contiguous: each shard reads only its own range
    todo = [d for d in todo if not (out / "days" / f"{d}.json").exists()]
    if args.days is not None:
        todo = todo[:args.days]
    (out / "excluded.json").write_text(json.dumps(dict(excluded), sort_keys=True))
    if not todo:
        print("nothing to do (every day is cached)", flush=True)
        return 0
    first_prev = max(d for d in sessions if d < min(todo))
    daily = universe_daily(real, first_prev, max(todo), out, {x.sym for x in rows if x.sym})
    t0 = time.monotonic()
    for d in todo:
        t1, n1 = time.monotonic(), real.n
        inp = DayInputs(d, sessions, daily, by_day.get(d, []), shares_asof, cik_of, has_float)
        try:
            res = run_day(real, inp, sec, tally)
        except Exception as e:  # noqa: BLE001 — a day that cannot be rebuilt is reported by its error class only
            print(f"{d}: failed ({e.__class__.__name__})", flush=True)
            continue
        res["requests"], res["seconds"] = real.n - n1, round(time.monotonic() - t1, 1)
        (out / "days" / f"{d}.json").write_text(json.dumps(res, sort_keys=True))
        ev = res["rows"]
        print(f"{d}: {res['seconds']}s, {res['requests']} requests, candidate set {res['candidate_set']['union']} "
              f"(+{res['candidate_set']['traded_added']} traded), rows {len(ev)}, qualified {sum(r['a'] for r in ev)}, "
              f"top3 {sum(r['b'] for r in ev)}, trigger {sum(r['c'] for r in ev)}, "
              f"listed not traded {res['distinct_listed_not_traded']}", flush=True)
    print(f"done: {len(todo)} day(s), {real.n} market-data requests, {tally['sec_requests']} SEC requests, "
          f"{tally['quote_requests']} quote requests, {round(time.monotonic() - t0, 1)}s", flush=True)
    if args.live_check:
        days = [json.loads(p.read_text()) for p in sorted((out / "days").glob("*.json"))]
        print(json.dumps(summarize(days, excluded={}), indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    if "WT_ENV_FILE" not in os.environ:
        print("note: WT_ENV_FILE is not set; keys are read from this checkout's .env", file=sys.stderr)
    raise SystemExit(main())
