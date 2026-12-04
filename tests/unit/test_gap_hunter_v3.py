"""DEC-0090 / HYP-0079, Gap Hunter v3: each rule that moved from V2, its boundary, and that V2 did not move.
Synthetic readings and bars only."""
from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest
from mom_bars import bars, m1_rows, m2_rows

from wt.live import scan_s
from wt.live import setups_live as sl
from wt.scanner import momentum as m

T8 = (8 * 60, 0)
SKY = sl.DailyRoom(4.0, (4.5, 5.0))
V2, V3 = m.V2, m.V3


def reading(**kw) -> m.Reading:
    base = dict(symbol="AAA", last=6.50, prev_close=5.00, volume=2_000_000.0, dollar_volume=12_000_000.0, rvol=20.0,
                float_shares=4_000_000.0, bid=6.49, ask=6.51, buyout=False, offering_recent=False, hod=6.80,
                hod_min=8 * 60, vwap=6.00, minute=8 * 60, fresh_news=True)
    base.update(kw)
    return m.Reading(**base)


# ---- the rule sets -----------------------------------------------------------------------------------------------
def test_v2_is_the_module_constants_and_the_default():
    assert (V2.price, V2.change_min, V2.rvol_min, V2.volume_min, V2.volume_min_pre, V2.float_max) == \
        (m.PRICE, m.CHANGE_MIN, m.RVOL_MIN, m.VOLUME_MIN, m.VOLUME_MIN, m.FLOAT_MAX)
    assert V2.leader and V2.news_gate and V2.rvol_unknown_volume is None
    assert (V2.last_min, V2.extended_last_min, V2.flat_min, V2.room_r, V2.leg_min_bars, V2.level_touches) == \
        (sl.MOM_LAST_MIN, sl.MOM_EXTENDED_LAST_MIN, sl.MOM_FLAT_MIN, sl.ROOM_R, sl.LEG_MIN_BARS, sl.LEVEL_TOUCHES)
    assert V2.flat_reason == "time_1000" and V3.flat_reason == "time_1030"
    assert m.rules_for("HYP-0076") is V2 and m.rules_for("HYP-0079") is V3 and m.rules_for("HYP-0072") is V2


def test_the_session_runs_v3_when_it_alone_is_switched_on():
    from wt.live.runner_s import session_trial
    assert session_trial(frozenset({"HYP-0079"})) == ("HYP-0079", None)
    trial, why = session_trial(frozenset({"HYP-0079", "HYP-0076"}))
    assert trial == "HYP-0079" and why is not None                     # two switched on: entries off


# ---- the scan -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kw,v2,v3", [
    ({"last": 1.50, "prev_close": 1.10, "vwap": 1.40, "hod": 1.55, "bid": 1.495, "ask": 1.50}, ["price"], []),
    ({"last": 0.99, "prev_close": 0.70, "vwap": 0.90, "hod": 1.0, "bid": 0.985, "ask": 0.99}, ["price"], ["price"]),
    ({"last": 6.00, "prev_close": 5.00, "vwap": 5.50}, ["change"], []),                       # +20%
    ({"last": 5.95, "prev_close": 5.00, "vwap": 5.50}, ["change"], ["change"]),               # +19%
    ({"float_shares": 20_000_000.0}, ["float"], []),
    ({"float_shares": 20_000_001.0}, ["float"], ["float"]),
    ({"volume": 300_000.0}, ["volume"], []),                                    # 08:00
    ({"volume": 299_999.0}, ["volume"], ["volume"]),
    ({"volume": 500_000.0, "minute": 9 * 60 + 45}, ["volume"], ["volume"]),     # from 09:30: 1M again
    ({"fresh_news": False}, ["news"], []),
    ({"fresh_news": None}, ["news_unknown"], []),
    ({"rvol": None}, ["rvol_unknown"], []),                                     # 2M so far: passes
    ({"rvol": None, "volume": 1_999_999.0}, ["rvol_unknown"], ["rvol_unknown"]),
    ({"rvol": None, "context_read": False}, ["not_read"], ["not_read"]),
])
def test_each_moved_rule_and_its_edge(kw, v2, v3):
    r = reading(**kw)
    assert m.failures(r, V2) == v2 and m.failures(r) == v2
    assert m.failures(r, V3) == v3


