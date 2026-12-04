"""The verdict of DEC-0079's shadow arm `time_mid` (HYP-0073, EXP-0055). Pure: rows in, figures out, no I/O.
`scripts/options_clone_time_mid_verdict.py` reads the shadow files and writes the report once.

Unit (DEC-0079 point 3 and dated note rule 2): a control trade whose first exit decision was the 5-minute time stop
while the quote's midpoint was above the fill (`split == "unit"`). Its value is the virtual contract's return on
premium minus the control's, both after $0.03 a contract each way, the control's taken from its booked exit price
(`control_exit_fill`). Every other control trade differs by zero by construction and is counted, never tested.

Test (point 7): the mean paired difference per unit, a 95% bootstrap range resampling whole sessions (10,000
resamples, seed 20261179). Reached at 30 units and 20 sessions with a unit. Falsified if the lower end of the range is
at or below zero, or the mean is at or below zero in either half of the units taken in order. Fewer than 30 units by
2027-06-30 closes the trial with no verdict (point 8).

Window (point 6, dated note rule 6): rows written by a known release whose `exits_order` hash is EXITS_ORDER, the
hash of the control's `exits` and `order` sections at the acceptance; from the first session of a row under another
hash, nothing counts. Never backfilled: rows exist only from the session the switch is on.

Before the report only counts are shown (point 9): sessions booked, control trades, time-stop splits, units, unknown.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

ARM = "time_mid"
HYP, TRIAL = "HYP-0073", "OC-TIME-MID"
EXITS_ORDER = "2904ebc246e40901"         # runner_o.exits_order_hash of config/options_clone.yaml at DEC-0079's acceptance
CLOSE_DATE = "2027-06-30"
MIN_UNITS, MIN_SESSIONS = 30, 20
SEED, N_BOOT = 20261179, 10000


@dataclass(frozen=True)
class Unit:
    session: str
    value: float          # virtual minus control, return on premium after fees


def _f(x: Any) -> float | None:
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def session_of(row: Mapping[str, Any]) -> str:
    """The New York session of a row: the control's trade ids start with it (YYYY-MM-DD-O-n)."""
    return str(row.get("paired") or row.get("vid") or "")[:10]


def mine(shadow: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """This arm's trade rows, stamped by a known release, inside the window (see the module docstring)."""
    rows = [r for r in shadow if r.get("arm") == ARM and r.get("release") and r.get("release") != "unknown"]
    rows.sort(key=lambda r: (session_of(r), str(r.get("ts", ""))))
    changed = next((session_of(r) for r in rows if r.get("exits_order") != EXITS_ORDER), None)
    return [r for r in rows if changed is None or session_of(r) < changed]


def last_rows(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for r in rows:
        if isinstance(r.get("vid"), str):
            out[str(r["vid"])] = r
    return out


def units(shadow: Sequence[Mapping[str, Any]]) -> list[Unit]:
    """The units in session order: closed virtual contracts that split as a unit, with both returns known."""
    out: list[Unit] = []
    for r in last_rows(mine(shadow)).values():
        if r.get("event") != "closed" or r.get("split") != "unit":
            continue
        a, b = _f(r.get("rop")), _f(r.get("control_rop"))
        if a is None or b is None:
            continue
        out.append(Unit(session_of(r), a - b))
    out.sort(key=lambda u: u.session)
    return out


def counts(shadow: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Counts only: what may be shown before the report (point 9)."""
    rows = mine(shadow)
    last = last_rows(rows).values()
    us = units(shadow)
    return {"sessions_booked": len({session_of(r) for r in rows}),
            "control_trades": sum(1 for _ in last),
            "time_splits": sum(r.get("split") in ("unit", "with-control", "unknown") for r in last),
            "units": len(us), "unknown": sum(r.get("split") == "unknown" for r in last),
            "sessions_with_a_unit": len({u.session for u in us})}


def mean(us: Sequence[Unit]) -> float | None:
    return float(np.mean([u.value for u in us])) if us else None


def bootstrap(us: Sequence[Unit], seed: int = SEED, n_boot: int = N_BOOT) -> list[float] | None:
    """The 95% percentile range of the mean, resampling whole sessions with replacement."""
    days = sorted({u.session for u in us})
    if len(days) < 2:
        return None
    by_day = [[u.value for u in us if u.session == d] for d in days]
    rng = np.random.default_rng(seed)
    got = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(days), size=len(days))
        got.append(float(np.mean([v for i in pick for v in by_day[int(i)]])))
    return [float(np.percentile(got, 2.5)), float(np.percentile(got, 97.5))]


def decide(shadow: Sequence[Mapping[str, Any]], today: str) -> dict[str, Any]:
    """The report: `pending` (counts only), `closed-no-verdict`, `falsified` or `passes`."""
    c = counts(shadow)
    us = units(shadow)
    head = {"trial": TRIAL, "hypothesis": HYP, **c}
    if not (c["units"] >= MIN_UNITS and c["sessions_with_a_unit"] >= MIN_SESSIONS):
        if today < CLOSE_DATE:
            return {**head, "status": "pending"}
        return {**head, "status": "closed-no-verdict",
                "why": [f"fewer than {MIN_UNITS} units or {MIN_SESSIONS} sessions with a unit by {CLOSE_DATE}"]}
    half = len(us) // 2
    q, ci, h1, h2 = mean(us), bootstrap(us), mean(us[:half]), mean(us[half:])
    why: list[str] = []
    if ci is None or ci[0] <= 0:
        why.append("range-by-session-not-above-zero")
    if h1 is None or h1 <= 0:
        why.append("first-half-not-above-zero")
    if h2 is None or h2 <= 0:
        why.append("second-half-not-above-zero")
    r = 4
    return {**head, "status": "falsified" if why else "passes",
            "mean_paired_difference": None if q is None else round(q, r),
            "ci_session": None if ci is None else [round(x, r) for x in ci],
            "first_half": None if h1 is None else round(h1, r), "second_half": None if h2 is None else round(h2, r),
            "exits_order": EXITS_ORDER, "why": why or ["range by session above zero", "both halves above zero"]}


def render(res: Mapping[str, Any]) -> str:
    lines = [f"# EXP-0055: {res['trial']} ({res['hypothesis']}): report", "",
             "- Decision: DEC-0079. Unit: a control trade whose first exit decision was the time stop with the "
             "midpoint above the fill; value: virtual minus control return on premium after $0.03 a contract each "
             f"way; range by session, percentile bootstrap, {N_BOOT} resamples, seed {SEED}.", "",
             f"- Status: **{res['status']}**", ""]
    for k in ("sessions_booked", "control_trades", "time_splits", "units", "unknown", "sessions_with_a_unit",
              "mean_paired_difference", "ci_session", "first_half", "second_half", "exits_order"):
        if k in res:
            lines.append(f"- {k}: {res[k]}")
    lines += [f"- why: {'; '.join(res.get('why', []))}", "",
              "A pass changes no rule: trading the midpoint time stop needs its own record and new trials.", ""]
    return "\n".join(lines)
