"""Extended-hours orders (DEC-0086): the paper adapter sends `extended_hours` on a limit order with tif day or gtc, and
refuses it on any other order without sending anything, as the broker would. No network: the client is a fake."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from wt.brokers import alpaca_paper
from wt.brokers.alpaca_paper import AlpacaPaperBroker
from wt.brokers.base import BrokerRejected
from wt.brokers.sim import SimBroker
from wt.core.types import Order
from wt.oms.manager import _same


class FakeClient:
    def __init__(self) -> None:
        self.sent: list = []

    def submit_order(self, req):
        self.sent.append(req)
        return SimpleNamespace(client_order_id=req.client_order_id, symbol=req.symbol, side=req.side, qty=req.qty,
                               order_type=SimpleNamespace(value=req.type.value),
                               limit_price=getattr(req, "limit_price", None), stop_price=getattr(req, "stop_price", None),
                               time_in_force=req.time_in_force, status=SimpleNamespace(value="new"), filled_qty=0,
                               filled_avg_price=None, id="b1", extended_hours=getattr(req, "extended_hours", None))


@pytest.fixture
def broker(monkeypatch):
    monkeypatch.setattr(alpaca_paper, "assert_paper_env", lambda: None)
    b = object.__new__(AlpacaPaperBroker)
    b.c = FakeClient()
    return b


def test_a_limit_order_carries_extended_hours(broker):
    got = broker.place(Order("c1", "ABC", "buy", 10, "limit", limit_price=5.0, tif="day", extended_hours=True))
    assert broker.c.sent[0].extended_hours is True
    assert got.extended_hours is True


def test_a_plain_limit_order_does_not_ask_for_extended_hours(broker):
    broker.place(Order("c1", "ABC", "sell", 10, "limit", limit_price=5.0, tif="day"))
    assert not broker.c.sent[0].extended_hours


@pytest.mark.parametrize("kind,tif", [("market", "day"), ("stop", "gtc"), ("stop_limit", "day"), ("limit", "ioc")])
def test_extended_hours_on_anything_else_is_refused_unsent(broker, kind, tif):
    o = Order("c1", "ABC", "sell", 10, kind, limit_price=5.0, stop_price=4.9, tif=tif, extended_hours=True)
    with pytest.raises(BrokerRejected):
        broker.place(o)
    assert broker.c.sent == []


def test_the_sim_broker_refuses_the_same_orders():
    b = SimBroker()
    with pytest.raises(BrokerRejected):
        b.place(Order("c1", "ABC", "sell", 10, "stop", stop_price=4.9, tif="gtc", extended_hours=True))
    assert b.place(Order("c2", "ABC", "buy", 10, "limit", limit_price=5.0, extended_hours=True)).extended_hours


def test_a_resolved_submit_must_match_on_extended_hours():
    a = Order("c1", "ABC", "buy", 10, "limit", limit_price=5.0, extended_hours=True)
    assert _same(a, Order("c1", "ABC", "buy", 10, "limit", limit_price=5.0, extended_hours=True))
    assert not _same(a, Order("c1", "ABC", "buy", 10, "limit", limit_price=5.0))