@pytest.mark.parametrize("kw", [{"bid": 6.30, "ask": 6.42}, {"buyout": True}, {"offering_recent": True},
                                {"hod": 9.00, "hod_min": 6 * 60 + 59}, {"vwap": 6.60}, {"rvol": 4.9}])
def test_the_quality_and_safety_rules_did_not_move(kw):
    assert m.failures(reading(**kw), V3) == m.failures(reading(**kw), V2) != []


def test_no_leader_sit_out_under_v3():
    lead = reading(symbol="LEAD", last=9.0, prev_close=5.0, vwap=9.5, hod=9.6, bid=8.99, ask=9.01)  # +80%, under vwap
    ok = reading(symbol="OK")
    assert m.scan([lead, ok], V2).candidates == () and m.scan([lead, ok], V2).notes["leader_failed"] == 1
    got = m.scan([lead, ok], V3)
    assert [c.symbol for c in got.candidates] == ["OK"] and "leader_failed" not in got.notes
    assert got.notes.get("sole_vwap") == 1


def test_v3_sizes_half_without_fresh_news_and_full_with_an_sec_filing():
    size = lambda r: m.scan([r], V3).candidates[0].size  # noqa: E731
    assert size(reading()) == 1.0
    assert size(reading(fresh_news=False)) == 0.5
    assert size(reading(fresh_news=None)) == 0.5
    assert size(reading(fresh_news=False, sec_news=True)) == 1.0
    assert size(reading(fresh_news=False, minute=9 * 60 + 40, volume=1_000_000.0)) == 1.0   # news is a pre-open rule
    assert size(reading(rvol=None)) == 0.5                                     # no baseline, passed on its volume
    assert m.scan([reading()], V2).candidates[0].size == 1.0


def test_halves_do_not_stack():
    d = sl.MomDay(budget=6.0, rules=V3)
    assert d.size_factor(0.5) == 0.5                                          # first trade + no news: one half
    assert d.size_factor(0.5, foreign=True) == 0.25                           # the floor


def test_v2_notes_beside_a_v3_scan():
    lead = reading(symbol="LEAD", last=9.0, prev_close=5.0, vwap=9.5, hod=9.6, bid=8.99, ask=9.01)
    small = reading(symbol="SMALL", last=6.0, prev_close=5.0)                 # +20%: outside V2's prefilter
    got = scan_s.v2_notes([lead, small, reading(symbol="NEWS", fresh_news=False)])
    assert got["v2_qualifying"] == 0 and got["v2_candidates"] == 0 and got["v2_leader_failed"] == 1
    assert got["v2_sole_vwap"] == 1 and got["v2_sole_news"] == 1


def test_prefilter_follows_the_rules():
    import datetime as dt
    day, prev = dt.date(2024, 3, 1), dt.date(2024, 2, 29)

    def ts(d: dt.date, hhmm: str) -> str:
        return pd.Timestamp(f"{d} {hhmm}", tz="America/New_York").tz_convert("UTC").isoformat()

    def snap(last: float, prev_c: float) -> dict:
        return {"latestTrade": {"t": ts(day, "07:30"), "p": last}, "dailyBar": {"t": ts(prev, "00:00"), "c": prev_c},
                "latestQuote": {"bp": last - 0.01, "ap": last}}
    snaps = {"A": snap(6.5, 5.0), "B": snap(1.5, 1.2), "C": snap(6.0, 5.0), "D": snap(0.9, 0.5), "E": snap(5.9, 5.0)}
    assert sorted(scan_s.mom_prefilter(snaps, day, prev)) == ["A"]
    assert sorted(scan_s.mom_prefilter(snaps, day, prev, rules=V3)) == ["A", "B", "C"]


# ---- the entries ----------------------------------------------------------------------------------------------------
def flat_leg(pullback_v: float = 15_000, base_v: float = 20_000) -> list[tuple]:
    """A flat base, a two-bar leg (+2%) on 60k shares, then a two-bar pullback. The leg's volume is read from the
    base's last bar (its start) through the leg's high."""
    base = [(5.00, 5.01, 4.99, 5.00, base_v)] * 40
    leg = [(5.00, 5.06, 5.00, 5.05, 60_000), (5.05, 5.11, 5.04, 5.10, 60_000)]
    pb = [(5.10, 5.09, 5.05, 5.06, pullback_v), (5.06, 5.08, 5.04, 5.07, pullback_v)]
    return base + leg + pb


