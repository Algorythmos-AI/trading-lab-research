"""wt.live.runner_s in Gap Hunter v2 mode (HYP-0076, DEC-0086), replayed on synthetic pre-market days.

The runner's own loop, gates, scan, entries, watched exits and order manager run unchanged; the replay harness supplies
the clock, the data as of the clock (bars, quotes, trades and snapshots from 04:00) and a broker that fills only
extended-hours limit orders before the open. Prices are made up; no market data is read.
"""
from __future__ import annotations

import json

import pandas as pd
import pytest
from mom_bars import m1_rows, m2_rows
from spec_bars import minute_bars
from test_runner_s import DAY, KEYS, NEXT, PREV, at, events, journal, one
from test_runner_s import env as env  # noqa: F401 — the shared state fixture

from wt.live import runner_s
from wt.live import setups_live as sl
from wt.live.replay import BarFillBroker, ReplayClock, ReplayREST, Tape
from wt.risk.virtual_account import VirtualAccount

pytestmark = pytest.mark.replay

SESS = {PREV: ("09:30", "16:00"), DAY: ("09:30", "10:30"), NEXT: ("09:30", "16:00")}
PRE = [(4.90, 4.92, 4.88, 4.90, 1_000)] * 180                  # 04:00-06:59, under +30% on the 4.00 close


def path(bar_t: pd.Timestamp, o: float, h: float, low: float, c: float) -> list[tuple[pd.Timestamp, float]]:
    """A minute's trades every five seconds: the open, then the high, then the low, then the close."""
    px = [o] * 4 + [h] * 4 + [low] * 3 + [c]
    return [(bar_t + pd.Timedelta(seconds=5 * k), p) for k, p in enumerate(px)]


