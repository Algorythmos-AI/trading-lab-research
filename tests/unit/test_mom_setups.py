"""DEC-0086 "The entries", "Exits", "Day limits" and "Size": one test per entry, veto, exit and limit
(wt.live.setups_live, the v2 section). Synthetic bars only."""
from __future__ import annotations

import pandas as pd
import pytest
from mom_bars import bars, m1_rows, m2_rows, warm

from wt.live import setups_live as sl

T8 = (8 * 60, 0)


def test_m1_first_pullback():
    s = sl.mom_signal("m1", bars(m1_rows()), 5.71, T8)
    assert (s.why, s.trigger, s.stop) == ("ok", 5.71, 5.62)


def test_m1_waits_for_the_trigger_and_needs_light_pullback_volume():
    assert sl.mom_signal("m1", bars(m1_rows()), 5.70, T8).why == "waiting"
    rows = m1_rows()
    rows[-1] = (*rows[-1][:4], 90_000)                     # the pullback outweighs the leg
    assert sl.m1_setup(bars(rows)).why == "pullback_volume"


def test_m1_needs_a_leg_and_at_most_three_pullback_bars():
    rows = m1_rows()
    last = rows[-1]
    rows += [last, last]                                   # four bars under the leg's high: stale
    assert sl.m1_setup(bars(rows)).why == "no_pattern"
    assert sl.m1_setup(bars(warm(5))).why == "no_pattern"


def test_m1_ten_percent_leg_with_fewer_than_three_higher_highs():
    rows = [(5.0, 5.01, 4.99, 5.0, 20_000)] * 40 + [(5.0, 5.60, 5.0, 5.55, 80_000),
                                                     (5.55, 5.50, 5.40, 5.45, 20_000)]
    s = sl.m1_setup(bars(rows))
    assert (s.why, s.trigger, s.stop) == ("ok", 5.51, 5.39)


def test_m2_level_break():
    s = sl.mom_signal("m2", bars(m2_rows()), 5.51, T8)
    assert (s.why, s.trigger, s.stop) == ("ok", 5.51, 5.45)


def test_m2_needs_two_touches_and_volume():
    rows = m2_rows()
    rows[-3] = (5.40, 5.47, 5.38, 5.46, 30_000)            # only one touch left
    assert sl.m2_setup(bars(rows)).why == "no_pattern"
    rows = m2_rows()
    rows[-1] = (*rows[-1][:4], 10_000)
    assert sl.m2_setup(bars(rows)).why == "bar_volume"


def test_m2_stop_uses_half_the_atr_when_larger():
    rows = m2_rows()[:-1] + [(5.47, 5.49, 5.00, 5.48, 60_000)]   # a wide newest bar: ATR up
    s = sl.m2_setup(bars(rows))
    a = sl.atr(bars(rows))
    assert a / 2 > 0.05 and s.stop == round(5.50 - a / 2, 2)


def test_m2_level_is_the_day_high_when_nearer():
    rows = warm() + [(5.40, 5.43, 5.38, 5.42, 30_000), (5.42, 5.43, 5.40, 5.41, 30_000),
                     (5.41, 5.42, 5.39, 5.40, 60_000)]
    s = sl.m2_setup(bars(rows))
    assert s.trigger == 5.44                               # the day's high 5.43, under 5.50


@pytest.mark.parametrize("price,now,code", [(5.71, (9 * 60 + 30, 30), "open_minute"), (4.0, T8, "under_vwap"),
                                            (7.0, T8, "extended")])
def test_vetoes_on_price_and_clock(price, now, code):
    b = bars(m1_rows())
    assert code in sl.mom_vetoes(b, price, now, sl.m1_setup(b))


def test_macd_veto_and_warmup():
    falling = [(6.0 - i * 0.01, 6.01 - i * 0.01, 5.95 - i * 0.01, 5.99 - i * 0.01, 20_000) for i in range(40)]
    b = bars(falling)
    assert "macd" in sl.mom_vetoes(b, 5.6, T8, sl.MomSignal("m2", "ok", 5.6, 5.5))
    assert "macd_warmup" in sl.mom_vetoes(bars(warm(20)), 5.2, T8, sl.MomSignal("m2", "ok", 5.2, 5.1))


def test_retrace_veto():
    b = bars(m1_rows())
    assert "retrace" in sl.mom_vetoes(b, 5.71, T8, sl.MomSignal("m1", "ok", 5.71, 5.29, 5.73, 4.94))
    assert "retrace" not in sl.mom_vetoes(b, 5.71, T8, sl.m1_setup(b))