def test_m1_takes_a_two_bar_leg_under_v3():
    assert sl.m1_setup(bars(flat_leg())).why == "no_pattern"
    s = sl.m1_setup(bars(flat_leg()), V3)
    assert (s.why, s.trigger, s.stop) == ("ok", 5.09, 5.03)


def test_m1_pullback_volume_equal_to_the_leg_passes_under_v3():
    same = bars(flat_leg(60_000, base_v=60_000))
    assert sl.m1_setup(same, replace(V2, leg_min_bars=2)).why == "pullback_volume"
    assert sl.m1_setup(same, V3).why == "ok"
    assert sl.m1_setup(bars(flat_leg(60_001, base_v=60_000)), V3).why == "pullback_volume"


def test_m2_needs_one_touch_under_v3():
    rows = m2_rows()
    rows[-3] = (5.40, 5.47, 5.38, 5.46, 30_000)            # one touch left
    assert sl.m2_setup(bars(rows)).why == "no_pattern"
    assert sl.m2_setup(bars(rows), rules=V3).why == "ok"


def test_no_macd_veto_under_v3():
    falling = [(6.0 - i * 0.01, 6.01 - i * 0.01, 5.95 - i * 0.01, 5.99 - i * 0.01, 20_000) for i in range(40)]
    sig = sl.MomSignal("m2", "ok", 5.6, 5.5)
    assert "macd" in sl.mom_vetoes(bars(falling), 5.6, T8, sig)
    assert "macd" not in sl.mom_vetoes(bars(falling), 5.6, T8, sig, rules=V3)


def test_room_one_and_a_half_r_and_unknown_passes_under_v3():
    d = sl.DailyRoom(None, (5.30,))                         # 0.30 over a 5.00 entry with 0.20 of risk: 1.5R
    assert sl.mom_room_ok(5.0, 4.8, d) is False and sl.mom_room_ok(5.0, 4.8, d, V3) is True
    assert sl.mom_room_ok(5.0, 4.79, d, V3) is False
    assert sl.mom_room_ok(5.0, 4.8, None) is None and sl.mom_room_ok(5.0, 4.8, None, V3) is True


# ---- the window and the exits ---------------------------------------------------------------------------------------
def test_v3_enters_to_ten_whatever_the_day_and_is_flat_by_ten_thirty():
    d = sl.MomDay(budget=6.0, rules=V3)
    assert d.day_block(9 * 60 + 45) is None                 # not green: V2 says after_0930_not_green
    assert sl.MomDay(budget=6.0).day_block(9 * 60 + 45) == "after_0930_not_green"
    assert d.day_block(10 * 60) == "window_closed"
    s = sl.MomExit(entry=5.71, stop0=5.62, qty0=100, fill_at="2024-03-01T14:55:00+00:00", ref=5.73, new_high=True)
    now = pd.Timestamp("2024-03-01T15:10:00+00:00")
    empty = pd.DataFrame(columns=["t", "o", "h", "l", "c", "v"])
    assert sl.mom_exit_step(s, now, 10 * 60 + 10, 5.80, 5.80, empty, V3) is None
    assert sl.mom_exit_step(s, now, 10 * 60 + 30, 5.80, 5.80, empty, V3) == ("all", "time_1030")
    assert sl.exit_try(0, 10 * 60 + 10, "quick_fail", V3) == ("limit", 1)
    assert sl.exit_try(0, 10 * 60 + 30, "quick_fail", V3) == ("market", 0)
    assert sl.exit_try(0, 10 * 60 + 10, "time_1030", V3) == ("market", 0)


def test_a_v3_entry_is_ok_end_to_end():
    assert sl.mom_signal("m1", bars(m1_rows()), 5.71, T8, daily=None, rules=V3).why == "ok"     # room unknown
    assert sl.mom_signal("m1", bars(m1_rows()), 5.71, T8, daily=None).why == "room_unknown"


def test_a_v2_reading_is_unchanged_by_the_new_fields():
    r = reading()
    assert replace(r, sec_news=True).fresh_news is True and m.failures(replace(r, sec_news=True)) == []


def test_ladder_step_two_moves_three_values_only():
    b = m.V3B
    assert (b.change_min, b.rvol_min, b.room_r) == (0.15, 3.0, 1.0)
    assert replace(b, change_min=V3.change_min, rvol_min=V3.rvol_min, room_r=V3.room_r) == V3
    assert m.V3_STEP == "a" and m.rules_for("HYP-0079") is V3