def tape_of(rows_from: dict[str, list[tuple]], spread: float = 0.02, start: str = "07:00",
            daily_high: float = 4.01) -> Tape:
    """Today's bars: the flat pre-market, then `rows_from` rows from `start`, then flat to 10:30 at the last price."""
    (sym, rows), = rows_from.items()
    lead = PRE + [(4.95, 4.97, 4.93, 4.95, 1_000)] * ((pd.Timestamp(f"2024-01-01 {start}") -
                                                      pd.Timestamp("2024-01-01 07:00")).seconds // 60)
    last = rows[-1][3]
    rows = lead + list(rows)
    rows += [(last, last + 0.005, last - 0.005, last, 5_000)] * (390 - len(rows))
    today = minute_bars(rows, start_et="04:00", day=str(DAY))
    prev = minute_bars([(4.0, 4.01, 3.99, 4.0, 2_000)] * 390, day=str(PREV))
    trades = [x for r in today.itertuples() for x in path(r.t, r.o, r.h, r.l, r.c)]
    tr = pd.DataFrame(trades, columns=["t", "p"])
    q = pd.DataFrame({"t": tr.t, "bp": tr.p - spread / 2, "ap": tr.p + spread / 2})
    news = [{"created_at": pd.Timestamp(f"{PREV} 18:00", tz="America/New_York").tz_convert("UTC").isoformat(),
             "symbols": [sym], "headline": "Company provides a business update"}]    # fresh news (DEC-0088 rule d)
    return Tape({sym: pd.concat([prev, today], ignore_index=True)}, {sym: q}, trades={sym: tr}, news=news,
                daily={sym: daily_of(daily_high)})


def daily_of(high: float = 4.01) -> pd.DataFrame:
    """260 prior sessions flat at 4.00 (the previous close), highs at `high`: blue sky over the v2 entries by default."""
    days = pd.bdate_range(end=str(PREV), periods=260)
    t = [pd.Timestamp(f"{d.date()} 00:00", tz="America/New_York").tz_convert("UTC") for d in days]
    return pd.DataFrame({"t": t, "o": 4.0, "h": high, "l": 3.99, "c": 4.0, "v": 1_000_000.0})


@pytest.fixture
def v2(env, monkeypatch):  # noqa: F811
    """HYP-0076 switched on, a universe of one name with a 4M float and no SEC filer number, not foreign; the tape has
    one fresh news item the evening before."""
    monkeypatch.setattr(runner_s, "switched_on", lambda: frozenset({"HYP-0076"}))
    monkeypatch.setattr(runner_s, "mom_foreign", lambda: frozenset())
    monkeypatch.setattr(runner_s, "mom_inputs", lambda: (["ABC"], lambda s, d, f: 4_000_000.0, lambda s: None))
    return env


def session(tape: Tape, start=(6, 55)):
    clock = ReplayClock(at(*start))
    broker = BarFillBroker(clock, tape, SESS)
    runner_s.run(DAY, poll_s=10.0, broker=broker, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS)
    return broker


def preload(*rows: dict) -> None:
    for r in rows:
        runner_s.log(r.pop("event"), **r)


def closed_trade(code: str, entry: float, exit_: float, qty: int, n: int) -> list[dict]:
    tid = f"{DAY}-S-OLD-{n}"
    return [{"event": "entry_filled", "trade_id": tid, "symbol": "OLD", "qty": qty, "price": entry, "code": code},
            {"event": "trade_closed", "trade_id": tid, "day": str(DAY), "trial": "HYP-0076", "symbol": "OLD",
             "entry": entry, "exit": exit_, "qty": qty, "R": (exit_ - entry) / 0.1, "origin": "entry",
             "reason": "x", "code": code}]


M1_BREAK = (5.67, 5.73, 5.66, 5.72, 40_000)                     # 07:46: trades through the 5.71 trigger, not
#                                                                 so far that it is over EMA9 + 2 ATR (about 5.739)


def m1_day(after: list[tuple]) -> list[tuple]:
    return m1_rows() + [M1_BREAK] + after


def flat_and_watched(b: BarFillBroker, rows: list[dict], market_from_open: bool = False) -> None:
    assert not [p for p in b.positions() if p.qty]
    for o in b.orders.values():                                                       # no stop; no market order
        if market_from_open and o.type == "market":                                   # but the 10:00 one, from 09:30
            assert o.side == "sell" and b.placed_at[o.client_order_id] >= pd.Timestamp(at(9, 30))
            continue
        assert o.extended_hours and o.type == "limit"
    assert not events(rows, "unprotected") and not events(rows, "execution_stop")
    for fault in ("watch_blind", "mom_scan_failed", "mom_price_failed"):
        assert not events(rows, fault), fault


def test_first_pullback_then_half_off_and_the_trail(v2):
    after = [(5.80, 6.05, 5.90, 6.02, 80_000), (6.02, 6.15, 6.00, 6.12, 60_000), (6.12, 6.14, 5.95, 5.97, 60_000)]
    b = session(tape_of({"ABC": m1_day(after)}))
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    assert placed["code"] == "m1" and placed["rank"] == 1 and placed["trigger"] == 5.71 and placed["stop"] == 5.62
    assert "07:46:00" in placed["signal_t"] and placed["size"] == 0.5                  # first trade: half
    ask = placed["nbbo"][1]
    assert ask > placed["trigger"]                                     # the size is the ask's, not the trigger's
    assert placed["qty"] == sl.mom_shares(600.0, 0.5, ask, 5.62, placed["limit"], 600.0, 600, 600.0)
    filled, closed = one(rows, "entry_filled"), one(rows, "trade_closed")
    assert filled["code"] == "m1" and closed["trial"] == "HYP-0076"
    part = one(rows, "partial_filled")
    assert part["reason"] == "first_target" and part["qty"] == filled["qty"] // 2
    assert closed["reason"] == "under_prior_low" and closed["R"] > 0
    assert one(rows, "stop_moved")["stop"] == pytest.approx(filled["price"])
    # EXP-0059's execution fields: broker fill times, fills and slippage against the decision quote
    assert placed["cash_capped"] is False and placed["last_age_s"] is not None
    assert filled["filled_at"] and filled["slip_c"] == pytest.approx((filled["price"] - ask) * 100, abs=1e-6)
    assert part["fill_qty"] == part["qty"] and part["fill_price"] and part["filled_at"]
    assert [leg["kind"] for leg in closed["legs"]] == ["half", "exit"]
    assert all(leg["filled_at"] and "slip_c" in leg and "slip_r" in leg for leg in closed["legs"])
    assert one(rows, "pdt_state")["daytrade_count"] is None
    scans = events(rows, "mom_scan")
    assert scans and all("symbol" not in json.dumps(r.get("candidates")) for r in scans)
    flat_and_watched(b, rows)


def test_a_stop_on_the_bid(v2):
    b = session(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}))
    rows = journal(v2)
    closed = one(rows, "trade_closed")
    assert closed["reason"] == "stop" and closed["R"] < 0
    assert one(rows, "exit_signal")["reason"] == "stop"
    flat_and_watched(b, rows)


