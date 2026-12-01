"""SPEC-0001 pre-market routine: a FORWARD DRY RUN (RTN-01..07). No broker calls; only market data is read.

For each session:
  08:00 ET  tier1        gap scanner on live data up to 08:00 (Tier-1 pool)
  08:30 ET  charts       chart musts at 08:30: EMAs, window vs ATR, triggers, former runner, splits
  09:00 ET  tier2        funnel -> Tier 2 (<= 4) and pre-market structure (flag / flat top / consolidation)
  09:15 ET  tickets      primary stock + staged GG-1 tickets (trigger, stop, 2R target, size from a read-only
                         US$600 virtual account, D31)
  11:31 ET  signals      which setups fired on today's bars 09:30-11:30 (ORB 09:30-09:50, Gap-and-Go 09:30-10:00,
                         patterns 09:50-11:00, micro pullback 09:31-11:30); same causal code as the backtest
Stage files go to var/routine/<date>/ (runtime state, ADR 0002).

Live data is the SIP tape only (DEC-0064 point 9, on the owner's Algo Trader Plus plan, which serves SIP up to now).
Until 2026-11 it was "hybrid" (SIP to the free plan's 15-minute delay, then IEX); the scorecard reports those sessions
apart from the SIP ones and never pools them (D23). Each stage names its feed.
Exits quietly on non-sessions (RTN-07). --replay YYYY-MM-DD runs every stage at once on historical data.

Usage: PYTHONPATH=src .venv/bin/python scripts/premarket_routine.py [--replay 2018-12-20] [--feed sip] (a replay may name another feed)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from wt.core.clock import ET, et, to_utc_iso  # noqa: E402
from wt.core.config import DATA_DIR, ROUTINE_DIR  # noqa: E402
from wt.data.alpaca import AlpacaREST  # noqa: E402
from wt.data.corpactions import SplitFactors  # noqa: E402
from wt.data.edgar import SharesOutstanding  # noqa: E402
from wt.data.universe import ASSETS, load_daily_tail, stock_universe, tail_rows_for  # noqa: E402
from wt.risk.virtual_account import VirtualAccount  # noqa: E402
from wt.scanner.explain import explain, pool_musts  # noqa: E402
from wt.scanner.features import PMCache  # noqa: E402
from wt.scanner import quality  # noqa: E402
from wt.scanner.pool import LIVE_PM_BARS_DIR, LIVE_POOL_DIR, DailyIndex, PoolConfig, build_day, save_day  # noqa: E402
from wt.scanner.ranking import SpecCandidate, funnel  # noqa: E402
from wt.signals.musts import next_half_dollar_above  # noqa: E402
from wt.signals.spec_setups import SETUPS  # noqa: E402
from wt.specs.loader import load_spec  # noqa: E402
from wt.ops import alerts as A  # noqa: E402
from build_pool import SCAN_FAILURES  # noqa: E402

OUT = ROUTINE_DIR
VA_PATH = DATA_DIR / "live" / "virtual_account_gg.json"      # read-only here (D31); never B's account
STAGES = [("08:00", "tier1"), ("08:30", "charts"), ("09:00", "tier2"), ("09:15", "tickets")]


def minus(hhmm: str, minutes: int) -> str:
    t = dt.datetime(2000, 1, 1, *map(int, hhmm.split(":"))) - dt.timedelta(minutes=minutes)
    return t.strftime("%H:%M")


def wait_until(d: dt.date, hhmm: str, replay: bool) -> None:
    if replay:
        return
    while (now := dt.datetime.now(ET)) < et(d, hhmm):
        time.sleep(min(60, (et(d, hhmm) - now).total_seconds()))


def is_session(d: dt.date, client=None) -> bool:
    """Whether d is a US session, asked before the 07:55 wait. The job gives a non-session only 15 minutes
    (wt.ops.jobs.deadline_for), so waiting first turned every market holiday into a timeout alert. If the calendar
    cannot be read, say yes: run() then asks again after the wait, as it always did."""
    try:
        a = client or AlpacaREST(per_minute=30, shared=True)
        cal = a.calendar((d - dt.timedelta(days=10)).isoformat(), d.isoformat())
        return d in set(cal.date)
    except Exception:  # noqa: BLE001 — a calendar fault must not cost a real session
        return True


def spec_cands(pool: pd.DataFrame) -> list[SpecCandidate]:
    return [SpecCandidate(symbol=r.symbol, price=r.price_0925, gap_pct=r.gap_pct, pm_volume=r.pm_volume, rvol_pm=r.rvol_pm,
                          float_shares=None if pd.isna(r.float_shares) else r.float_shares, catalyst_status=r.catalyst_status,
                          catalyst_category=r.catalyst_category, catalyst_score=r.catalyst_score,
                          former_runner=bool(r.former_runner), chart_ok=bool(r.chart_ok),
                          pm_pattern=isinstance(r.pm_pattern, str)) for r in pool.itertuples()]


def funnel_record(pool: pd.DataFrame, spec: dict) -> tuple[dict[str, int], list[dict]]:
    """(counts for the stage's `stats`, one row per kept name: the step it reached and why it went no further).
    A record of the funnel as this stage saw it. It never fails a stage: on any error the stats say so instead."""
    if not len(pool):
        return {}, []
    try:
        e = explain(spec_cands(pool), spec, pool_musts(pool))
        return e.flat(), [{"symbol": r.symbol, "price": r.price, "reached": r.reached, "reasons": list(r.reasons)}
                          for r in e.rows]
    except Exception:  # noqa: BLE001 — a description must never cost the stage its tiers
        return {"explain_error": 1}, []


def scan_note(stats) -> dict:
    """{"scan_failed": why} when the stage's scan had no data to scan (DEC-0024, decision 2), else nothing. A stage
    marked so is not a morning with nothing to trade, and nothing downstream may count it as one."""
    from build_pool import scan_failure
    why = scan_failure(stats)
    return {"scan_failed": why} if why else {}


def page(key: str, title: str, message: str, priority: int) -> None:
    """One alert a day for `key`. An alert that cannot be sent never changes what the dry run writes. The text is
    fixed words plus guarded values (wt.ops.alerts): the topic is public."""
    try:
        from wt.ops.alerts import Alerts
        Alerts().once_per_day(key, title, message, priority)
    except Exception as e:  # noqa: BLE001
        print(f"alert {key}: {e!r}")


LIVE_POOL_AT = "09:25"


def live_pool(d: dt.date, build) -> bool:
    """Gap Hunter's pool of the morning (DEC-0068): the after-close pool's own build (the 09:00 to 09:25 window, on
    the consolidated feed), run at 09:25 and saved to LIVE_POOL_DIR for the stock desk to read at the open. False
    when it could not be built (the caller pages; the desk then takes no entry that session). Never raises."""
    try:
        pool, pmb, stats = build()
        save_day(d, pool, pmb, stats, pool_dir=LIVE_POOL_DIR, pm_dir=LIVE_PM_BARS_DIR)
    except Exception as e:  # noqa: BLE001 — the dry run's own record must still be written
        print(f"{d} {LIVE_POOL_AT} live pool: not built ({e.__class__.__name__})")
        return False
    print(f"{d} {LIVE_POOL_AT} live pool: {len(pool)} names saved for Gap Hunter")
    return True


def sip_through(a) -> str | None:
    t = getattr(a, "sip_through", None)
    return None if t is None else t.tz_convert(ET).strftime("%H:%M")


def write(folder: Path, name: str, body) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(body, indent=1, default=str))


def run(d: dt.date, feed: str, replay: bool) -> Path | None:
    spec = load_spec("SPEC-0001")
    a = AlpacaREST(per_minute=30, shared=True)                     # small budget next to the paper runner (D6)
    cal = a.calendar((d - dt.timedelta(days=60)).isoformat(), d.isoformat())
    sessions = sorted(cal.date)
    if d not in sessions:
        print(f"{d}: not a session; nothing to do")
        return None
    i = sessions.index(d)
    p, prev_sessions = sessions[i - 1], sessions[max(0, i - 25): i]
    universe = stock_universe(pd.read_parquet(ASSETS))            # the shared definition (DEC-0085)
    # Only each symbol's last rows: the whole store peaks near 3 GB. The tail grows with the age of a replayed day,
    # and any lookup it could not answer exactly raises TailWindowExceeded instead of using a shortened history.
    raw, tail = load_daily_tail(tail_rows_for(d, PoolConfig.daily_lookback))
    daily = DailyIndex(raw, tail)
    from build_pool import SplitStore
    splits = SplitStore(a, raw, persist=False, tail=tail)         # read shared caches, never write them
    cache = PMCache(since=prev_sessions[0])                       # the RVOL baselines' sessions only
    shares = SharesOutstanding(split_factors=lambda: splits.sf)   # counts on the session's share basis (DEC-0085)
    asked: set[str] = set()

    def refresh(syms) -> SplitFactors:
        """Fetch these names' split factors through d, each at most once a morning (DEC-0085). With the session date
        a name already in the table is fetched again when its factors may predate a split (build_pool.SplitStore);
        without it (the old call) only names new to the table were, so a split since their last fetch stayed out of
        the gap, the RVOL baselines and the share count. persist=False never moves `fetched_through`, so the memo is
        what keeps the later stages from fetching the same names again."""
        new = sorted(set(syms) - asked)
        asked.update(new)
        return splits.refresh(new, d, split_like=new)
    folder = OUT / str(d)
    pool, pmb, failed = pd.DataFrame(), pd.DataFrame(), {}
    for hhmm, name in STAGES:
        wait_until(d, hhmm, replay)
        cfg = PoolConfig(snapshot=(minus(hhmm, 25), hhmm), feed=feed)
        pool, pmb, stats = build_day(d, p, a, daily, universe, splits.sf, cache, shares, prev_sessions, cfg,
                                     split_refresh=refresh)
        f = funnel(spec_cands(pool), spec) if len(pool) else {"tier1": [], "tier2": [], "primary": None, "dropped": []}
        counts, reached = funnel_record(pool, spec)
        failed = scan_note(stats)
        if failed:
            print(f"{d} {hhmm} {name}: the scan had no data ({failed['scan_failed']})")
        if not replay:                    # a replay describes an old morning; only today's can page
            if failed:
                page("routine:scan-failed", "Dry run: the scan had no data",
                     f"{A.day(d)} {A.hhmm(hhmm)}: {A.word(failed['scan_failed'], SCAN_FAILURES, 'the scan failed')}. "
                     "The stage is marked as failed, not as a quiet morning.", 4)
            elif stats.sip_fallback:
                page("routine:sip-fallback", "Dry run: no consolidated bars", f"{A.day(d)} {A.hhmm(hhmm)}: the scan "
                     "read IEX bars only, so its volumes are one venue's. The stage is recorded as normal.", 3)
        body = {"stage": name, "as_of_et": hhmm, "feed": feed, "sip_through_et": sip_through(a), **failed,
                "quality": quality.codes(vars(stats)),
                "stats": {**vars(stats), **counts}, "tier1": f["tier1"], "reached": reached}
        if name in ("charts", "tier2", "tickets") and len(pool):
            cols = ["symbol", "price_0925", "gap_pct", "trend_ok", "window_ok", "window_room", "atr14", "pm_consolidation",
                    "pm_pattern", "former_runner", "suspect_split", "chart_ok", "catalyst_category", "hist_bars"]
            body["charts"] = pool[pool.symbol.isin([x["symbol"] for x in f["tier1"]])][cols].to_dict(orient="records")
        if name in ("tier2", "tickets"):
            body["tier2"], body["primary"] = f["tier2"], f["primary"]
        if name == "tickets":
            body["tickets"] = tickets(pool, f, spec)
        write(folder, f"{hhmm.replace(':', '')}_{name}", body)
    if not replay:
        wait_until(d, LIVE_POOL_AT, replay)
        if not live_pool(d, lambda: build_day(d, p, a, daily, universe, splits.sf, cache, shares, prev_sessions,
                                              PoolConfig(snapshot=("09:00", LIVE_POOL_AT), feed="sip"),
                                              split_refresh=refresh)):
            page("routine:live-pool", "Gap Hunter: no morning pool",
                 f"The {LIVE_POOL_AT} pool could not be built, so Gap Hunter takes no entry today.", 4)
    wait_until(d, "11:31", replay)
    write(folder, "1131_signals", {**signals(a, d, pool, pmb, f, feed), **failed, "sip_through_et": sip_through(a)})
    return folder


def tickets(pool: pd.DataFrame, f: dict, spec: dict) -> list[dict]:
    """Staged GG-1 tickets for Tier-2 names. The 09:30 bar isn't known yet, so the stop is the pattern low, or
    PMH - $0.20 (the GG-1 cap). No Tier-2 names (or an empty pool, which has no columns at all): no tickets."""
    if not len(pool) or not f["tier2"]:
        return []
    try:
        va = VirtualAccount.load(VA_PATH) if VA_PATH.exists() else VirtualAccount()
    except Exception:  # noqa: BLE001 — a missing or corrupt file means the default US$600 account; never written here
        va = VirtualAccount()
    risk = va.equity * spec["risk"]["per_trade_risk_pct_of_equity"] / 100
    rows, out = pool.set_index("symbol"), []
    for t in f["tier2"]:
        r = rows.loc[t["symbol"]]
        levels = [x for x in (r.pm_pattern_trigger, r.pm_high) if isinstance(x, float) and not math.isnan(x)]
        if not levels:
            continue
        lvl = min(levels)
        trig = round(lvl + 0.01, 2)
        stop = round(r.pm_pattern_stop - 0.01, 2) if lvl == r.pm_pattern_trigger else round(trig - 0.20, 2)
        stop = max(stop, round(trig - 0.20, 2))
        R = round(trig - stop, 4)                                   # price precision; avoids 0.0999999 -> one share short
        qty = int(min(risk / R + 1e-9, va.settled_cash / trig + 1e-9)) if R > 0 else 0
        out.append({"symbol": t["symbol"], "primary": t["primary"], "trigger": trig, "stop": stop, "target_2R": round(trig + 2 * R, 2),
                    "next_half_dollar": next_half_dollar_above(trig), "qty": qty, "risk_usd": round(qty * R, 2),
                    "note": "dry run; valid 09:31-10:00 only if the 09:30 bar trades >= 100k shares and doesn't break the level first"})
    return out


def signals(a: AlpacaREST, d: dt.date, pool: pd.DataFrame, pm_all: pd.DataFrame, f: dict, feed: str) -> dict:
    names = [t["symbol"] for t in f["tier2"]]
    if not names:
        return {"tier2": [], "signals": []}
    b = a.bars(names, "1Min", to_utc_iso(et(d, "09:30")), to_utc_iso(et(d, "11:31")), feed=feed)
    rows = pool.set_index("symbol")
    out = []
    from r3_run import ctx_for

    from wt.signals.bars import et_minutes
    for s in names:
        g = b[b.symbol == s].sort_values("t").reset_index(drop=True) if len(b) else pd.DataFrame()
        if len(g) < 5:
            continue
        pm = pm_all[pm_all.symbol == s].sort_values("t") if len(pm_all) else pd.DataFrame(columns=["t", "o", "h", "l", "c", "v"])
        ctx = ctx_for(rows.loc[s], pm)
        m = et_minutes(g)
        ctx["mp_mask"] = (m >= 571) & (m < 600)                    # Tier-2 names: micro pullbacks 09:31-10:00
        for trial, fn in SETUPS.items():
            if trial in ("REV-1",):
                continue
            try:
                sig = fn(g, ctx)
            except Exception as ex:  # noqa: BLE001 — log and keep going; this is a dry run
                out.append({"symbol": s, "trial": trial, "error": repr(ex)})
                continue
            if sig is not None:
                out.append({"symbol": s, "trial": trial, "signal_time": str(g.t.iloc[sig.bar_index]), "trigger": sig.trigger,
                            "stop": sig.stop, "target": sig.target, "setup": sig.setup})
    return {"tier2": names, "feed": feed, "signals": out}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay")
    ap.add_argument("--feed", default=None)
    args = ap.parse_args()
    if args.replay:
        day, feed, replay = dt.date.fromisoformat(args.replay), args.feed or "sip", True
    else:
        day, feed, replay = dt.datetime.now(ET).date(), args.feed or "sip", False
        if feed != "sip":                     # DEC-0064 point 9: the live routine reads SIP only, no IEX tail
            sys.exit(f"the live routine reads SIP only (DEC-0064 point 9); --feed {feed} is refused")
        if not is_session(day):
            print(f"{day}: not a session; nothing to do")       # RTN-07, before the wait (see is_session)
            sys.exit(0)
        wait_until(day, "07:55", False)
    folder = run(day, feed, replay)
    print("wrote", folder)