def test_topping_tail_and_red_volume_vetoes():
    rows = m1_rows() + [(5.65, 5.90, 5.64, 5.66, 80_000)]
    assert "topping_tail" in sl.mom_vetoes(bars(rows), 5.70, T8, sl.MomSignal("m2", "ok", 5.7, 5.6))
    rows = m1_rows() + [(5.65, 5.66, 5.50, 5.52, 500_000)]
    assert "red_volume" in sl.mom_vetoes(bars(rows), 5.70, T8, sl.MomSignal("m2", "ok", 5.7, 5.6))
    rows = [(5.65, 5.66, 5.50, 5.52, 500_000)] + m1_rows()     # red, but long ago
    assert "red_volume" not in sl.mom_vetoes(bars(rows), 5.71, T8, sl.MomSignal("m2", "ok", 5.7, 5.6))


def test_a_vetoed_entry_says_its_first_veto():
    assert sl.mom_signal("m1", bars(m1_rows()), 5.71, (9 * 60 + 30, 0)).why == "veto_open_minute"


def test_risk_per_share_bounds():
    rows = m1_rows()
    o, h, low, c, v = rows[-1]
    rows[-1] = (o, h, round(h - 0.005, 4), round(h - 0.004, 4), v)   # trigger - stop = 0.025 < 0.03
    rows[-2] = (rows[-2][0], rows[-2][1], round(h - 0.005, 4), rows[-2][3], rows[-2][4])
    assert sl.mom_signal("m1", bars(rows), 9.0, T8).why == "risk_bounds"
    rows = m1_rows()
    rows[-1] = (rows[-1][0], rows[-1][1], 5.30, rows[-1][3], rows[-1][4])   # 0.41 > 5% of 5.71
    assert sl.mom_signal("m1", bars(rows), 9.0, T8).why == "risk_bounds"


def test_choose_the_lower_trigger():
    a, b = sl.MomSignal("m1", "ok", 5.71, 5.6), sl.MomSignal("m2", "ok", 5.51, 5.45)
    assert sl.mom_choose({"m1": a, "m2": b}) is b
    assert sl.mom_choose({"m1": sl.MomSignal("m1", "waiting")}) is None


def test_order_prices():
    assert sl.entry_limit(5.00) == 5.10 and sl.entry_limit(2.00) == 2.06
    assert sl.exit_limit(5.00) == 4.90 and sl.exit_limit(2.00) == 1.94


# ---- exits ----------------------------------------------------------------------------------------------------------
FILL = "2024-03-01T13:00:00+00:00"                            # 08:00 New York


def ex(**kw) -> sl.MomExit:
    return sl.MomExit(**{"entry": 5.71, "stop0": 5.62, "qty0": 100, "fill_at": FILL, "ref": 5.73, **kw})


def now(m: int, s: int = 0) -> pd.Timestamp:
    return pd.Timestamp(FILL) + pd.Timedelta(minutes=m, seconds=s)


EMPTY = bars([])


def test_first_target_is_the_half_dollar_or_two_r():
    assert ex().t1 == pytest.approx(5.89)                     # 1R = 5.80 -> 6.00 is past 2R
    assert ex(entry=5.85, stop0=5.70).t1 == pytest.approx(6.00)  # 6.00 is exactly 1R and nearer than 2R


def test_stop_on_the_bid():
    assert sl.mom_exit_step(ex(), now(1), 481, 5.62, 5.63, EMPTY) == ("all", "stop")


def test_quick_fail_without_a_new_high():
    s = ex()
    assert sl.mom_exit_step(s, now(2, 59), 482, 5.70, 5.72, EMPTY) is None
    assert sl.mom_exit_step(s, now(3), 483, 5.70, 5.72, EMPTY) == ("all", "quick_fail")
    s = ex()
    assert sl.mom_exit_step(s, now(1), 481, 5.74, 5.74, EMPTY) is None and s.new_high
    assert sl.mom_exit_step(s, now(4), 484, 5.70, 5.72, EMPTY) is None


def test_half_at_the_first_target_then_the_stop_to_entry():
    s = ex()
    assert sl.mom_exit_step(s, now(1), 481, 5.89, 5.90, EMPTY) == ("half", "first_target")
    sl.mom_on_half(s)
    assert s.stop == 5.71 and s.half_qty == 50
    assert sl.mom_exit_step(s, now(2), 482, 5.71, 5.72, EMPTY) == ("all", "stop_breakeven")
    assert sl.mom_exit_step(ex(qty0=1), now(1), 481, 5.90, 5.90, EMPTY) == ("all", "first_target")


