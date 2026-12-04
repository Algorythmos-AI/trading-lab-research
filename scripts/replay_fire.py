"""EXP-0063 part 1: how often Gap Hunter would enter, under a trial's rules (V2 or V3), over the whole market. Counts only.

For each session the minute scan is rebuilt from the consolidated tape (SIP) with `scripts/replay_check_v2.py`'s
replay plumbing, run with the rules of `--rules`, from 07:00 to 09:59 New York time. At each minute the desk's entry
decision is simulated on the scan's candidates, in rank order:

  * the entry is m1 or m2 (`setups_live.mom_signals`, with the trial's rules) on the bars closed before the minute;
    it fires when the minute's bar reaches its trigger (the price is then the trigger, or the bar's open above it);
  * the day's window and entry cap (`MomDay.day_block`, the realised P&L read as 0: never green) and two entries a
    name; as EXP-0063 registers, a repeat trigger in one name within REPEAT_MIN minutes of its last counted entry
    counts once, and the one-position limit and the day stop are not simulated (there are no exits);
  * the size: `mom_shares` on a US$600 book at the candidate's size factor and the hard caps, on the trigger as the
    ask; zero shares is no entry (`size_zero`).

No exit is simulated and no R or P&L is computed. Outputs carry counts and codes, never a symbol, a price or a
headline. Approximations are those of EXP-0061's config.yaml, plus "never green".

  run      WT_ENV_FILE=<.env> PYTHONPATH=src python scripts/replay_fire.py run --rules v3 --out <dir>
             [--sessions 40] [--end YYYY-MM-DD] [--data-dir <data>] [--shard k/n] [--per-minute 900]
  summary  ... summary --out <dir> [--results <path>]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_check_v2 as rc  # noqa: E402

from wt.core.clock import et, to_utc_iso  # noqa: E402
from wt.live.replay import ReplayClock, _utc  # noqa: E402

REPEAT_MIN = 5                    # EXP-0063: repeat triggers in one name within 5 minutes count once
BOOK = 600.0                      # the virtual book (US$)
MAX_QTY, MAX_NOTIONAL = 600, 700.0
FIRST, LAST = 7 * 60, 10 * 60 - 1


def rules_named(name: str) -> Any:
    from wt.scanner import momentum as mom
    return {"v2": mom.V2, "v3": mom.V3, "v3b": mom.V3B}[name]


def candidate_set(daily: pd.DataFrame, hourly: pd.DataFrame, day: dt.date, prev: dt.date, rules: Any) -> set[str]:
    """EXP-0061's candidate set (rule a: the day's high, rule b: 04:00-10:00 hourly highs) at the rules' price and
    change: a name can be listed only if its last trade is in the price range and up the minimum change."""
    lo, hi = rules.price
    k = 1 + rules.change_min
    pc = daily[daily.date == prev].groupby("symbol").c.last()
    pc = pc[(pc > 0) & (pc <= hi / k + 1e-9)]
    out: set[str] = set()
    for frame in (daily[daily.date == day], hourly):
        if not len(frame):
            continue
        a = frame.groupby("symbol").agg(h=("h", "max"), l=("l", "min")).join(pc, how="inner")
        out |= set(a[(a.h >= k * a.c - 1e-9) & (a.h >= lo) & (a.l <= hi)].index)
    return out


def fire(code_sigs: dict[str, Any]) -> Any:
    from wt.live import setups_live as sl
    return sl.mom_choose(code_sigs)


def signals_at(sym: str, t: int, day: dt.date, tape: rc.DayTape, rules: Any) -> tuple[dict[str, Any], str]:
    """The entries' answers at minute t (bars closed through t-1, the price from bar t: EXP-0061's trigger_price),
    and the first reason when none is ok."""
    from wt.live import scan_s
    from wt.live import setups_live as sl
    now = et(day, f"{t // 60:02d}:{t % 60:02d}")
    b = tape.closed_bars(sym, et(day, "04:00"), now)
    if not len(b):
        return {}, "no_bars"
    daily = scan_s.daily_room(tape.daily.get(sym), day)
    first = sl.mom_signals(b, None, (t, rc.SETTLE_S), daily=daily, rules=rules)
    full = tape.bars.get(sym)
    cur = full[full.t == _utc(now)] if full is not None and len(full) else None
    out: dict[str, Any] = {}
    for code, s in first.items():
        if s.why != "no_price" or s.trigger is None:
            out[code] = s
            continue
        if cur is not None and len(cur) and float(cur.h.iloc[0]) >= s.trigger - 1e-9:
            price = max(float(s.trigger), float(cur.o.iloc[0]))
        else:
            price = float(b.c.iloc[-1])
        out[code] = sl.mom_signal(code, b, price, (t, rc.SETTLE_S), daily=daily, rules=rules)
    whys = sorted(str(s.why) for s in out.values())
    return out, (whys[0] if whys else "none")


def run_day(real: Any, day: dt.date, sessions: dict[dt.date, tuple[str, str]], daily_all: pd.DataFrame,
            shares_asof: Any, cik_of: Any, sec: Callable[[int], Any], rules: Any, tally: Counter[str]) -> dict[str, Any]:
    from wt.live import setups_live as sl
    from wt.live.scan_s import MomScanner
    ordered = sorted(sessions)
    prev = max(d for d in ordered if d < day)
    prior = [d for d in ordered if d < day]
    lo, hi = rules.price
    pc = daily_all[(daily_all.date == prev) & (daily_all.c > 0) & (daily_all.c <= hi / (1 + rules.change_min) + 1e-9)]
    hsyms = sorted(set(pc.symbol))
    hourly = real.bars(hsyms, "1Hour", to_utc_iso(et(day, "04:00")), to_utc_iso(et(day, "10:00")),
                       feed="sip", adjustment="raw") if hsyms else pd.DataFrame()
    cand = sorted(candidate_set(daily_all, hourly, day, prev, rules))
    minutes = real.bars(cand, "1Min", to_utc_iso(et(day, "04:00")), to_utc_iso(et(day, "10:05")), feed="sip",
                        adjustment="raw") if cand else pd.DataFrame(columns=["symbol", "t", "o", "h", "l", "c", "v"])
    bars = {str(s): g[["t", "o", "h", "l", "c", "v"]].reset_index(drop=True) for s, g in minutes.groupby("symbol")} \
        if len(minutes) else {}
    dly = daily_all[daily_all.symbol.isin(cand) & (daily_all.date < day)]
    daily = {str(s): g.assign(t=[_utc(dt.datetime.combine(d, dt.time(0), tzinfo=rc.ET)) for d in g.date])
             [["t", "o", "h", "l", "c", "v"]].reset_index(drop=True) for s, g in dly.groupby("symbol")}
    news_raw = real.news(cand, to_utc_iso(et(prev, "16:00")), to_utc_iso(et(day, "10:00"))) if cand else []
    news = [{"created_at": n["created_at"], "symbols": list(n.get("symbols") or []), "headline": n.get("headline")}
            for n in news_raw if n.get("created_at")]
    tape = rc.DayTape(bars=bars, daily=daily, news=news, day=day)
    memo: dict[Any, pd.DataFrame] = {}

    def one_pass(names: dict[str, Any] | None) -> tuple[Any, dict[int, Any], Counter[str]]:
        from wt.scanner import momentum as mom
        clock = ReplayClock(rc.scan_time(day, FIRST))
        rest = rc.HistREST(clock, tape, sessions, real, day, memo)
        sc = MomScanner(rest, day, prior, cand, clock.now, shares_asof=shares_asof, cik_of=cik_of, sec=sec,
                        names=dict(names or {}), rules=rules)
        out: dict[int, Any] = {}
        errs: Counter[str] = Counter()
        seen: list[Any] = []
        orig = mom.scan

        def capture(readings: Any, *a: Any, **k: Any) -> Any:
            rs = list(readings)
            seen.extend(rs)
            return orig(rs, *a, **k)
        for m in range(FIRST, LAST + 1):
            clock.t = rc.scan_time(day, m)
            seen.clear()
            mom.scan = capture  # type: ignore[assignment]
            try:
                res, _ = sc.minute(clock.t)
                out[m] = (res, {r.symbol: r for r in seen})
            except Exception as e:  # noqa: BLE001 — a failed scan has no candidate that minute, as live
                errs[e.__class__.__name__] += 1
            finally:
                mom.scan = orig  # type: ignore[assignment]
        return sc, out, errs

    from wt.scanner import momentum as mom
    sc1, scans1, _ = one_pass(None)
    want = sorted({(s, m) for m, (_, rd) in scans1.items() for s, r in rd.items()
                   if mom.failures(r, rules) == ["spread_unknown"]}, key=lambda x: (x[1], x[0]))
    for s, m in want:
        q = rc.asof_quote(real, s, day, rc.scan_time(day, m))
        tally["quote_requests"] += 1
        if q is not None:
            tape.asof[(s, m)] = q
    sc, scans, errs = one_pass(sc1.names)

    mday = sl.MomDay(budget=BOOK * sl.MOM_RISK_PCT / 100, rules=rules)
    last_entry: dict[str, int] = {}
    triggers: Counter[str] = Counter()
    entries: list[dict[str, Any]] = []
    why_not: Counter[str] = Counter()
    blocks: Counter[str] = Counter()
    notes: Counter[str] = Counter()
    failed: Counter[str] = Counter()
    for m in sorted(scans):
        res, _ = scans[m]
        notes.update(res.notes)
        failed.update(res.failed)
        if not res.candidates:
            continue
        blk = mday.day_block(m)
        if blk:
            blocks[blk] += 1
            continue
        for c in res.candidates:
            if c.symbol in last_entry and m - last_entry[c.symbol] < REPEAT_MIN:
                why_not["repeat_within_5m"] += 1
                continue
            nb = mday.name_block(c.symbol)
            if nb:
                why_not[nb] += 1
                continue
            sigs, first_why = signals_at(c.symbol, m, day, tape, rules)
            want_sig = fire(sigs)
            if want_sig is None:
                why_not[first_why] += 1
                continue
            triggers[f"{want_sig.code}_rank{c.rank}"] += 1
            factor = mday.size_factor(c.size, foreign=c.foreign)
            ask = float(want_sig.trigger)
            limit = sl.entry_limit(ask)
            qty = sl.mom_shares(BOOK, factor, ask, float(want_sig.stop), limit, BOOK, MAX_QTY, min(BOOK, MAX_NOTIONAL))
            if qty < 1:
                why_not["size_zero"] += 1
                continue
            mday.on_entry(c.symbol)
            last_entry[c.symbol] = m
            entries.append({"minute": f"{m // 60:02d}:{m % 60:02d}", "code": want_sig.code, "rank": c.rank,
                            "factor": factor, "qty_band": "1-9" if qty < 10 else ("10-49" if qty < 50 else "50+")})
            break
    return {"day": day.isoformat(), "rules": rules.trial, "candidate_set": len(cand), "with_bars": len(bars),
            "minutes_scanned": len(scans), "scan_errors": dict(sorted(errs.items())),
            "minutes_with_qualifying": sum(1 for res, _ in scans.values() if res.qualifying),
            "minutes_with_candidates": sum(1 for res, _ in scans.values() if res.candidates),
            "entries": entries, "triggers": dict(sorted(triggers.items())), "why_not": dict(sorted(why_not.items())), "day_blocks": dict(sorted(blocks.items())),
            "failed": dict(sorted(failed.items())), "notes": dict(sorted(notes.items())),
            "quotes_fetched": len(tape.asof), "context_names": len(sc.names)}


def summarize(days: list[dict[str, Any]]) -> dict[str, Any]:
    per_day = [len(d["entries"]) for d in days]
    ents = [e for d in days for e in d["entries"]]
    return {"sessions": len(days), "rules": sorted({d["rules"] for d in days}),
            "entries": sum(per_day), "sessions_with_entry": sum(1 for n in per_day if n),
            "max_entries_one_day": max(per_day, default=0),
            "entries_by_day_count": dict(sorted(Counter(per_day).items())),
            "entries_by_code": dict(Counter(e["code"] for e in ents)),
            "entries_by_factor": {str(k): v for k, v in sorted(Counter(e["factor"] for e in ents).items())},
            "entries_by_hour": dict(sorted(Counter(e["minute"][:2] for e in ents).items())),
            "entries_by_qty_band": dict(Counter(e["qty_band"] for e in ents)),
            "minutes_with_candidates": sum(d["minutes_with_candidates"] for d in days),
            "candidate_minutes_by_session": {d["day"]: d["minutes_with_candidates"] for d in days},
            "triggers": dict(sum((Counter(d.get("triggers", {})) for d in days), Counter()).most_common()),
            "minutes_scanned": sum(d["minutes_scanned"] for d in days),
            "why_not": dict(sum((Counter(d["why_not"]) for d in days), Counter()).most_common()),
            "day_blocks": dict(sum((Counter(d["day_blocks"]) for d in days), Counter())),
            "failed": dict(sum((Counter(d["failed"]) for d in days), Counter()).most_common()),
            "notes": dict(sum((Counter(d["notes"]) for d in days), Counter()).most_common()),
            "scan_errors": dict(sum((Counter(d["scan_errors"]) for d in days), Counter()))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--rules", choices=("v2", "v3", "v3b"), required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--sessions", type=int, default=40)
    r.add_argument("--end", default=None, help="the last session (default: the last complete one)")
    r.add_argument("--date", default=None, help="one session only (a smoke run)")
    r.add_argument("--data-dir", type=Path, default=None)
    r.add_argument("--per-minute", type=int, default=900)
    r.add_argument("--shard", default=None, help="k/n: the k-th of n contiguous slices of the sessions (0-based)")
    s = sub.add_parser("summary")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--results", type=Path, default=None)
    args = ap.parse_args(argv)

    if args.cmd == "summary":
        days = [json.loads(p.read_text()) for p in sorted((args.out / "days").glob("*.json"))]
        text = json.dumps(summarize(days), indent=1, sort_keys=True)
        if args.results:
            args.results.write_text(text + "\n")
        print(text)
        return 0

    if args.per_minute > 1000:
        raise SystemExit("at most 1,000 requests a minute")
    from wt.core.config import DATA_DIR
    from wt.data.alpaca import AlpacaREST
    rules = rules_named(args.rules)
    shards = int(args.shard.split("/")[1]) if args.shard else 1
    real = rc.Counted(AlpacaREST(per_minute=max(1, args.per_minute // shards)))
    tally: Counter[str] = Counter()
    sec = rc.memo_sec(tally)
    shares_asof, cik_of, has_float = rc.float_readers(args.data_dir or DATA_DIR)
    print(f"rules {rules.trial}; float table: {'present' if has_float else 'absent: every float unknown'}", flush=True)
    end = dt.date.fromisoformat(args.end) if args.end else dt.date.today() - dt.timedelta(days=1)
    cal = real.calendar((end - dt.timedelta(days=args.sessions * 2 + 80)).isoformat(),
                        (end + dt.timedelta(days=5)).isoformat())
    sessions = {x.date: (str(x.open)[:5], str(x.close)[:5]) for x in cal.itertuples()}
    if args.date:
        todo = [dt.date.fromisoformat(args.date)]
    else:
        todo = sorted(d for d in sessions if d <= end)[-args.sessions:]
    if args.shard:
        k, n = (int(v) for v in args.shard.split("/"))
        size = -(-len(todo) // n)
        todo = todo[k * size:(k + 1) * size]
    out = args.out / args.rules
    (out / "days").mkdir(parents=True, exist_ok=True)
    todo = [d for d in todo if not (out / "days" / f"{d}.json").exists()]
    if not todo:
        print("nothing to do (every session is cached)", flush=True)
        return 0
    first_prev = max(d for d in sessions if d < min(todo))
    daily = rc.universe_daily(real, first_prev, max(todo), out, set())
    t0 = time.monotonic()
    for d in todo:
        t1, n1 = time.monotonic(), real.n
        try:
            res = run_day(real, d, sessions, daily, shares_asof, cik_of, sec, rules, tally)
        except Exception as e:  # noqa: BLE001 — a session that cannot be rebuilt is reported by its error class only
            print(f"{d}: failed ({e.__class__.__name__})", flush=True)
            continue
        res["requests"], res["seconds"] = real.n - n1, round(time.monotonic() - t1, 1)
        (out / "days" / f"{d}.json").write_text(json.dumps(res, sort_keys=True))
        print(f"{d}: {res['seconds']}s, {res['requests']} requests, candidate set {res['candidate_set']}, "
              f"minutes with candidates {res['minutes_with_candidates']}, entries {len(res['entries'])}", flush=True)
    print(f"done: {len(todo)} session(s), {real.n} market-data requests, {tally['sec_requests']} SEC requests, "
          f"{round(time.monotonic() - t0, 1)}s", flush=True)
    return 0


if __name__ == "__main__":
    if "WT_ENV_FILE" not in os.environ:
        print("note: WT_ENV_FILE is not set; keys are read from this checkout's .env", file=sys.stderr)
    raise SystemExit(main())
