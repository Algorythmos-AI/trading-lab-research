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


class Sink:
    """A capturing alert sink for the runner's own pager."""

    def __init__(self):
        self.sent, self.resolved = [], []

    def fire(self, key, title, message, priority=3, **kw):
        self.sent.append((key, title, message))
        return True

    def once_per_day(self, key, title, message, priority=3, **kw):
        return self.fire(key, title, message, priority)

    def resolve(self, key, *a, **kw):
        self.resolved.append(key)
        return True


def test_a_pre_market_exit_that_misses_widens_three_times_and_pages(v2):
    sink = Sink()
    sent = sink.sent
    tape = tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)] + [(5.58, 5.59, 5.57, 5.58, 20_000)] * 20)})
    clock = ReplayClock(at(6, 55))
    b = SlowSells(clock, tape, SESS)
    b.fills_from = pd.Timestamp(at(8, 0))
    runner_s.run(DAY, poll_s=10.0, broker=b, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS, alerts=sink)
    rows = journal(v2)
    sells = sorted((o for o in b.orders.values() if o.side == "sell"), key=lambda o: b.placed_at[o.client_order_id])
    pads = [o.limit_price for o in sells]
    assert len(sells) >= 4 and all(o.type == "limit" and o.extended_hours for o in sells)
    assert pads[0] > pads[1] > pads[2]                                     # 1x, 2x, 3x the pad under the bid
    assert [r["pad_k"] for r in events(rows, "exit_escalation")][:2] == [2, 3]
    assert [r["misses"] for r in events(rows, "exit_missed")][:3] == [1, 2, 3]
    assert [k for k, _, _ in sent if k.startswith("paper-s:exit-missed:")] == [f"paper-s:exit-missed:1:{DAY}"]
    assert all("ABC" not in title + message for _, title, message in sent)  # pages stay symbol-free
    assert one(rows, "trade_closed")["exit_misses"] >= 3
    assert f"paper-s:exit-missed:1:{DAY}" in sink.resolved                 # fix 4: resolved when the exit filled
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
    assert one(rows, "pdt_state")["account_equity_under_25k"] is True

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


# ---- the execution fixes of 2026-12-02 (one test each; every one fails on the code before them) ----------------------
def run_with(tape, broker_cls=BarFillBroker, start=(6, 55), alerts=None, clock=None, **kw):
    clock = clock or ReplayClock(at(*start))
    b = broker_cls(clock, tape, SESS, **kw)
    runner_s.run(DAY, poll_s=10.0, broker=b, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS, alerts=alerts)
    return b


def reshape(tape, sym, start, end, quotes=None, trades=True, bars=False):
    """Drop `sym`'s quotes (and trades, and bars) in [start, end); add `quotes` rows (t, bp, ap) in their place."""
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    q = tape.quotes[sym]
    q = q[(q.t < lo) | (q.t >= hi)]
    if quotes:
        q = pd.concat([q, pd.DataFrame(quotes, columns=["t", "bp", "ap"]).assign(t=lambda d: pd.to_datetime(d.t, utc=True))])
    tape.quotes[sym] = q.sort_values("t").reset_index(drop=True)
    if trades:
        tr = tape.trades[sym]
        tape.trades[sym] = tr[(tr.t < lo) | (tr.t >= hi)].reset_index(drop=True)
    if bars:
        bb = tape.bars[sym]
        tape.bars[sym] = bb[(bb.t < lo) | (bb.t >= hi)].reset_index(drop=True)


def test_fix1_the_entry_is_decided_on_the_clock_after_the_scan(v2, monkeypatch):
    from wt.live import scan_s
    clock = ReplayClock(at(6, 55))
    orig = scan_s.MomScanner.minute

    def slow(self, now, end=None):
        clock.t += pd.Timedelta(seconds=30).to_pytimedelta()          # a scan that takes 30 s
        return orig(self, now, end)
    monkeypatch.setattr(scan_s.MomScanner, "minute", slow)
    b = run_with(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}), clock=clock)
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    sent = b.placed_at[next(o.client_order_id for o in b.orders.values() if o.side == "buy")]
    assert pd.Timestamp(placed["expires"]) - sent == pd.Timedelta(seconds=sl.ENTRY_LIFE_S)