def test_a_level_break(v2):
    after = [(5.48, 5.56, 5.47, 5.54, 70_000), (5.54, 5.55, 5.40, 5.42, 50_000)]
    b = session(tape_of({"ABC": m2_rows() + after}))
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    assert placed["code"] == "m2" and placed["trigger"] == 5.51 and placed["stop"] == 5.45
    assert one(rows, "trade_closed")["reason"] == "stop"
    flat_and_watched(b, rows)


def test_flat_by_ten(v2):
    creep = [(5.74 + 0.004 * i, 5.76 + 0.004 * i, 5.73 + 0.004 * i, 5.75 + 0.004 * i, 20_000) for i in range(44)]
    b = session(tape_of({"ABC": m1_day(creep)}, start="08:30"))
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    assert "09:16:00" in placed["signal_t"]
    closed = one(rows, "trade_closed")
    assert closed["reason"] == "time_1000"
    assert one(rows, "exit_signal")["reason"] == "time_1000"
    esc = one(rows, "exit_escalation")                                       # 10:00: a market sell at once
    assert esc["how"] == "market" and esc["reason"] == "time_1000"
    assert [o.type for o in b.orders.values() if o.side == "sell"] == ["market"]
    flat_and_watched(b, rows, market_from_open=True)


def test_a_spread_refusal(v2):
    b = session(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}, spread=0.30))
    rows = journal(v2)
    assert not events(rows, "entry_placed")
    assert any(r["failed"].get("spread") for r in events(rows, "mom_scan"))
    assert not b.orders


def test_the_give_back_stop(v2):
    preload(*closed_trade("m1", 5.0, 5.2, 40, 1), *closed_trade("m2", 5.0, 4.9, 45, 2))   # +8, then -4.50 of 6 a R
    b = session(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}))
    rows = journal(v2)
    assert not events(rows, "entry_placed") and not b.orders
    assert events(rows, "mom_day_block")[0]["why"] == "give_back"


def test_the_settled_cash_cap(v2):
    va = VirtualAccount(settled_cash=40.0)                                  # under the 1%-risk size of about 10
    runner_s.VA_PATH.parent.mkdir(parents=True, exist_ok=True)
    va.save(runner_s.VA_PATH)
    b = session(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}))
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    assert placed["qty"] == int(40.0 // placed["limit"])
    assert placed["qty"] < sl.mom_shares(600.0, 0.5, 5.71, 5.62, placed["limit"], 600.0, 600, 600.0)
    assert placed["cash_capped"] is True
    flat_and_watched(b, rows)


def test_an_unknown_float_trades_at_half_size(v2, monkeypatch):
    monkeypatch.setattr(runner_s, "mom_inputs", lambda: (["ABC"], lambda s, d, f: None, lambda s: None))
    preload(*closed_trade("m1", 5.0, 5.1, 30, 1))                           # a winner today: no other halving
    b = session(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}))
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    assert placed["size"] == 0.5
    full = sl.mom_shares(600.0, 1.0, 5.71, 5.62, placed["limit"], 600.0, 600, 600.0)
    assert placed["qty"] < full
    decided = next(r for r in events(rows, "mom_scan") if r["candidates"])
    assert [c["size"] for c in decided["candidates"]] == [0.5]
    flat_and_watched(b, rows)


def test_no_entry_before_seven_and_nothing_sent_unextended(v2):
    rows_ = m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])
    session(tape_of({"ABC": rows_}))
    rows = journal(v2)
    minutes = [r["minute"] for r in events(rows, "mom_scan")]
    assert minutes[0] == "07:00" and max(minutes) < "10:00"


