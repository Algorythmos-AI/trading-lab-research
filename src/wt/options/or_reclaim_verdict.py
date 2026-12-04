"""The verdict of DEC-0091's shadow arm `or_reclaim` (HYP-0081, EXP-0064). Pure: rows in, figures out, no I/O.
`scripts/options_clone_or_reclaim_verdict.py` reads the shadow files and writes the report once.

Trades (points 17 and 19): the arm's filled virtual trades, closed, each worth its return on premium after $0.03 a
contract each way. The own-trade test, as HYP-0046: the mean, a 95% bootstrap range resampling whole sessions (10,000
resamples, seed 20261292). Reached at 30 trades and 20 sessions with a trade. Falsified if the lower end of the range
is at or below zero, or the mean is at or below zero in either half of the trades taken in order. Fewer than 30 trades
by 2027-09-30 closes it with no verdict (point 20).

Window (point 20): rows written by a known release whose `or_window` hash (the control's exits, order, gates,
contract, bars and levels) is OR_WINDOW; from the first session of a row under another hash, nothing counts. Before
the report only counts are shown: sessions booked, signals, refusals by reason, unfilled entries, trades, exit
reasons.
"""
from __future__ import annotations

import collections
from collections.abc import Mapping, Sequence
from typing import Any

from wt.options.time_mid_verdict import Unit, _f, bootstrap, last_rows, mean, session_of

ARM = "or_reclaim"
HYP, TRIAL = "HYP-0081", "OC-OR-RECLAIM"
OR_WINDOW = "45dcd375b34d76a5"           # runner_o.or_window_hash of config/options_clone.yaml at DEC-0091's acceptance
CLOSE_DATE = "2027-09-30"
MIN_TRADES, MIN_SESSIONS = 30, 20
SEED, N_BOOT = 20261292, 10000


def mine(shadow: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    rows = [r for r in shadow if r.get("arm") == ARM and r.get("release") and r.get("release") != "unknown"]
    rows.sort(key=lambda r: (session_of(r), str(r.get("ts", ""))))
    changed = next((session_of(r) for r in rows if r.get("or_window") != OR_WINDOW), None)
    return [r for r in rows if changed is None or session_of(r) < changed]


def trades(shadow: Sequence[Mapping[str, Any]]) -> list[Unit]:
    out: list[Unit] = []
    for r in last_rows(mine(shadow)).values():
        x = _f(r.get("rop"))
        if r.get("event") == "closed" and r.get("fill") is not None and x is not None:
            out.append(Unit(session_of(r), x))
    out.sort(key=lambda u: u.session)
    return out


def counts(shadow: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts only: what may be shown before the report."""
    rows = mine(shadow)
    last = list(last_rows(rows).values())
    ts = trades(shadow)
    refused = collections.Counter(str(r.get("refused")) for r in last if r.get("event") == "signal")
    exits = collections.Counter(str(r.get("exit_reason")) for r in last if r.get("event") == "closed")
    return {"sessions_booked": len({session_of(r) for r in rows}), "signals": len(last),
            "refused": dict(sorted(refused.items())), "unfilled": sum(r.get("event") == "unfilled" for r in last),
            "trades": len(ts), "sessions_with_a_trade": len({u.session for u in ts}),
            "exit_reasons": dict(sorted(exits.items()))}


def decide(shadow: Sequence[Mapping[str, Any]], today: str) -> dict[str, Any]:
    """The report: `pending` (counts only), `closed-no-verdict`, `falsified` or `passes`."""
    c = counts(shadow)
    ts = trades(shadow)
    head = {"trial": TRIAL, "hypothesis": HYP, **c}
    if not (c["trades"] >= MIN_TRADES and c["sessions_with_a_trade"] >= MIN_SESSIONS):
        if today < CLOSE_DATE:
            return {**head, "status": "pending"}
        return {**head, "status": "closed-no-verdict",
                "why": [f"fewer than {MIN_TRADES} trades or {MIN_SESSIONS} sessions with a trade by {CLOSE_DATE}"]}
    half = len(ts) // 2
    q, ci, h1, h2 = mean(ts), bootstrap(ts, SEED, N_BOOT), mean(ts[:half]), mean(ts[half:])
    why: list[str] = []
    if ci is None or ci[0] <= 0:
        why.append("range-by-session-not-above-zero")
    if h1 is None or h1 <= 0:
        why.append("first-half-not-above-zero")
    if h2 is None or h2 <= 0:
        why.append("second-half-not-above-zero")
    r = 4
    return {**head, "status": "falsified" if why else "passes",
            "mean_return_on_premium": None if q is None else round(q, r),
            "ci_session": None if ci is None else [round(x, r) for x in ci],
            "first_half": None if h1 is None else round(h1, r), "second_half": None if h2 is None else round(h2, r),
            "or_window": OR_WINDOW, "why": why or ["range by session above zero", "both halves above zero"]}


def render(res: Mapping[str, Any]) -> str:
    lines = [f"# EXP-0064: {res['trial']} ({res['hypothesis']}): report", "",
             "- Decision: DEC-0091. Trades: the arm's filled virtual trades; value: return on premium after $0.03 a "
             f"contract each way; range by session, percentile bootstrap, {N_BOOT} resamples, seed {SEED}.", "",
             f"- Status: **{res['status']}**", ""]
    for k in ("sessions_booked", "signals", "refused", "unfilled", "trades", "sessions_with_a_trade", "exit_reasons",
              "mean_return_on_premium", "ci_session", "first_half", "second_half", "or_window"):
        if k in res:
            lines.append(f"- {k}: {res[k]}")
    lines += [f"- why: {'; '.join(res.get('why', []))}", "",
              "A pass changes no rule: trading the opening-range reclaim needs its own record and new trials.", ""]
    return "\n".join(lines)