def test_the_rest_goes_out_on_the_trail_rules():
    def after(rows):
        return bars(rows, start="08:00")
    up = [(5.80, 5.95, 5.78, 5.93, 50_000), (5.93, 6.05, 5.90, 6.02, 50_000)]
    s = ex(half_done=True, stop=5.71, new_high=True)
    assert sl.mom_exit_step(s, now(2), 482, 6.00, 6.01, after(up)) is None
    s = ex(half_done=True, stop=5.71, new_high=True)
    assert sl.mom_exit_step(s, now(2), 482, 5.87, 5.88, after(up)) == ("all", "under_prior_low")   # live trade
    s = ex(half_done=True, stop=5.71, new_high=True)
    lower = up + [(6.02, 6.03, 5.85, 5.98, 50_000)]
    assert sl.mom_exit_step(s, now(3), 483, 5.97, 5.98, after(lower)) == ("all", "under_prior_low")
    s = ex(half_done=True, stop=5.71, new_high=True)
    tail = up + [(6.02, 6.30, 5.95, 6.03, 90_000)]
    assert sl.mom_exit_step(s, now(3), 483, 6.02, 6.03, after(tail)) == ("all", "topping_tail")


def test_close_under_ema9():
    rows = [(6.0 + i * 0.01, 6.02 + i * 0.01, 5.93 + i * 0.01, 6.01 + i * 0.01, 20_000) for i in range(12)]
    rows.append((6.12, 6.13, 6.0, 6.03, 20_000))             # low under the prior low too: that one is first
    s = ex(entry=6.0, stop0=5.9, ref=6.1, half_done=True, stop=6.0, new_high=True)
    assert sl.mom_exit_step(s, now(13), 493, 6.03, 6.04, bars(rows, start="08:00"))[1] == "under_prior_low"
    rows[-1] = (6.12, 6.13, 6.04, 6.05, 20_000)              # holds the prior low, closes under EMA9
    s = ex(entry=6.0, stop0=5.9, ref=6.1, half_done=True, stop=6.0, new_high=True)
    assert sl.mom_exit_step(s, now(13), 493, 6.05, 6.06, bars(rows, start="08:00")) == ("all", "close_under_ema9")


def test_flat_by_ten():
    assert sl.mom_exit_step(ex(), now(1), 600, 5.80, 5.80, EMPTY) == ("all", "time_1000")


# ---- day limits and size ---------------------------------------------------------------------------------------------
def test_day_window():
    d = sl.MomDay(budget=6.0)
    assert d.day_block(6 * 60 + 59) == "before_window"
    assert d.day_block(7 * 60) is None and d.day_block(9 * 60 + 29) is None
    assert d.day_block(9 * 60 + 30) == "after_0930_not_green"
    d.on_entry("A")
    d.on_close("A", 3.0)
    assert d.day_block(9 * 60 + 45) is None and d.day_block(10 * 60) == "window_closed"


def test_entry_counts_and_losing_names():
    d = sl.MomDay(budget=6.0)
    for sym in ("A", "A", "B"):
        d.on_entry(sym)
    assert d.name_block("A") == "name_max" and d.name_block("B") is None
    d.on_close("B", -1.0)
    assert d.name_block("B") == "lost_in_name"
    d.on_entry("C")
    assert d.day_block(8 * 60) == "entries_max"


def test_give_back_stop():
    d = sl.MomDay(budget=6.0)
    d.on_close("A", 5.0)
    assert d.peak == 0.0                                       # under +1R: not armed
    d.on_close("A", 3.0)                                       # +8 = 1.33R
    assert d.peak == 8.0 and d.day_block(8 * 60) is None
    d.on_close("B", -3.5)                                      # +4.5: over half of 8
    assert d.day_block(8 * 60) is None
    d.on_close("B", -0.5)                                      # +4.0: half the peak
    assert d.day_block(8 * 60) == "give_back"


def test_half_size_first_after_a_loss_and_unknown_float():
    d = sl.MomDay(budget=6.0)
    assert d.size_factor(1.0) == 0.5
    d.on_entry("A")
    d.on_close("A", 2.0)
    assert d.size_factor(1.0) == 1.0 and d.size_factor(0.5) == 0.5
    d.on_entry("B")
    d.on_close("B", -1.0)
    assert d.size_factor(1.0) == 0.5


def test_shares_risk_and_the_settled_cash_cap():
    # 1% of 600 = 6; half = 3; stop distance 0.09 + 0.02 -> 27 shares
    assert sl.mom_shares(600.0, 0.5, 5.71, 5.62, 5.81, 600.0, 600, 700.0) == 27
    assert sl.mom_shares(600.0, 1.0, 5.71, 5.62, 5.81, 600.0, 600, 700.0) == 54
    assert sl.mom_shares(600.0, 1.0, 5.71, 5.62, 5.81, 100.0, 600, 700.0) == 17    # settled cash / limit
    assert sl.mom_shares(600.0, 1.0, 5.71, 5.62, 5.81, 0.0, 600, 700.0) == 0


