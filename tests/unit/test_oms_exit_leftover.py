"""An exit whose cancel was never confirmed, the order reconcile cancels excess sells in, and a stop refused right
after the fill (audit 2026-11-28, OMS items)."""
from __future__ import annotations

import pytest

from wt.brokers.base import BrokerRejected
from wt.brokers.sim import SimBroker
from wt.core.ids import coid
from wt.core.types import Order, OrderStatus
from wt.oms.manager import TradePlan

from test_oms_faults import filled_plan, mk, plan


def stuck_exit(b: SimBroker, oms, p: TradePlan) -> str:
    """A limit exit that does not fill, and whose cancel the broker leaves pending (never confirmed)."""
    real = b.cancel
    stuck: set[str] = set()

    def cancel(cid: str) -> None:
        if cid in stuck:
            return                                  # pending_cancel: still live, still able to fill
        real(cid)
    b.cancel = cancel
    orig_next = oms._next_id

    def next_id(pl, kind):
        cid = orig_next(pl, kind)
        if kind.startswith("exit-") and not stuck:
            stuck.add(cid)
        return cid
    oms._next_id = next_id
    assert oms.exit_now(p, 251.8, "eod_flatten") is False
    oms._next_id = orig_next
    assert p.state == "exiting" and "exit_cancel_unconfirmed" in str(p.log[-1])
    exit_id = p.exit_id
    assert b.get_order(exit_id).status == OrderStatus.ACCEPTED
    stuck.clear()                                   # from now on the broker honours a cancel
    return exit_id


def resting_sells(b: SimBroker) -> list[tuple[str, int]]:
    return sorted((o.type, o.qty - o.filled_qty) for o in b.open_orders() if o.side == "sell")


def test_a_later_exit_cancels_the_unconfirmed_earlier_one_instead_of_failing_on_the_guard():
    b, oms, _ = mk(guard=True)
    p = filled_plan(b, oms)
    old = stuck_exit(b, oms, p)
    oms.exit_now(p, None, "eod_market", market=True)   # the next exit step: must not raise GuardRejected
    assert b.get_order(old).status == OrderStatus.CANCELED
    assert resting_sells(b) == [("stop", 4)]           # its market sell timed out unfilled: the stop is back


def test_a_later_exit_waits_while_the_earlier_exit_still_cannot_be_cancelled():
    b, oms, _ = mk(guard=True)
    p = filled_plan(b, oms)
    old = stuck_exit(b, oms, p)
    b.cancel = lambda cid: None                     # still pending
    assert oms.exit_now(p, None, "eod_market", market=True) is False
    assert "exit_deferred" in str(p.log[-1]) and "earlier exit" in str(p.log[-1])
    assert [o.client_order_id for o in b.open_orders()] == [old]     # no second sell on top of it


def test_reconcile_cancels_a_leftover_exit_and_puts_the_stop_back():
    b, oms, _ = mk(guard=True)
    p = filled_plan(b, oms)
    old = stuck_exit(b, oms, p)
    acts = oms.reconcile({"QQQM"}, {}, plan=p)
    assert not any(a.startswith("UNPROTECTED") for a in acts)
    assert b.get_order(old).status == OrderStatus.CANCELED
    assert p.state == "in_position" and resting_sells(b) == [("stop", 4)]


def test_reconcile_flags_a_leftover_exit_it_cannot_cancel():
    b, oms, _ = mk(guard=True)
    p = filled_plan(b, oms)
    stuck_exit(b, oms, p)
    b.cancel = lambda cid: None
    acts = oms.reconcile({"QQQM"}, {}, plan=p)
    assert any(a.startswith("UNPROTECTED QQQM: exit") for a in acts)
    assert p.state == "exiting"


def test_reconcile_cancels_a_non_stop_before_the_stop_when_sells_exceed_the_position():
    b, oms, _ = mk()
    p = filled_plan(b, oms)                         # a 4-lot stop rests on a 4-lot position
    seq = 100
    while (cid := coid("2026-09-30", "B", "QQQM", "extra", seq)) > p.stop_id:
        seq += 1                                    # an id that sorts below the stop's: the old order kept the limit
    b.place(Order(cid, "QQQM", "sell", 4, "limit", limit_price=252.0, tif="day"))
    acts = oms.reconcile({"QQQM"}, {}, plan=p)
    assert any("excess sell" in a and cid in a for a in acts)
    assert b.get_order(p.stop_id).status == OrderStatus.ACCEPTED
    assert resting_sells(b) == [("stop", 4)]


def test_a_stop_refused_right_after_the_fill_still_moves_the_plan_into_position():
    b, oms, entries = mk()
    p = plan()
    oms.place_entry(p)
    b.fill(p.entry_id, 250.05)
    real = b.place

    def place(o: Order) -> Order:
        if o.type == "stop":
            raise BrokerRejected("stop price above the market")
        return real(o)
    b.place = place
    with pytest.raises(BrokerRejected):
        oms.sync(p)
    assert p.state == "in_position" and entries == [p.trade_id]
    b.place = real
    oms.sync(p)
    oms.reconcile({"QQQM"}, {}, plan=p)             # the next loop protects it
    assert resting_sells(b) == [("stop", 4)]


def test_a_leftover_exit_the_lookup_misses_but_the_list_shows_is_cancelled_not_forgotten():
    b, oms, _ = mk(guard=True)
    p = filled_plan(b, oms)
    old = stuck_exit(b, oms, p)
    real_get = b.get_order
    b.get_order = lambda cid: None if cid == old else real_get(cid)     # the lookup lags; the list shows it
    acts = oms.reconcile({"QQQM"}, {}, plan=p)
    assert any(a.startswith(f"UNPROTECTED QQQM: exit {old}") for a in acts)
    assert p.state == "exiting"                     # still known as resting: the next loop looks again
    b.get_order = real_get                          # the cancel sent above has gone through
    acts = oms.reconcile({"QQQM"}, {}, plan=p)
    assert p.state == "in_position" and resting_sells(b) == [("stop", 4)]


def test_an_exit_that_never_reached_the_broker_does_not_hold_the_plan():
    b, oms, _ = mk(guard=True)
    p = filled_plan(b, oms)
    b.cancel(p.stop_id)                             # a crash between the stop cancel and the exit submit
    p.exit_id, p.state = "never-sent", "exiting"
    oms.reconcile({"QQQM"}, {}, plan=p)
    assert p.state == "in_position" and resting_sells(b) == [("stop", 4)]
