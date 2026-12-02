"""wt.oms.watched (DEC-0086): before the open every order is an extended-hours limit and no stop rests at the broker;
with the watch off it is MultiOMS again. Behind the real pre-trade guard, on SimBroker."""
from __future__ import annotations

import datetime as dt

from wt.brokers.sim import SimBroker
from wt.oms.multi import MultiPlan, MultiPlanStore
from wt.oms.watched import WatchedOMS
from wt.risk.pretrade import Context, Limits, PreTradeGuard

NOW = dt.datetime(2026, 12, 1, 8, 0, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
LIMITS = Limits(allowlist=frozenset({"ABC"}), max_qty=600, max_notional=5000, max_entries_per_day=6,
                max_orders_per_day=60)


def rig(tmp_path, price=5.80, fill_sells_at=None):
    b = SimBroker()

    def ctx(symbol: str) -> Context:
        return Context(now=NOW, position_qty=sum(p.qty for p in b.positions() if p.symbol == symbol),
                       open_orders=b.open_orders(), kill=False, latched=False, session_open=NOW.replace(hour=7),
                       session_close=NOW.replace(hour=16), entries_today=0, orders_today=0, environ={"MODE": "paper"})

    def sleep(_s):
        if fill_sells_at is not None:
            for o in b.open_orders():
                if o.side == "sell":
                    b.fill(o.client_order_id, fill_sells_at)
    oms = WatchedOMS(b, guard=PreTradeGuard(LIMITS), context=ctx, persist=MultiPlanStore(tmp_path).save,
                     strategy="S", sleep=sleep, sell_timeout_s=1.0, confirm_polls=2, poll_s=0.0,
                     exit_price=lambda s: price)
    return b, oms


def held(b, oms, qty=20):
    p = MultiPlan(date="2026-12-01", strategy="S", symbol="ABC", qty=qty, trigger=5.71, limit=5.81, stop=5.62,
                  target=0.0)
    oms.place_entry(p)
    o = b.orders[p.entry_id]
    assert (o.type, o.extended_hours, o.tif, o.limit_price) == ("limit", True, "day", 5.81)
    b.fill(p.entry_id, 5.75)
    oms.sync(p)
    assert p.state == "in_position"
    return p


def test_the_entry_is_an_extended_limit_and_no_stop_rests(tmp_path):
    b, oms = rig(tmp_path)
    held(b, oms)
    assert [o for o in b.open_orders() if o.side == "sell"] == []
    assert oms.reconcile_all([]) == [] and oms.stop_cover("ABC") == 0


def test_reconcile_places_no_stop_while_watched(tmp_path):
    b, oms = rig(tmp_path)
    p = held(b, oms)
    acts = oms.reconcile_all([p])
    assert not any("protected" in a for a in acts) and b.own_sells("ABC") == []


def test_exits_are_extended_limits_and_a_market_exit_is_priced(tmp_path):
    b, oms = rig(tmp_path, price=5.70, fill_sells_at=5.70)
    p = held(b, oms)
    assert oms.exit_now(p, None, reason="stop", market=True)
    sell = b.orders[p.exit_id]
    assert (sell.type, sell.extended_hours, sell.limit_price) == ("limit", True, 5.70)
    assert p.state == "closed"


def test_no_price_no_exit_sent(tmp_path):
    b, oms = rig(tmp_path, price=None)
    p = held(b, oms)
    assert not oms.exit_now(p, None, reason="stop", market=True)
    assert p.state == "in_position" and b.own_sells("ABC") == []


def test_half_sale_with_no_stop_for_the_rest(tmp_path):
    b, oms = rig(tmp_path, fill_sells_at=5.89)
    p = held(b, oms)
    assert oms.partial_exit(p, 10, 5.85, "first_target") == 10
    assert p.partial_qty == 10 and b.own_sells("ABC") == []
    assert oms.move_stop(p, 5.75) and p.stop == 5.75 and p.initial_stop == 5.62


def test_watch_off_is_multioms(tmp_path):
    b, oms = rig(tmp_path)
    p = held(b, oms)
    oms.watch = False
    oms.ensure_stop(p)
    assert [(o.type, o.tif) for o in b.own_sells("ABC")] == [("stop", "gtc")]


def test_a_plan_it_does_not_watch_keeps_a_resting_stop_and_ordinary_exits(tmp_path):
    b = SimBroker()

    def ctx(symbol):
        return Context(now=NOW, position_qty=sum(p.qty for p in b.positions() if p.symbol == symbol),
                       open_orders=b.open_orders(), kill=False, latched=False, session_open=NOW.replace(hour=7),
                       session_close=NOW.replace(hour=16), entries_today=0, orders_today=0, environ={"MODE": "paper"})
    oms = WatchedOMS(b, guard=PreTradeGuard(LIMITS), context=ctx, persist=MultiPlanStore(tmp_path).save,
                     strategy="S", sleep=lambda _s: None, sell_timeout_s=1.0, confirm_polls=2, poll_s=0.0,
                     exit_price=lambda s: 5.70, watched=lambda p: p.date == "2026-12-01")
    old = MultiPlan(date="2026-11-30", strategy="S", symbol="ABC", qty=20, trigger=5.71, limit=5.81, stop=5.62,
                    target=0.0, filled_qty=20, avg_entry=5.75, state="in_position", entry_counted=True)
    b.pos["ABC"] = __import__("wt.core.types", fromlist=["Position"]).Position("ABC", 20, 5.75)
    assert not oms.watches(old)
    oms.ensure_stop(old)
    assert [(o.type, o.tif) for o in b.own_sells("ABC")] == [("stop", "gtc")]
    assert not oms.exit_now(old, None, reason="adopted_exit", market=True)      # nobody takes it: it times out
    assert [o.type for o in b.own_sells("ABC")] == ["stop"]                     # re-protected with a stop
    sale = next(o for o in b.orders.values() if o.side == "sell" and o.type != "stop")
    assert (sale.type, sale.extended_hours, sale.limit_price) == ("limit", True, 5.70)   # fills before the open


def test_an_exit_never_sent_takes_no_order_id(tmp_path):
    """Fix 9: with no fresh price the watched exit is not sent, and it takes no id, counts toward no cap and joins
    no sell list (before, every refused try spent an id and piled into sell_ids)."""
    b, oms = rig(tmp_path, price=None)
    p = held(b, oms)
    seq = p.seq
    for _ in range(3):
        assert not oms.exit_now(p, None, reason="stop", market=True)
    assert p.seq == seq and p.sell_ids == [] and p.exit_id == "" and p.state == "in_position"
    assert [x[0] for x in p.log].count("exit_not_sent") == 3


def test_a_broker_refused_exit_is_noted_and_its_id_spent(tmp_path):
    from wt.brokers.base import BrokerRejected
    b, oms = rig(tmp_path, price=5.70)
    p = held(b, oms)
    real = b.place

    def refuse(order):
        if order.side == "sell":
            raise BrokerRejected("insufficient qty")
        return real(order)
    b.place = refuse
    seq = p.seq
    assert not oms.exit_now(p, 5.70, reason="stop")
    assert p.seq == seq + 1 and p.sell_ids == [p.exit_id] and p.state == "in_position"
    assert p.log[-2][0] == "exit_rejected" and "insufficient qty" in p.log[-2][-1]


def test_no_blind_market_sale_from_the_open(tmp_path):
    """Fix 3: from 09:30 a watched market exit is sent only on a fresh quote; a halted name waits."""
    b, oms = rig(tmp_path, price=None)
    oms.regular_hours = lambda: True
    p = held(b, oms)
    assert not oms.exit_now(p, None, reason="time_1000", market=True)
    assert b.own_sells("ABC") == [] and p.sell_ids == []
    oms.exit_price = lambda s: 5.70
    oms.exit_now(p, None, reason="time_1000", market=True)
    assert [o.type for o in b.orders.values() if o.side == "sell"] == ["market"]


def test_a_missed_entry_lookup_still_cancels_a_listed_remainder(tmp_path):
    """Review fix 2: get_order missing the working entry is not proof it is gone. The open-orders list decides: a
    listed remainder is cancelled by id, so it cannot buy after the shares were sold."""
    b, oms = rig(tmp_path)
    p = MultiPlan(date="2026-12-01", strategy="S", symbol="ABC", qty=20, trigger=5.71, limit=5.81, stop=5.62,
                  target=0.0)
    oms.place_entry(p)
    b.fill(p.entry_id, 5.75, qty=8)
    oms.sync(p)
    assert p.state == "entry_working" and p.filled_qty == 8
    real = b.get_order
    b.get_order = lambda cid: None if cid == p.entry_id else real(cid)
    oms.cancel_entry_remainder(p)
    assert b.orders[p.entry_id].status.value == "canceled" and p.state == "in_position"


def test_a_listed_remainder_whose_cancel_is_not_confirmed_is_not_called_gone(tmp_path):
    b, oms = rig(tmp_path)
    p = MultiPlan(date="2026-12-01", strategy="S", symbol="ABC", qty=20, trigger=5.71, limit=5.81, stop=5.62,
                  target=0.0)
    oms.place_entry(p)
    b.fill(p.entry_id, 5.75, qty=8)
    oms.sync(p)
    real = b.get_order
    b.get_order = lambda cid: None if cid == p.entry_id else real(cid)
    b.cancel = lambda cid: None                                   # the cancel never lands
    oms.cancel_entry_remainder(p)
    assert p.state == "entry_working" and p.log[-1][0] == "entry_cancel_unconfirmed"
