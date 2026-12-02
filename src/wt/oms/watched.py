"""The order manager for a stop the runner watches (DEC-0086, Gap Hunter v2): no stop order rests at the broker.

Before 09:30 the broker takes limit orders only, and only those marked for extended hours fill. So, while `watch` is
on, everything this manager sends is a limit order with `extended_hours`, time in force day:

  the entry   a limit buy at the plan's limit (the ask plus the lesser of $0.10 and 3%), not a stop-limit;
  an exit     a limit sell at the price the caller gives (the bid less the same pad). An exit asked for "at the
              market" (a path shared with the other rules) is priced by `exit_price(symbol)`; with no price it is
              not sent (GuardRejected), and the runner asks again at its next poll;
  the stop    none is placed or resized, and reconcile does not place one: the runner sells when the bid is at or
              under the plan's stop (`wt.live.setups_live.mom_exit_step`).

Only the plans `watched` names are watched (the runner: today's own v2 plans). Every other plan keeps MultiOMS's
resting GTC stop until a sale is working, and gets it back if the sale misses; its sale is the same extended-hours
limit, so it can leave before the open. From 09:30 (`regular_hours`) an exit asked for at the market is a plain
market sell, sent for a watched plan only on a fresh quote (`exit_price` not None): with none it is not sent
(GuardRejected), so a halted or crossed name is never sold blind.

With `watch` off (after the close, when an open position must keep a resting GTC stop overnight) it is MultiOMS.
Everything else, the order ids, the guard, the confirmed cancels, the part sales, is MultiOMS's.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from wt.core.types import Order
from wt.oms.manager import GuardRejected, TradePlan
from wt.oms.multi import MultiOMS, MultiPlan


class WatchedOMS(MultiOMS):
    """`watched(plan)`: which plans the runner watches (Gap Hunter v2: today's own v2 plans). Any other plan, a
    position held from an earlier day or one adopted as an orphan, is MultiOMS's: a resting GTC stop, reconcile's
    protection and its ordinary exits, so it is never left with no stop."""

    def __init__(self, *args: Any, exit_price: Callable[[str], float | None] | None = None,
                 watched: Callable[[TradePlan], bool] | None = None,
                 regular_hours: Callable[[], bool] | None = None, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self.watch = True
        self.exit_price = exit_price
        self.watched = watched
        self.regular_hours = regular_hours

    def watches(self, p: TradePlan | None) -> bool:
        return self.watch and p is not None and (self.watched is None or bool(self.watched(p)))

    def _entry_order(self, p: TradePlan) -> Order:
        if not self.watches(p):
            return super()._entry_order(p)
        return Order(p.entry_id, p.symbol, "buy", p.qty, "limit", limit_price=round(p.limit, 2), tif="day",
                     extended_hours=True)

    def _sell_order(self, p: TradePlan, cid: str, qty: int, limit_price: float | None, market: bool) -> Order:
        """While the watch is on, every exit is an extended-hours limit at the given price (or the bid less the pad):
        a plain market order cannot fill before the open. Watched or not decides only the stop, never the sale."""
        if not self.watch or (market and self.regular_hours is not None and self.regular_hours()):
            # A market order fills from 09:30. For a watched plan it is sent only on a fresh quote that shows the name
            # trading: with none (a halt, a crossed or stale quote) a market sell would sell blind, so it waits.
            if self.watch and self.watches(p) and self.exit_price is not None and self.exit_price(p.symbol) is None:
                raise GuardRejected("a watched market exit needs a fresh quote (none: halted or stale)")
            return super()._sell_order(p, cid, qty, limit_price, market)
        px = limit_price
        if market or px is None:
            px = self.exit_price(p.symbol) if self.exit_price is not None else None
        if px is None or px <= 0:
            raise GuardRejected("a watched exit needs a limit price (no fresh bid)")
        return Order(cid, p.symbol, "sell", qty, "limit", limit_price=round(px, 2), tif="day", extended_hours=True)

    def ensure_stop(self, p: TradePlan) -> None:
        if not self.watches(p):
            super().ensure_stop(p)

    def _place_stop(self, p: MultiPlan, qty: int) -> None:
        if not self.watches(p):
            super()._place_stop(p, qty)

    def move_stop(self, p: MultiPlan, new_stop: float) -> bool:
        """A watched stop moves in the plan only (nothing rests to replace)."""
        if not self.watches(p):
            return super().move_stop(p, new_stop)
        new_stop = round(float(new_stop), 2)
        if p.state != "in_position" or new_stop <= p.stop + 1e-9:
            return False
        if p.stop0 is None:
            p.stop0 = p.stop
        self._note(p, "stop_moved", p.stop, new_stop, "watched")
        p.stop = new_stop
        self._persist(p)
        return True