class HalfFill(BarFillBroker):
    """Fills half of a buy and never the rest."""

    def _fill(self, o, t, price, qty, rule, bar=None):
        if o.side == "buy":
            if o.filled_qty:
                return
            qty = max(qty // 2, 1)
        super()._fill(o, t, price, qty, rule, bar)


def test_fix2_a_part_filled_entry_is_stopped_out_before_it_expires(v2, monkeypatch):
    monkeypatch.setattr(sl, "ENTRY_LIFE_S", 120.0)                      # the stop comes inside the entry's life
    b = run_with(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}), broker_cls=HalfFill)
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    cancelled = one(rows, "entry_cancelled")
    assert cancelled["why"] == "stop" and 0 < cancelled["filled"] < placed["qty"]
    assert one(rows, "trade_closed")["reason"] == "stop"
    sell = next(o for o in b.orders.values() if o.side == "sell")
    assert b.placed_at[sell.client_order_id] < pd.Timestamp(placed["expires"])
    flat_and_watched(b, rows)


def test_fix3_no_blind_market_sale_at_ten_while_halted(v2):
    creep = [(5.74 + 0.004 * i, 5.76 + 0.004 * i, 5.73 + 0.004 * i, 5.75 + 0.004 * i, 20_000) for i in range(44)]
    tape = tape_of({"ABC": m1_day(creep)}, start="08:30")
    reshape(tape, "ABC", at(9, 59), at(10, 3))                         # halted: no quote, no trade from 09:59
    sink = Sink()
    b = run_with(tape, alerts=sink)
    rows = journal(v2)
    assert one(rows, "exit_signal")["reason"] == "time_1000"
    waits = events(rows, "exit_waiting_quote")
    assert waits and waits[0]["due"] == "market" and "how" not in waits[0]
    market = [o for o in b.orders.values() if o.side == "sell"]
    assert [o.type for o in market] == ["market"]
    assert b.placed_at[market[0].client_order_id] >= pd.Timestamp(at(10, 3))      # sent once it trades again
    assert [k for k, _, _ in sink.sent if "exit-halted" in k] == [f"paper-s:exit-halted:1:{DAY}"]
    assert one(rows, "trade_closed")["reason"] == "time_1000"
    assert not events(rows, "exit_missed")


def test_fix5_the_stop_is_decided_within_two_seconds_of_the_bid(v2):
    tape = tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])})
    # the bid first reaches the stop at 07:47:45, between two of the 10 s polls (07:47:40 and 07:47:50)
    reshape(tape, "ABC", at(7, 47, 40), at(7, 47, 41), quotes=[(at(7, 47, 40), 5.70, 5.72)], trades=False)
    b = run_with(tape)
    rows = journal(v2)
    q = tape.quotes["ABC"]
    fill_t = next(f.t for f in b.fills if f.side == "buy")
    first = q[(q.t > fill_t) & (q.bp <= one(rows, "entry_placed")["stop"])].t.iloc[0]
    sell = next(o for o in b.orders.values() if o.side == "sell")
    assert (b.placed_at[sell.client_order_id] - first).total_seconds() <= 2.5                 # a 2 s watch