def test_a_restart_in_a_trade_resumes_its_watched_exit(v2):
    from wt.live.replay import ReplayCrash
    after = [(5.80, 6.05, 5.90, 6.02, 80_000), (6.02, 6.15, 6.00, 6.12, 60_000), (6.12, 6.14, 5.95, 5.97, 60_000)]
    tape = tape_of({"ABC": m1_day(after)})
    clock = ReplayClock(at(6, 55), crash_at=at(7, 47, 45))            # after the half, before the trail exit
    broker = BarFillBroker(clock, tape, SESS)
    with pytest.raises(ReplayCrash):
        runner_s.run(DAY, poll_s=10.0, broker=broker, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                     sleep_fn=clock.sleep, environ=KEYS)
    clock2 = ReplayClock(at(7, 48))
    broker._rc = clock2
    clock2.hooks.insert(0, broker.advance)
    runner_s.run(DAY, poll_s=10.0, broker=broker, rest=ReplayREST(clock2, tape, SESS), now_fn=clock2.now,
                 sleep_fn=clock2.sleep, environ=KEYS)
    rows = journal(v2)
    assert len(events(rows, "entry_placed")) == 1 and len(events(rows, "partial_filled")) == 1
    assert one(rows, "trade_closed")["reason"] == "under_prior_low"
    flat_and_watched(broker, rows)


def test_a_position_it_did_not_open_keeps_a_resting_stop_on_a_v2_day(v2):
    from wt.core.types import Position
    tape = tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])})
    old = minute_bars([(9.0, 9.02, 8.98, 9.0, 5_000)] * 390, start_et="04:00", day=str(DAY))
    tape.bars["OLD"] = old
    tape.quotes["OLD"] = pd.DataFrame({"t": old.t, "bp": 8.99, "ap": 9.01})
    clock = ReplayClock(at(6, 55))
    broker = BarFillBroker(clock, tape, SESS)
    broker.pos["OLD"] = Position("OLD", 10, 9.0)                              # found at arming: not this desk's plan
    runner_s.run(DAY, poll_s=10.0, broker=broker, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS)
    rows = journal(v2)                                                        # no `unprotected`, no execution stop
    assert one(rows, "adopted_orphan")["symbol"] == "OLD"
    old_orders = [o for o in broker.orders.values() if o.symbol == "OLD"]
    assert any(o.type == "stop" and o.tif == "gtc" for o in old_orders)       # MultiOMS's stop, not a watched one
    assert not [p for p in broker.positions() if p.qty]


def test_an_adopted_position_leaves_with_one_extended_limit_before_the_open_not_a_cycle(v2):
    from wt.core.types import Position
    tape = tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])})
    old = minute_bars([(9.0, 9.02, 8.98, 9.0, 5_000)] * 390, start_et="04:00", day=str(DAY))
    tape.bars["OLD"] = old
    tape.quotes["OLD"] = pd.DataFrame({"t": old.t, "bp": 8.99, "ap": 9.01})
    clock = ReplayClock(at(6, 55))
    broker = BarFillBroker(clock, tape, SESS)
    broker.pos["OLD"] = Position("OLD", 10, 9.0)
    runner_s.run(DAY, poll_s=10.0, broker=broker, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS)
    sells = [o for o in broker.orders.values() if o.symbol == "OLD" and o.side == "sell" and o.type != "stop"]
    stops = [o for o in broker.orders.values() if o.symbol == "OLD" and o.type == "stop"]
    assert len(sells) == 1 and sells[0].type == "limit" and sells[0].extended_hours      # one sale, not a cycle
    assert len(stops) == 1                                                                 # never cancelled and put back
    sold = next(f for f in broker.fills if f.symbol == "OLD" and f.side == "sell")
    assert sold.t < pd.Timestamp(at(9, 30))                                                # out before the open



class SlowSells(BarFillBroker):
    """A broker whose book takes no sell before `fills_from`: every exit try misses until then."""
    fills_from = None

    def _fill(self, o, t, price, qty, rule, bar=None):
        if o.side == "sell" and self.fills_from is not None and pd.Timestamp(self._rc.now()) < self.fills_from:
            return
        super()._fill(o, t, price, qty, rule, bar)


