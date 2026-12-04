"""DEC-0091's shadow arm `trail_next` (HYP-0080): the exits of a unit once its trail is armed. Pure: no I/O, no clock,
no network, and no import of an order path, which a test checks.

A unit is a virtual second contract whose control took its first close event at the 50% target or the next mark
(DEC-0091 point 10 and its dated note). From that point on it has only these exits, checked each poll in this order
(point 11):

1. the flatten (15:10, 12:10 on a half day);
2. the kill file, a quote older than 120 seconds (`blind`, priced at the last bid), or the stock feed stalled;
3. a finished 2-minute stock bar, ending after the split, closing through the 2-minute EMA9 against the trade
   (`trail`);
4. the stock reaching the following mark: the next mark beyond the control's next mark in the trade's direction
   (`following-mark`), when there is one;
5. if the split came from the target before the stock reached the control's next mark, that next mark
   (`next-level`).

The premium stop, the breakeven stop, the time stop and the chart close do not apply after the split, and later
decisions of the control leave the unit alone.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Protocol

from wt.options.regime import Bar, Tape

BLIND_S = 120.0               # point 11.2: a quote older than this closes the unit at its last bid


class Trail(Protocol):
    side: str
    next_level: float | None
    following: float | None
    keep_next: bool
    split_at: str
    bid_at: str


def following_mark(side: str, next_level: float | None, marks: Sequence[tuple[str, float]]) -> float | None:
    """The next mark beyond the control's next mark in the trade's direction, from the name's marks at the fill (as
    `wt.options.setups.next_level` with the control's next mark as both the reference and the excluded level)."""
    if next_level is None:
        return None
    s = 1 if side == "call" else -1
    ahead = [p for _, p in marks if (p - next_level) * s > 0 and abs(p - next_level) > 1e-9]
    return min(ahead, key=lambda p: abs(p - next_level)) if ahead else None


def exit_now(v: Trail, now: dt.datetime, bid: float | None, bars: Sequence[Bar], tape: Tape | None,
             flatten: dt.datetime, killed: bool, stalled: bool) -> str | None:
    """The unit's first exit that fires now, or None. The flatten and the safety exits fire with or without a bid
    (the caller prices them at the last bid and says so); the trail and the marks wait for a fresh bid."""
    if now >= flatten:
        return "flatten"
    if killed:
        return "kill"
    since = dt.datetime.fromisoformat(v.bid_at or v.split_at)
    if bid is None and (now - since).total_seconds() > BLIND_S:
        return "blind"
    if stalled:
        return "stock-feed-stalled"
    if bid is None:
        return None
    s = 1 if v.side == "call" else -1
    split_at = dt.datetime.fromisoformat(v.split_at)
    if bars and bars[-1].end > split_at and tape is not None and tape.ema_fast is not None \
            and (bars[-1].c - tape.ema_fast) * s < 0:
        return "trail"
    if v.following is not None and tape is not None and (tape.close - v.following) * s >= 0:
        return "following-mark"
    if v.keep_next and v.next_level is not None and tape is not None and (tape.close - v.next_level) * s >= 0:
        return "next-level"
    return None