def test_fix6_a_stub_bid_under_the_stop_is_not_a_stop(v2):
    tape = tape_of({"ABC": m1_day([(5.72, 5.80, 5.70, 5.78, 50_000), (5.78, 5.90, 5.77, 5.88, 50_000)])})
    # a stub bid for 15 s: shorter than the 20 s after which an unconfirmed stop is honoured anyway
    stub = [(at(7, 46, 30) + pd.Timedelta(seconds=5 * k).to_pytimedelta(), 4.50, 5.75) for k in range(3)]
    reshape(tape, "ABC", at(7, 46, 30), at(7, 46, 45), quotes=stub, trades=False)
    b = run_with(tape)
    rows = journal(v2)
    assert one(rows, "entry_filled")
    assert one(rows, "stop_unconfirmed")["bid"] == 4.50
    assert all(r["reason"] != "stop" for r in events(rows, "exit_signal"))
    flat_and_watched(b, rows, market_from_open=True)


def test_fix7_three_failed_scan_minutes_page_once(v2, monkeypatch):
    from wt.live import scan_s

    def broken(self, now, end=None):
        raise TimeoutError("snapshots")
    monkeypatch.setattr(scan_s.MomScanner, "minute", broken)
    sink = Sink()
    run_with(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}), alerts=sink)
    rows = journal(v2)
    assert len(events(rows, "mom_scan_failed")) > 100
    assert [k for k, _, _ in sink.sent if "scan-failed" in k] == [f"paper-s:scan-failed:{DAY}"]
    assert all("ABC" not in t + m for _, t, m in sink.sent)


def test_fix8_a_close_booked_at_startup_counts_in_the_days_limits(v2):
    from wt.live.runner_s import MomPlan, Store
    tid = f"{DAY}-S-ABC-1"
    preload({"event": "entry_filled", "trade_id": tid, "symbol": "ABC", "qty": 20, "price": 5.70, "code": "m1"})
    Store().save(MomPlan(date=str(DAY), strategy="S", symbol="ABC", qty=20, trigger=5.69, limit=5.75, stop=5.62,
                         target=0.0, attempt=1, filled_qty=20, avg_entry=5.70, exit_fill_price=5.60,
                         state="closed", exit_reason="stop", entry_counted=True, code="m1"))
    b = run_with(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}))
    rows = journal(v2)
    assert one(rows, "trade_closed")["trade_id"] == tid                # booked by the restart
    assert not events(rows, "entry_placed") and not b.orders            # a loss in the name: no second try today
    assert one(rows, "session_end")["mom"]["realised_usd"] == pytest.approx(-2.0)


class LateSellPrices(BarFillBroker):
    """The sells' fill prices cannot be read until `known_from` (the fills themselves are reported)."""
    known_from = None

    def get_order(self, cid):
        import dataclasses
        o = super().get_order(cid)
        if o is not None and o.side == "sell" and pd.Timestamp(self._rc.now()) < self.known_from:
            return dataclasses.replace(o, avg_fill_price=None)
        return o


def test_fix8_a_close_counted_at_its_stop_is_corrected_when_the_fill_is_read(v2):
    after = [(5.80, 6.05, 5.90, 6.02, 80_000), (6.02, 6.15, 6.00, 6.12, 60_000), (6.12, 6.14, 5.95, 5.97, 60_000)]
    tape = tape_of({"ABC": m1_day(after)})
    clock = ReplayClock(at(6, 55))
    b = LateSellPrices(clock, tape, SESS)
    b.known_from = pd.Timestamp(at(7, 52))
    runner_s.run(DAY, poll_s=10.0, broker=b, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS)
    rows = journal(v2)
    closed = one(rows, "trade_closed")
    assert closed["exit_price_estimated"] is False and closed["R"] > 0
    pnl = (closed["exit"] - closed["entry"]) * closed["qty"]
    assert one(rows, "session_end")["mom"]["realised_usd"] == pytest.approx(round(pnl, 2)) and pnl > 0


class RefusingSells(BarFillBroker):
    refuse_until = None

    def place(self, order):
        from wt.brokers.base import BrokerRejected
        if order.side == "sell" and pd.Timestamp(self._rc.now()) < self.refuse_until:
            raise BrokerRejected("potential wash trade")
        return super().place(order)


