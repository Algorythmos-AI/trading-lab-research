"""The verdict of DEC-0091's shadow arm `trail_next` (HYP-0080, EXP-0064). Pure: rows in, figures out, no I/O.
`scripts/options_clone_trail_next_verdict.py` reads the shadow files and writes the report once.

Unit (point 10 and the dated note): a control trade whose first close event was the target or the next mark, so the
trail armed (`split == "unit"`). Its value is the virtual contract's return on premium minus the control's, both
after $0.03 a contract each way. Every other control trade differs by zero by construction and is counted, never
tested.

Test (point 12): the mean paired difference per unit, a 95% bootstrap range resampling whole sessions (10,000
resamples, seed 20261291). Reached at 30 units and 20 sessions with a unit. Falsified if the lower end of the range is
at or below zero, or the mean is at or below zero in either half of the units taken in order. Fewer than 30 units by
2027-09-30 closes it with no verdict (point 13).

Window (point 13): rows written by a known release whose `exits_order` hash is EXITS_ORDER; from the first session of
a row under another hash, nothing counts. Before the report only counts are shown.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from wt.options.time_mid_verdict import Unit, _f, bootstrap, last_rows, mean, session_of

ARM = "trail_next"
HYP, TRIAL = "HYP-0080", "OC-TRAIL-NEXT"
EXITS_ORDER = "2904ebc246e40901"         # runner_o.exits_order_hash of config/options_clone.yaml at DEC-0091's acceptance
CLOSE_DATE = "2027-09-30"
MIN_UNITS, MIN_SESSIONS = 30, 20
SEED, N_BOOT = 20261291, 10000


def mine(shadow: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    rows = [r for r in shadow if r.get("arm") == ARM and r.get("release") and r.get("release") != "unknown"]
    rows.sort(key=lambda r: (session_of(r), str(r.get("ts", ""))))
    changed = next((session_of(r) for r in rows if r.get("exits_order") != EXITS_ORDER), None)
    return [r for r in rows if changed is None or session_of(r) < changed]


def units(shadow: Sequence[Mapping[str, Any]]) -> list[Unit]:
    out: list[Unit] = []
    for r in last_rows(mine(shadow)).values():
        if r.get("event") != "closed" or r.get("split") != "unit":
            continue
        a, b = _f(r.get("rop")), _f(r.get("control_rop"))
        if a is not None and b is not None:
            out.append(Unit(session_of(r), a - b))
    out.sort(key=lambda u: u.session)
    return out


def counts(shadow: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Counts only: what may be shown before the report."""
    rows = mine(shadow)
    last = list(last_rows(rows).values())
    us = units(shadow)
    return {"sessions_booked": len({session_of(r) for r in rows}), "control_trades": len(last),
            "split_on_target": sum(r.get("split") == "unit" and r.get("control_reason") == "target" for r in last),
            "split_on_next_level": sum(r.get("split") == "unit" and r.get("control_reason") == "next-level"
                                       for r in last),
            "units": len(us), "sessions_with_a_unit": len({u.session for u in us})}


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
    q, ci, h1, h2 = mean(us), bootstrap(us, SEED, N_BOOT), mean(us[:half]), mean(us[half:])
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
    lines = [f"# EXP-0064: {res['trial']} ({res['hypothesis']}): report", "",
             "- Decision: DEC-0091. Unit: a control trade whose first close event was the target or the next mark; "
             "value: virtual minus control return on premium after $0.03 a contract each way; range by session, "
             f"percentile bootstrap, {N_BOOT} resamples, seed {SEED}.", "", f"- Status: **{res['status']}**", ""]
    for k in ("sessions_booked", "control_trades", "split_on_target", "split_on_next_level", "units",
              "sessions_with_a_unit", "mean_paired_difference", "ci_session", "first_half", "second_half",
              "exits_order"):
        if k in res:
            lines.append(f"- {k}: {res[k]}")
    lines += [f"- why: {'; '.join(res.get('why', []))}", "",
              "A pass changes no rule: trailing the clone's winners needs its own record and new trials.", ""]
    return "\n".join(lines)