def test_a_pre_market_exit_that_misses_widens_three_times_and_pages(v2):
    from wt.ops.alerts import Pager  # noqa: F401 — the runner's own pager, fed a capturing sink
    sent = []

    class Sink:
        def fire(self, key, title, message, priority=3, **kw):
            sent.append((key, title, message))
            return True

        def once_per_day(self, key, title, message, priority=3, **kw):
            return self.fire(key, title, message, priority)

        def resolve(self, *a, **kw):
            return True
    tape = tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)] + [(5.58, 5.59, 5.57, 5.58, 20_000)] * 20)})
    clock = ReplayClock(at(6, 55))
    b = SlowSells(clock, tape, SESS)
    b.fills_from = pd.Timestamp(at(8, 0))
    runner_s.run(DAY, poll_s=10.0, broker=b, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS, alerts=Sink())
    rows = journal(v2)
    sells = sorted((o for o in b.orders.values() if o.side == "sell"), key=lambda o: b.placed_at[o.client_order_id])
    pads = [o.limit_price for o in sells]
    assert len(sells) >= 4 and all(o.type == "limit" and o.extended_hours for o in sells)
    assert pads[0] > pads[1] > pads[2]                                     # 1x, 2x, 3x the pad under the bid
    assert [r["pad_k"] for r in events(rows, "exit_escalation")][:2] == [2, 3]
    assert [r["misses"] for r in events(rows, "exit_missed")][:3] == [1, 2, 3]
    assert [k for k, _, _ in sent].count("paper-s:exit-missed") == 1
    assert all("ABC" not in title + message for _, title, message in sent)  # pages stay symbol-free
    assert one(rows, "trade_closed")["exit_misses"] >= 3
    assert not [p for p in b.positions() if p.qty]


def test_the_pdt_guard_refuses_a_fourth_day_trade_but_never_an_exit(v2):
    tape = tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])})
    clock = ReplayClock(at(6, 55))
    b = BarFillBroker(clock, tape, SESS, cash=10_000.0)
    b.daytrade_count = 3                                                    # a 4th day trade could be refused
    runner_s.run(DAY, poll_s=10.0, broker=b, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS)
    rows = journal(v2)
    assert not events(rows, "entry_placed") and not b.orders
    assert one(rows, "pdt_guard")["daytrade_count"] == 3
    assert any("pdt_guard" in r["blockers"] for r in events(rows, "signal_blocked"))
    assert one(rows, "pdt_state")["equity_under_25k"] is True

    # the same day with two counted: the entry is taken; the count reaching three after the fill never holds the exit
    v2.joinpath("live", "smallcap_journal.jsonl").unlink()
    clock = ReplayClock(at(6, 55))
    b = BarFillBroker(clock, tape, SESS, cash=10_000.0)
    b.daytrade_count = 2
    clock.hooks.append(lambda now: setattr(b, "daytrade_count", 3) if any(f.side == "buy" for f in b.fills) else None)
    runner_s.run(DAY, poll_s=10.0, broker=b, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS)
    rows = journal(v2)
    assert one(rows, "entry_placed") and one(rows, "trade_closed")["reason"] == "stop"
    assert not [p for p in b.positions() if p.qty]


def test_no_entry_under_a_prior_daily_high(v2):
    b = session(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}, daily_high=5.80))
    rows = journal(v2)
    assert not events(rows, "entry_placed") and not b.orders                 # DEC-0088 rule a, on the daily chart
    assert any(c.get("m1", {}).get("why") == "no_room" for r in events(rows, "mom_scan") for c in r["candidates"])


def test_foreign_classification_reuses_the_first_read_and_never_turns_unknown_into_domestic(monkeypatch, tmp_path):
    from wt.data import universe as uni
    monkeypatch.setattr(uni, "ASSETS", tmp_path / "missing.parquet")
    monkeypatch.setattr(runner_s, "_MOM_FOREIGN", [frozenset({"F"})])
    assert runner_s.mom_foreign() == frozenset({"F"})                       # the classification of the first read
    monkeypatch.setattr(runner_s, "_MOM_FOREIGN", [None])
    assert runner_s.mom_foreign() is None                                   # unreadable: unknown, sized as foreign