def test_fix9_refused_exits_are_misses_journaled_and_paged(v2):
    tape = tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)] + [(5.58, 5.59, 5.57, 5.58, 20_000)] * 20)})
    clock = ReplayClock(at(6, 55))
    b = RefusingSells(clock, tape, SESS)
    b.refuse_until = pd.Timestamp(at(7, 50))
    sink = Sink()
    runner_s.run(DAY, poll_s=10.0, broker=b, rest=ReplayREST(clock, tape, SESS), now_fn=clock.now,
                 sleep_fn=clock.sleep, environ=KEYS, alerts=sink)
    rows = journal(v2)
    rej = events(rows, "exit_rejected")
    assert [r["misses"] for r in rej][:3] == [1, 2, 3] and "wash trade" in rej[0]["why"]
    assert [r["pad_k"] for r in rej][:3] == [1, 2, 3]                     # the price widens on each refusal
    assert [k for k, _, _ in sink.sent if "exit-rejected" in k] == [f"paper-s:exit-rejected:1:{DAY}"]
    assert one(rows, "trade_closed")["reason"] == "stop"
    assert not [p for p in b.positions() if p.qty]


def test_fix10_an_exit_bid_is_fresh_on_a_recent_trade():
    from wt.live.runner_s import TapeRead
    now = pd.Timestamp(at(8, 0))
    old, new = now - pd.Timedelta(seconds=40), now - pd.Timedelta(seconds=3)
    assert TapeRead(5.0, 5.02, old, 5.01, new).bid_fresh(now, 10.0) == 5.0      # one NBBO held while it trades
    assert TapeRead(5.0, 5.02, old, 5.01, old).bid_fresh(now, 10.0) is None
    assert TapeRead(5.0, 4.90, new, 5.01, new).bid_fresh(now, 10.0) is None     # crossed: halted or broken
    assert TapeRead(None, None, None, 5.01, new).bid_fresh(now, 10.0) is None


def test_fix11_missing_inputs_page_at_arming_and_turn_entries_off(v2, monkeypatch):
    def gone():
        raise FileNotFoundError("assets.parquet")
    monkeypatch.setattr(runner_s, "mom_inputs", gone)
    sink = Sink()
    b = run_with(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}), alerts=sink)
    rows = journal(v2)
    assert one(rows, "armed")["entries_off"] and not b.orders
    assert [k for k, _, _ in sink.sent if k == "paper-s:v2-inputs"] == ["paper-s:v2-inputs"]


def test_unreadable_news_makes_entries_wait_and_pages_without_turning_them_off(v2, monkeypatch):
    def down(self, *a, **kw):
        raise ConnectionError("news")
    monkeypatch.setattr(ReplayREST, "news", down)
    sink = Sink()
    b = run_with(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}), alerts=sink)
    rows = journal(v2)
    assert one(rows, "mom_inputs")["missing"] == ["news"] and one(rows, "armed")["entries_off"] == []
    assert not events(rows, "refuse_to_arm") and one(rows, "news_unreadable")["arming"] is True and not b.orders
    keys = [k for k, _, _ in sink.sent]
    assert keys.count(f"paper-s:news-down:{DAY.isoformat()}") == 1 and "paper-s:v2-inputs" not in keys


def test_news_that_answers_again_turns_entries_back_on(v2, monkeypatch):
    real = ReplayREST.news
    calls = [0]

    def flaky(self, *a, **kw):
        calls[0] += 1
        if calls[0] <= 2:                                   # the arming read and the first re-read fail
            raise ConnectionError("news")
        return real(self, *a, **kw)
    monkeypatch.setattr(ReplayREST, "news", flaky)
    sink = Sink()
    b = run_with(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}), alerts=sink)
    rows = journal(v2)
    assert one(rows, "news_unreadable") and one(rows, "news_readable")
    assert sink.resolved.count(f"paper-s:news-down:{DAY.isoformat()}") == 1
    assert events(rows, "entry_placed") and b.orders                         # the entry is taken once news reads