def test_the_rest_ignores_a_bar_that_closed_before_the_half_sold():
    rows = [(5.80, 5.95, 5.85, 5.93, 50_000), (5.93, 5.99, 5.80, 5.97, 50_000)]   # newest: low under its predecessor's
    b = bars(rows, start="08:00")
    s = ex(new_high=True)
    sl.mom_on_half(s, b.t.iloc[-1])
    assert sl.mom_exit_step(s, now(2), 482, 5.96, 5.97, b) is None         # the half sold after it closed
    s = ex(new_high=True)
    sl.mom_on_half(s)
    assert sl.mom_exit_step(s, now(2), 482, 5.96, 5.97, b) == ("all", "under_prior_low")


def test_risk_from_the_price_the_entry_pays():
    assert sl.mom_risk_ok(5.71, 5.62) and not sl.mom_risk_ok(5.64, 5.62) and not sl.mom_risk_ok(6.00, 5.62)


def test_a_spike_before_the_fill_does_not_count_as_a_new_high():
    fill = "2024-03-01T13:15:30+00:00"                                       # 08:15:30
    spike = bars([(5.10, 5.20, 5.09, 5.12, 50_000)], start="08:15")           # 08:15 bar: 5.20 at 08:15:10
    stall = bars([(5.10, 5.20, 5.09, 5.12, 50_000)] + [(5.12, 5.12, 5.08, 5.10, 20_000)] * 3, start="08:15")
    s = sl.MomExit(entry=5.12, stop0=5.00, qty0=100, fill_at=fill, ref=5.12)
    t = pd.Timestamp(fill)
    assert sl.mom_exit_step(s, t + pd.Timedelta(seconds=20), 495, 5.11, 5.12, spike) is None and not s.new_high
    assert sl.mom_exit_step(s, t + pd.Timedelta(minutes=2), 497, 5.09, 5.10, stall.iloc[:3]) is None
    assert sl.mom_exit_step(s, t + pd.Timedelta(minutes=3), 498, 5.09, 5.10, stall) == ("all", "quick_fail")


# ---- execution choices the record leaves open (DEC-0086 note of 2026-12-02) ------------------------------------------
def test_pdt_guard_needs_both_readings():
    assert sl.pdt_block(10_000.0, 3) and not sl.pdt_block(10_000.0, 2) and not sl.pdt_block(30_000.0, 5)
    assert not sl.pdt_block(None, 5) and not sl.pdt_block(10_000.0, None)


def test_last_trade_age_limits():
    assert not sl.last_too_old(30.0, 8 * 60) and sl.last_too_old(30.1, 8 * 60)
    assert not sl.last_too_old(10.0, 9 * 60 + 45) and sl.last_too_old(10.1, 9 * 60 + 45)
    assert sl.last_too_old(None, 8 * 60)


def test_the_exit_ladder():
    pre = 8 * 60
    assert [sl.exit_try(m, pre, "stop") for m in range(5)] == [("limit", 1), ("limit", 2), ("limit", 3),
                                                              ("limit", 3), ("limit", 3)]
    rth = 9 * 60 + 40
    assert [sl.exit_try(m, rth, "stop") for m in range(3)] == [("limit", 1), ("limit", 1), ("market", 0)]
    assert sl.exit_try(0, 10 * 60, "time_1000") == ("market", 0)
    assert sl.exit_try(1, 10 * 60, "quick_fail") == ("market", 0)      # decided at 09:59, missed once: market at 10:00
    assert sl.exit_try(0, 10 * 60 + 3, "trail") == ("market", 0)


def test_an_exit_try_counts_as_a_miss_only_when_the_broker_had_it():
    from dataclasses import replace

    from wt.core.types import Order, OrderStatus
    o = Order(symbol="X", side="sell", qty=1, type="limit", limit_price=1.0, client_order_id="x")
    assert not sl.exit_reached(None)                               # refused before it was sent (no fresh bid)
    assert sl.exit_reached(replace(o, status=OrderStatus.CANCELED))
    assert sl.exit_reached(replace(o, status=OrderStatus.FILLED))
    assert not sl.exit_reached(replace(o, status=OrderStatus.REJECTED))
    assert sl.exit_limit_k(5.00, 1) == 4.90 and sl.exit_limit_k(5.00, 3) == 4.70 and sl.exit_limit_k(2.00, 2) == 1.88


def test_slippage_against_the_decision_quote():
    assert sl.slippage(5.75, 5.74, 0.10, "buy") == (1.0, 0.1)
    assert sl.slippage(5.60, 5.62, 0.10, "sell") == (2.0, 0.2)
    assert sl.slippage(5.60, 5.62, 0.0, "sell") == (2.0, None)
