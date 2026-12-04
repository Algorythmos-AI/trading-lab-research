"""The options clone's second shadow book (DEC-0079, HYP-0073): virtual trades, never orders. Pure: no I/O, no clock,
no network, and no import of an order path (the broker adapters, the OMS, the risk guard), which a test checks.

It is kept apart from the DEC-0041 book (`wt.options.shadow`), whose arms ended with DEC-0059: the runner builds this
book from `research_arms.shadow2` only, never sets `research_arms.enabled`, and writes no tag. Its rows go to the same
shadow file with arm names the DEC-0041 readers do not know.

One arm so far:

- `time_mid` (HYP-0073): a virtual second contract on each real fill of the control, same contract and fill. It
  follows the control (DEC-0079, dated note "How the arm follows the control"):
  1. Before the split it makes no exit of its own: every close of the control closes it with the control, at the
     control's exit price (`with-control:<reason>`), or at its own last bid with `:last-bid` if the control has none.
  2. The split is the control's first `time` exit decision, judged with the quote that decision read. Midpoint at or
     below the fill: it closes with the control. Midpoint above: a **unit**, managed from then on by the control's
     exits with the time stop judged at the midpoint, every exit priced at the bid read at the poll it fires on.
  3. No fresh quote or no ask at that decision: it closes with the control and is counted `unknown`, never a unit.
  4. A unit whose control is still open (its time-stop order not filled) and then takes a safety exit
     (`wt.options.shadow.SAFETY_EXITS`, DEC-0079 point 2) stops managing itself and closes with the control, at the
     control's exit price, as `with-control:<reason>`.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from typing import Any

from wt.options.regime import Bar, Tape

ARMS2 = ("time_mid",)
TRADE_EVENTS = frozenset({"filled", "split", "breakeven", "safety", "closed"})
SPLITS = ("", "unit", "with-control", "unknown")


@dataclass
class Mirror:
    """One virtual contract beside a control trade. `state`: open | closed. `split`: "" until the control's first
    `time` decision, then unit | with-control | unknown."""
    arm: str
    vid: str
    paired: str                     # the control's trade id
    root: str
    symbol: str
    side: str                       # call | put
    setup: str
    invalidation: float
    next_level: float | None
    fill: float
    filled_at: str
    state: str = "open"
    split: str = ""
    split_at: str = ""
    split_bid: float | None = None
    split_ask: float | None = None
    split_mid: float | None = None
    control_reason: str = ""        # the control's first exit decision's reason (any reason, kept for the counts)
    control_exit_fill: float | None = None
    control_safety: str = ""        # a unit's control took a safety exit after the split: close with the control
    breakeven: bool = False
    breakeven_at: str = ""
    best_bid: float | None = None
    last_bid: float | None = None
    exit_fill: float | None = None
    exit_at: str = ""
    exit_reason: str = ""

    def rop(self, fee: float) -> float | None:
        """Return on premium after `fee` a contract each way, or None until closed (as `OptionPlan`)."""
        return rop_of(self.fill, self.exit_fill, fee)

    def control_rop(self, fee: float) -> float | None:
        return rop_of(self.fill, self.control_exit_fill, fee)


def rop_of(fill: float | None, exit_fill: float | None, fee: float) -> float | None:
    if fill is None or exit_fill is None or not fill:
        return None
    return round(((exit_fill - fill) * 100 - 2 * fee) / (fill * 100 + fee), 4)


def mid_of(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None or ask < bid:
        return None
    return round((bid + ask) / 2, 4)


def unit_exit(v: Mirror, now: dt.datetime, bid: float | None, ask: float | None, bars: Sequence[Bar],
              tape: Tape | None, flatten: dt.datetime, ex: Mapping[str, Any]) -> str | None:
    """A unit's first exit that fires now: the control's exits in `Runner.exit_reason`'s order, with the time stop
    judged at the midpoint (HYP-0073). Needs a bid to price any exit but the flatten; with no ask the time stop is not
    judged this poll (the midpoint is unknown) and the other exits still are."""
    if now >= flatten:
        return "flatten"
    if bid is None:
        return None
    s = 1 if v.side == "call" else -1
    filled_at = dt.datetime.fromisoformat(v.filled_at)
    last = next((b for b in reversed(bars) if b.end > filled_at), None)
    if last is not None and (last.c - v.invalidation) * s < 0:
        return "chart"
    stop = v.fill if v.breakeven else v.fill * (1 - float(ex["premium_stop_pct"]) / 100)
    if bid <= stop + 1e-9:
        return "breakeven" if v.breakeven else "premium"
    mid = mid_of(bid, ask)
    if mid is not None and now - filled_at >= dt.timedelta(minutes=float(ex["time_stop_min"])) \
            and mid <= v.fill + 1e-9:
        return "time-mid"
    if ex.get("take_profit_at_next_level") and v.next_level is not None and tape is not None \
            and (tape.close - v.next_level) * s >= 0:
        return "next-level"
    if bid >= v.fill * (1 + float(ex["target_pct"]) / 100) - 1e-9:
        return "target"
    return None


def arms_on(block: Any) -> tuple[str, ...]:
    """The arms of `research_arms.shadow2` switched on (`<arm>: {enabled: true}`), in ARMS2 order. Anything else in
    the block, or a block that is not a mapping, switches nothing on."""
    if not isinstance(block, Mapping):
        return ()
    return tuple(a for a in ARMS2 if isinstance(block.get(a), Mapping) and block[a].get("enabled") is True)


class Book2:
    """The session's second virtual book. Every method returns the records to append to the shadow file; none
    writes."""

    def __init__(self, session: str, arms: Iterable[str], exits: Mapping[str, Any], fee: float,
                 flatten: dt.datetime) -> None:
        arms = tuple(arms)
        bad = [a for a in arms if a not in ARMS2]
        if bad:
            raise ValueError(f"not an arm of the second book: {bad}")
        self.session = session
        self.enabled = frozenset(arms)
        self.exits = exits
        self.fee = fee
        self.flatten = flatten
        self.trades: list[Mirror] = []

    # ---- records -----------------------------------------------------------------------------
    def _rec(self, event: str, v: Mirror, now: dt.datetime, **kw: Any) -> dict[str, Any]:
        return {"ts": now.isoformat(), "event": event, **asdict(v), "rop": v.rop(self.fee),
                "control_rop": v.control_rop(self.fee), **kw}

    def restore(self, records: Iterable[Mapping[str, Any]]) -> None:
        """A restart's book: the last record of each of this book's virtual trades, as it was written. Rows of other
        arms (the DEC-0041 book's, faults, levels) are skipped."""
        names = {f.name for f in fields(Mirror)}
        last: dict[str, Mapping[str, Any]] = {}
        for r in records:
            if isinstance(r, Mapping) and isinstance(r.get("vid"), str) and r.get("arm") in self.enabled \
                    and r.get("event") in TRADE_EVENTS:
                last[str(r["vid"])] = r
        self.trades = [Mirror(**{k: v for k, v in r.items() if k in names}) for r in last.values()]

    def mirrors(self, trade_id: str) -> list[Mirror]:
        return [v for v in self.trades if v.paired == trade_id and v.state == "open"]

    def symbols(self) -> list[str]:
        """The contracts this book holds (open)."""
        return sorted({v.symbol for v in self.trades if v.state == "open"})

    # ---- the control's trade -----------------------------------------------------------------
    def on_fill(self, trade_id: str, root: str, symbol: str, side: str, setup: str, invalidation: float,
                next_level: float | None, fill: float, filled_at: str, now: dt.datetime) -> list[dict[str, Any]]:
        """A real fill of the control: one virtual contract per arm switched on. A restart that sees the same fill
        again adds nothing."""
        out: list[dict[str, Any]] = []
        for arm in sorted(self.enabled):
            if any(v.arm == arm and v.paired == trade_id for v in self.trades):
                continue
            v = Mirror(arm, f"{trade_id}-{arm}", trade_id, root, symbol, side, setup, invalidation, next_level,
                       fill, filled_at, best_bid=fill, last_bid=fill)
            self.trades.append(v)
            out.append(self._rec("filled", v, now))
        return out

    def control_decided(self, trade_id: str, reason: str, bid: float | None, ask: float | None, fresh: bool,
                        breakeven: bool, now: dt.datetime) -> list[dict[str, Any]]:
        """The control's first exit decision for the trade, with the quote that decision read (`fresh`: from a live
        quote this poll, never the broker's mark). Only a `time` decision splits; once split, a later call (a retry,
        a restart) changes nothing."""
        out: list[dict[str, Any]] = []
        for v in self.mirrors(trade_id):
            if v.split or v.control_reason:
                continue
            v.control_reason = reason
            if reason != "time":
                continue                    # closes with the control when the control's exit is booked
            mid = mid_of(bid, ask) if fresh else None
            v.split_at, v.split_bid, v.split_ask, v.split_mid = now.isoformat(), bid, ask, mid
            if fresh and bid is not None:
                v.last_bid = bid
                v.best_bid = max(v.best_bid or bid, bid)
            if mid is None:
                v.split = "unknown"
            elif mid <= v.fill + 1e-9:
                v.split = "with-control"
            else:
                v.split = "unit"
                if breakeven and not v.breakeven:
                    v.breakeven, v.breakeven_at = True, now.isoformat()
            out.append(self._rec("split", v, now))
        return out

    def control_safety(self, trade_id: str, reason: str, now: dt.datetime) -> list[dict[str, Any]]:
        """The still-open control decided a safety exit after the split (DEC-0079 point 2): each open unit of the
        trade stops managing itself and waits to close with the control. Only the first such reason counts."""
        out: list[dict[str, Any]] = []
        for v in self.mirrors(trade_id):
            if v.split != "unit" or v.control_safety:
                continue
            v.control_safety = reason
            out.append(self._rec("safety", v, now))
        return out

    def control_closed(self, trade_id: str, reason: str, price: float | None,
                       now: dt.datetime) -> list[dict[str, Any]]:
        """The control's trade was booked closed (or unresolved): every virtual contract that has not become a unit
        closes with it, at the control's price, or at its own last bid if the control has none. A unit closes with it
        too if the control took a safety exit after the split, named by that safety reason."""
        out: list[dict[str, Any]] = []
        for v in self.trades:
            if v.paired != trade_id:
                continue
            if v.control_exit_fill is None and price is not None:
                v.control_exit_fill = price
            if v.state != "open" or (v.split == "unit" and not v.control_safety):
                continue
            if not v.control_reason:
                v.control_reason = reason
            why = v.control_safety or reason or "unknown"
            if price is not None:
                out.append(self._close(v, f"with-control:{why}", price, now))
            else:
                out.append(self._close(v, f"with-control:{why}:last-bid", v.last_bid, now))
        return out

    # ---- each poll ---------------------------------------------------------------------------
    def step(self, now: dt.datetime, quotes: Mapping[str, tuple[float | None, float | None]],
             bars: Mapping[str, Sequence[Bar]], tapes: Mapping[str, Tape]) -> list[dict[str, Any]]:
        """Track the bid of every open virtual contract; manage the units. `quotes`: symbol -> (bid, ask), fresh
        quotes only. Before the split nothing closes here."""
        out: list[dict[str, Any]] = []
        for v in self.trades:
            if v.state != "open":
                continue
            bid, ask = quotes.get(v.symbol, (None, None))
            if bid is not None:
                v.last_bid = bid
                v.best_bid = max(v.best_bid or bid, bid)
            if v.split != "unit" or v.control_safety:
                continue
            be = float(self.exits["breakeven_after_pct"])
            if not v.breakeven and v.best_bid is not None and v.best_bid >= v.fill * (1 + be / 100) - 1e-9:
                v.breakeven, v.breakeven_at = True, now.isoformat()
                out.append(self._rec("breakeven", v, now))
            why = unit_exit(v, now, bid, ask, bars.get(v.root, ()), tapes.get(v.root), self.flatten, self.exits)
            if why is not None:
                out.append(self._close(v, why if bid is not None else f"{why}:last-bid",
                                       bid if bid is not None else v.last_bid, now))
        return out

    def _close(self, v: Mirror, why: str, price: float | None, now: dt.datetime) -> dict[str, Any]:
        v.state, v.exit_fill, v.exit_at, v.exit_reason = "closed", price, now.isoformat(), why
        return self._rec("closed", v, now)