def test_fix11_no_share_counts_pages_but_keeps_entries(v2, monkeypatch):
    monkeypatch.setattr(runner_s, "mom_inputs", lambda: (["ABC"], None, None))
    sink = Sink()
    run_with(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}), alerts=sink)
    rows = journal(v2)
    assert one(rows, "mom_inputs")["missing"] == ["float_table"] and one(rows, "armed")["entries_off"] == []
    assert "paper-s:v2-inputs" in [k for k, _, _ in sink.sent]


def test_fix12_the_scan_is_journaled_every_minute_while_in_a_trade(v2):
    after = [(5.80, 6.05, 5.90, 6.02, 80_000), (6.02, 6.15, 6.00, 6.12, 60_000), (6.12, 6.14, 5.95, 5.97, 60_000)]
    run_with(tape_of({"ABC": m1_day(after)}))
    rows = journal(v2)
    minutes = [r["minute"] for r in events(rows, "mom_scan")]
    want = [f"{h:02d}:{m:02d}" for h in range(7, 10) for m in range(60)]
    assert minutes == want                                              # no gap while the trade was open


def test_fix12_a_minute_without_a_print_is_not_a_halt_when_the_name_trades(v2):
    tape = tape_of({"ABC": m1_day([(5.67, 5.73, 5.66, 5.72, 40_000), (5.72, 5.73, 5.55, 5.58, 50_000)])})
    reshape(tape, "ABC", at(7, 46), at(7, 47), bars=True)               # 07:46 printed nothing
    run_with(tape)
    rows = journal(v2)
    placed = one(rows, "entry_placed")
    assert "07:47:00" in placed["signal_t"]
    assert not any("stale_bar" in r["blockers"] for r in events(rows, "signal_blocked"))


# ---- review of PR #793 ------------------------------------------------------------------------------------------------
QUIET = [(5.72, 5.73, 5.70, 5.72, 20_000)] * 6                        # after the fill: above the 5.62 stop


def quiet_wide(tape, last_px):
    """From 07:46:30 a single trade at `last_px`, then from 07:46:45 to 07:49 a wide quote 5.55 x 5.75 (spread ten
    times the entry's) and no trade: the last trade goes stale while the bid sits under the 5.62 stop."""
    reshape(tape, "ABC", at(7, 46, 30), at(7, 49),
            quotes=[(at(7, 46, 30), 5.66, 5.68)] + [(at(7, 46, 45) + pd.Timedelta(seconds=5 * k).to_pytimedelta(),
                                                    5.55, 5.75) for k in range(27)])
    tr = tape.trades["ABC"]
    tape.trades["ABC"] = pd.concat([tr, pd.DataFrame({"t": [pd.Timestamp(at(7, 46, 30)).tz_convert("UTC")],
                                                      "p": [last_px]})]).sort_values("t").reset_index(drop=True)


def test_review_fix1_an_old_last_trade_at_the_stop_confirms_it(v2):
    tape = tape_of({"ABC": m1_day(QUIET)})
    quiet_wide(tape, 5.60)                                              # traded at 5.60, under the stop, then quiet
    b = run_with(tape)
    rows = journal(v2)
    sig = next(r for r in events(rows, "exit_signal"))
    assert sig["reason"] == "stop"
    sell = next(o for o in b.orders.values() if o.side == "sell")
    assert b.placed_at[sell.client_order_id] < pd.Timestamp(at(7, 46, 50))
    assert not events(rows, "stop_unconfirmed")


