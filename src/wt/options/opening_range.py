"""DEC-0091's shadow arm `or_reclaim` (HYP-0081): a reclaim of the opening range's low, as virtual own trades. Pure:
no I/O, no clock, no network, and no import of an order path, which a test checks.

- **The range** (point 14): the high and low of the session's finished 2-minute bars ending at or before 09:36 New
  York. Missing bars are allowed; with no such bar the name has no range that session.
- **The trigger** (point 15): after 09:36, a bar A whose low is below the range low; within the 6 bars after A, the
  first bar that closes back above the range low is the entry bar. A is the first bar of the excursion: the first
  bar trading below the low since the last close above it (a bar that closes back above may itself have swept). Calls only: the range high is never a trigger. A may
  end before 10:00; the entry bar ends between 10:00 and 14:30. The invalidation is the lowest low from A to the entry
  bar.
- **Gates, entry and exits** (points 16 and 17): the runner gates a signal as the control gates its own
  (`setups.gate` with the range low as the level, the event blocks, the contract the control's rule picks), never the
  account's latches, pauses or position count. A pending entry fills at the ask of the first quote within the entry
  limit before the end of the next 2-minute bar, or is unfilled. Exits are the control's (`shadow.control_exit`),
  priced at the bid.
- **Caps** (point 18): one virtual position at a time; at most 2 entries a session and one a name.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, fields
from typing import Any

from wt.options import setups
from wt.options.regime import NEW_YORK, Bar, Tape
from wt.options.shadow import Virtual, control_exit

ARM = "or_reclaim"
SETUP = "or_reclaim"
LEVEL = "ORL"                             # the opening range low, as a mark name
RANGE_END = dt.time(9, 36)
RECLAIM_WITHIN = 6
ENTRY_FROM, ENTRY_TO = dt.time(10, 0), dt.time(14, 30)
MAX_ENTRIES, MAX_PER_NAME = 2, 1
TRADE_EVENTS = frozenset({"pending", "filled", "breakeven", "unfilled", "closed"})


def _t(b: Bar) -> dt.time:
    return b.end.astimezone(NEW_YORK).time()


def opening_range(bars: Sequence[Bar]) -> tuple[float, float] | None:
    """(high, low) of the finished bars ending at or before 09:36, or None with no such bar."""
    first = [b for b in bars if _t(b) <= RANGE_END]
    if not first:
        return None
    return max(b.h for b in first), min(b.l for b in first)


def trigger(bars: Sequence[Bar]) -> setups.Signal | None:
    """The signal the newest bar completes, or None. Judged on the newest finished bar only, as the control judges
    its own setups."""
    rng = opening_range(bars)
    if rng is None or not bars:
        return None
    low = rng[1]
    e = len(bars) - 1
    entry = bars[e]
    if not (ENTRY_FROM <= _t(entry) <= ENTRY_TO) or entry.c <= low:
        return None
    k = e - 1                                           # back over the bars that closed at or below the low:
    while k >= 0 and _t(bars[k]) > RANGE_END and bars[k].c <= low:
        k -= 1                                          # the entry bar is the first close back above after them
    start = k if k >= 0 and _t(bars[k]) > RANGE_END else k + 1   # a bar that closed above may still have swept
    a = next((i for i in range(start, e) if bars[i].l < low and _t(bars[i]) > RANGE_END), None)
    if a is None or e - a > RECLAIM_WITHIN:            # A: the first bar of the excursion below the low
        return None
    return setups.Signal(SETUP, "call", setups.Mark(LEVEL, low), entry.c, min(b.l for b in bars[a:e + 1]),
                         entry.end.astimezone(NEW_YORK).strftime("%H:%M"))


def vid_of(session: str, root: str, bar_end: str) -> str:
    return f"{session}-{ARM}-{root}-{bar_end}"


class OrBook:
    """The arm's virtual own trades for the session. Every method returns the records to append to the shadow file;
    none writes."""

    def __init__(self, session: str, exits: Mapping[str, Any], fee: float, flatten: dt.datetime) -> None:
        self.session = session
        self.exits = exits
        self.fee = fee
        self.flatten = flatten
        self.trades: list[Virtual] = []
        self.seen: set[str] = set()            # every signal id, taken or refused: a restart writes none twice

    def _rec(self, event: str, v: Virtual, now: dt.datetime, **kw: Any) -> dict[str, Any]:
        return {"ts": now.isoformat(), "event": event, **asdict(v), "rop": v.rop(self.fee), **kw}

    def restore(self, records: Iterable[Mapping[str, Any]]) -> None:
        names = {f.name for f in fields(Virtual)}
        last: dict[str, Mapping[str, Any]] = {}
        for r in records:
            if not (isinstance(r, Mapping) and isinstance(r.get("vid"), str) and r.get("arm") == ARM):
                continue
            self.seen.add(str(r["vid"]))
            if r.get("event") in TRADE_EVENTS:
                last[str(r["vid"])] = r
        self.trades = [Virtual(**{k: v for k, v in r.items() if k in names}) for r in last.values()]

    def busy(self) -> bool:
        return any(v.state in ("pending", "open") for v in self.trades)

    def entries(self, root: str | None = None) -> int:
        """Entries taken (pending or filled) this session, for one name or all."""
        return sum(v.state != "unfilled" and (root is None or v.root == root) for v in self.trades)

    def symbols(self) -> list[str]:
        return sorted({v.symbol for v in self.trades if v.state in ("pending", "open")})

    def capped(self, root: str) -> str | None:
        """The cap a new signal on `root` would hit, checked before any chain read."""
        if self.busy():
            return "arm-busy"
        if self.entries() >= MAX_ENTRIES:
            return "max-entries"
        if self.entries(root) >= MAX_PER_NAME:
            return "name-taken"
        return None

    def signal(self, v: Virtual, gates_ok: bool, why: Mapping[str, Any], now: dt.datetime,
               refuse: str | None = None) -> list[dict[str, Any]]:
        """A signal and its verdict: pending when it passes and no cap is hit; otherwise a `signal` record with the
        reason. Once per id."""
        if v.vid in self.seen:
            return []
        self.seen.add(v.vid)
        refused = refuse or (None if gates_ok else "gates") or self.capped(v.root)
        if refused is None and v.limit is None:
            refused = "no-contract"
        if refused is not None:
            return [{"ts": now.isoformat(), "event": "signal", "arm": ARM, "vid": v.vid, "root": v.root,
                     "side": v.side, "level": v.level, "signal_bar": v.signal_bar, "refused": refused,
                     "why": dict(why)}]
        self.trades.append(v)
        return [self._rec("pending", v, now, why=dict(why))]

    def step(self, now: dt.datetime, quotes: Mapping[str, tuple[float | None, float | None]],
             bars: Mapping[str, Sequence[Bar]], tapes: Mapping[str, Tape]) -> list[dict[str, Any]]:
        """Fill what is pending, then close what the control's exits close. `quotes`: symbol -> (bid, ask), fresh."""
        out: list[dict[str, Any]] = []
        for v in self.trades:
            bid, ask = quotes.get(v.symbol, (None, None))
            if v.state == "pending":
                if v.deadline and now > dt.datetime.fromisoformat(v.deadline):
                    v.state = "unfilled"
                    out.append(self._rec("unfilled", v, now))
                elif ask is not None and v.limit is not None and ask <= v.limit + 1e-9:
                    v.state, v.fill, v.filled_at = "open", ask, now.isoformat()
                    v.best_bid = v.last_bid = bid
                    out.append(self._rec("filled", v, now))
                continue
            if v.state != "open" or v.fill is None:
                continue
            if bid is not None:
                v.last_bid = bid
                v.best_bid = max(v.best_bid or bid, bid)
                be = float(self.exits["breakeven_after_pct"])
                if not v.breakeven and v.best_bid >= v.fill * (1 + be / 100) - 1e-9:
                    v.breakeven, v.breakeven_at = True, now.isoformat()
                    out.append(self._rec("breakeven", v, now))
            why = control_exit(v, now, bid, bars.get(v.root, ()), tapes.get(v.root), self.flatten, self.exits)
            if why is not None:
                v.state, v.exit_fill, v.exit_at = "closed", bid if bid is not None else v.last_bid, now.isoformat()
                v.exit_reason = why if bid is not None else f"{why}:last-bid"
                out.append(self._rec("closed", v, now))
        return out