def test_review_fix1_a_bid_unconfirmed_for_twenty_seconds_is_honoured_and_paged(v2):
    tape = tape_of({"ABC": m1_day(QUIET)})
    quiet_wide(tape, 5.66)                                              # the last trade stays over the stop
    sink = Sink()
    b = run_with(tape, alerts=sink)
    rows = journal(v2)
    assert one(rows, "stop_unconfirmed")
    honoured = one(rows, "stop_honoured_unconfirmed")
    assert honoured["held_s"] >= runner_s.STOP_UNCONFIRMED_HONOUR_S
    assert next(r for r in events(rows, "exit_signal"))["reason"] == "stop"
    sell = next(o for o in b.orders.values() if o.side == "sell")
    assert b.placed_at[sell.client_order_id] < pd.Timestamp(at(7, 47, 15))
    key = f"paper-s:stop-unconfirmed:1:{DAY}"
    assert [k for k, _, _ in sink.sent if "stop-unconfirmed" in k] == [key] and key in sink.resolved


def test_review_fix3_a_slow_scan_never_holds_the_poll_with_nothing_in_play(v2, monkeypatch):
    import time as real_time

    from wt.live import scan_s
    clock = ReplayClock(at(6, 55))
    orig, seen = scan_s.MomScanner.minute, {}

    def slow_once(self, now, end=None):
        if not seen:
            seen["t0"] = clock.t
            real_time.sleep(6.5)                                        # a scan slower than the poll may wait
            seen["t1"] = clock.t
        return orig(self, now, end)
    monkeypatch.setattr(scan_s.MomScanner, "minute", slow_once)
    run_with(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}), clock=clock)
    rows = journal(v2)
    assert (seen["t1"] - seen["t0"]).total_seconds() >= 10              # the poll went on while it ran
    assert events(rows, "mom_scan")[0]["minute"] == "07:00"             # and its row was still taken


def test_review_a_stalled_news_read_at_arming_gives_up_in_seconds(v2, monkeypatch):
    """Review: a restart with a v2 position in play must not wait 20 s on the news read before its watched stop."""
    import time as real_time
    took = {}

    def stalled(self, *a, **kw):
        t0 = real_time.monotonic()
        real_time.sleep(6.0)
        took["s"] = real_time.monotonic() - t0
        return []
    monkeypatch.setattr(ReplayREST, "news", stalled)
    t0 = real_time.monotonic()
    run_with(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}), start=(9, 59))
    rows = journal(v2)
    inputs = one(rows, "mom_inputs")
    assert inputs["news"] is False and inputs["missing"] == ["news"]                # given up at its short deadline
    assert real_time.monotonic() - t0 < 30            # and, past 10:00, it is not read again (no entry is possible)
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


def test_a_held_names_bar_read_never_waits_longer_than_the_stop_can(v2, monkeypatch):
    """Review (#796): the held name's minute bars are read before its stop; slow bars must not hold the stop up."""
    waits = []
    real = runner_s.with_deadline

    def spy(fn, *a, deadline_s=None, **kw):
        if getattr(fn, "__name__", "") == "mom_bars":
            waits.append(deadline_s)
        return real(fn, *a, deadline_s=deadline_s, **kw) if deadline_s is not None else real(fn, *a, **kw)
    monkeypatch.setattr(runner_s, "with_deadline", spy)
    run_with(tape_of({"ABC": m1_day([(5.72, 5.73, 5.55, 5.58, 50_000)])}))
    assert waits and max(waits) <= 3.0 and runner_s.MOM_HELD_BARS_S <= 3.0


# ---- Gap Hunter v3 (HYP-0079, DEC-0090) ----------------------------------------------------------------------------
@pytest.fixture
def v3(v2, monkeypatch):
    """As `v2`, with HYP-0079 switched on instead."""
    monkeypatch.setattr(runner_s, "switched_on", lambda: frozenset({"HYP-0079"}))
    return v2


def test_v3_enters_with_no_news_at_half_size_and_journals_v2_beside_it(v3):
    # V3 takes the first live trigger: on this tape an m2 break in the warm-up (one touch is enough under V3)
    after = [(5.80, 6.05, 5.90, 6.02, 80_000), (6.02, 6.15, 6.00, 6.12, 60_000), (6.12, 6.14, 5.95, 5.97, 60_000)]
    tape = tape_of({"ABC": m1_day(after)})
    tape.news = []                                                   # no fresh news: V2's rule d would fail it
    b = session(tape)
    rows = journal(v3)
    assert one(rows, "armed")["trial"] == "HYP-0079"
    placed = one(rows, "entry_placed")
    assert placed["code"] in sl.MOM_CODES and placed["size"] == 0.5 and placed["trial"] == "HYP-0079"
    assert one(rows, "trade_closed")["trial"] == "HYP-0079"
    scans = events(rows, "mom_scan")
    assert all(r["trial"] == "HYP-0079" and "v2_qualifying" in r["notes"] for r in scans)
    pre = [r for r in scans if r["minute"] < "09:30"]
    assert pre and all(r["notes"]["v2_qualifying"] == 0 for r in pre)  # before the open V2 fails it on news
    flat_and_watched(b, rows)


def test_v3_a_failing_session_news_probe_never_blocks_entries(v3, monkeypatch):
    # The session probe (through with_deadline) never answers; the scanner's own per-name reads do. V2 would wait on
    # `news_unreadable` all morning; V3 trades on, since news is a size factor and each name's buyout rule still
    # reads its own news (an unread name fails closed as `buyout_unknown`).
    real = runner_s.with_deadline

    def probe_down(fn, *a, **kw):
        if getattr(fn, "__name__", "") == "news":
            raise ConnectionError("news")
        return real(fn, *a, **kw)
    monkeypatch.setattr(runner_s, "with_deadline", probe_down)
    after = [(5.80, 6.05, 5.90, 6.02, 80_000), (6.02, 6.15, 6.00, 6.12, 60_000), (6.12, 6.14, 5.95, 5.97, 60_000)]
    sink = Sink()
    b = run_with(tape_of({"ABC": m1_day(after)}), alerts=sink)
    rows = journal(v3)
    down = one(rows, "news_unreadable")
    assert down["arming"] is True and down["action"].startswith("entries stay on")
    assert not events(rows, "news_readable")                          # the flag is never cleared, and need not be
    placed = one(rows, "entry_placed")
    assert placed["trial"] == "HYP-0079" and b.orders
    assert f"paper-s:news-down:{DAY.isoformat()}" not in [k for k, _, _ in sink.sent]


def test_a_v2_plan_carried_into_a_v3_session_closes_under_its_own_trial(v3):
    # A HYP-0076 position open across the switch-on is journaled HYP-0076 when it closes, so it never counts toward
    # HYP-0079's stop rule (DEC-0066 note of 2026-12-04).
    from wt.live.runner_s import MomPlan, Store
    tid = f"{DAY}-S-ABC-1"
    preload({"event": "entry_filled", "trade_id": tid, "symbol": "ABC", "qty": 20, "price": 5.70, "code": "m1"})
    Store().save(MomPlan(date=str(DAY), strategy="S", symbol="ABC", qty=20, trigger=5.69, limit=5.75, stop=5.62,
                         target=0.0, attempt=1, filled_qty=20, avg_entry=5.70, exit_fill_price=5.60,
                         state="closed", exit_reason="stop", entry_counted=True, code="m1",
                         wt={"trial": "HYP-0076"}))
    run_with(tape_of({"ABC": m1_day([(5.72, 6.05, 5.71, 6.02, 80_000)])}))
    rows = journal(v3)
    assert one(rows, "armed")["trial"] == "HYP-0079"
    assert one(rows, "trade_closed")["trial"] == "HYP-0076"


def test_a_v3_entry_records_its_trial_on_the_plan(v3):
    after = [(5.80, 6.05, 5.90, 6.02, 80_000), (6.02, 6.15, 6.00, 6.12, 60_000), (6.12, 6.14, 5.95, 5.97, 60_000)]
    tape = tape_of({"ABC": m1_day(after)})
    tape.news = []
    session(tape)
    rows = journal(v3)
    assert one(rows, "trade_closed")["trial"] == "HYP-0079"
