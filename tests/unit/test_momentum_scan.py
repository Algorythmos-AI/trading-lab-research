"""DEC-0086 "The scan": one test per qualification rule, the ranking and the candidates (wt.scanner.momentum)."""
from __future__ import annotations

from dataclasses import replace

import pytest

from wt.scanner import momentum as m


def reading(**kw) -> m.Reading:
    base = dict(symbol="AAA", last=6.50, prev_close=5.00, volume=2_000_000.0, dollar_volume=12_000_000.0, rvol=20.0,
                float_shares=4_000_000.0, bid=6.49, ask=6.51, buyout=False, offering_recent=False, hod=6.80,
                hod_min=8 * 60, vwap=6.00, minute=8 * 60, fresh_news=True, room_known=True)
    base.update(kw)
    return m.Reading(**base)


def test_a_name_passing_every_rule_qualifies():
    assert m.failures(reading()) == []


@pytest.mark.parametrize("kw,code", [
    ({"last": 1.99, "prev_close": 1.0, "vwap": 1.5, "hod": 2.0, "bid": 1.985, "ask": 1.99}, "price"),
    ({"last": 20.5, "prev_close": 10.0, "vwap": 19.0, "hod": 21.0, "bid": 20.45, "ask": 20.5}, "price"),
    ({"last": 6.40, "prev_close": 5.00}, "change"),                    # +28%
    ({"rvol": 4.9}, "rvol"),
    ({"rvol": None}, "rvol_unknown"),
    ({"volume": 999_999.0}, "volume"),
    ({"float_shares": 10_000_001.0}, "float"),
    ({"bid": 6.30, "ask": 6.42}, "spread"),                           # 12 cents under $10
    ({"bid": None, "ask": 6.51}, "spread_unknown"),
    ({"buyout": True}, "buyout"),
    ({"buyout": None}, "buyout_unknown"),
    ({"offering_recent": True}, "offering"),                          # up 30%, under +50%
    ({"hod": 9.00, "hod_min": 6 * 60 + 59}, "back_side"),             # high before 07:00, price 28% under it
    ({"vwap": 6.60}, "vwap"),
])
def test_each_rule_fails_on_its_own(kw, code):
    assert m.failures(reading(**kw)) == [code]


def test_the_edges_pass():
    assert m.failures(reading(last=6.50, prev_close=5.0)) == []       # exactly +30%
    assert m.failures(reading(rvol=5.0, volume=1_000_000.0, float_shares=10_000_000.0, vwap=6.50)) == []
    assert m.failures(reading(last=2.0, prev_close=1.5, vwap=1.9, hod=2.1, bid=1.99, ask=2.0)) == []


def test_spread_percent_rule_over_ten_dollars():
    # 15 cents on $12 is 1.25%: the cent cap applies only under $10
    assert m.failures(reading(last=12.0, prev_close=9.0, vwap=11.0, hod=12.5, bid=11.90, ask=12.05)) == []
    assert m.failures(reading(last=12.0, prev_close=9.0, vwap=11.0, hod=12.5, bid=11.80, ask=12.0)) == ["spread"]


def test_an_offering_does_not_fail_a_name_up_fifty_percent():
    assert m.failures(reading(last=7.6, prev_close=5.0, offering_recent=True, vwap=7.0, hod=7.7,
                              bid=7.59, ask=7.61)) == []


def test_a_high_made_after_seven_is_not_the_back_side():
    assert m.failures(reading(hod=9.0, hod_min=7 * 60, vwap=6.0)) == []


def test_an_unknown_float_is_not_a_failure_and_unknown_offering_is_a_note():
    assert m.failures(reading(float_shares=None, offering_recent=None)) == []
    s = m.scan([reading(offering_recent=None)])
    assert s.notes == {"offering_unknown": 1}


def test_rvol_by_time_of_day():
    assert m.rvol_tod(500_000.0, [100_000.0] * 25) == pytest.approx(5.0)
    assert m.rvol_tod(500_000.0, []) is None
    assert m.rvol_tod(500_000.0, [0.0] * 20) == pytest.approx(500.0)          # the floor: 1,000 shares
    assert m.rvol_tod(500_000.0, [1e9] * 5 + [100_000.0] * 20) == pytest.approx(5.0)   # the last 20 only


def test_ranking_by_change_then_dollar_volume_and_the_top_three():
    rs = [reading(symbol="B", last=7.0, hod=7.1, bid=6.99, ask=7.01, dollar_volume=1e7),
          reading(symbol="A", last=7.0, hod=7.1, bid=6.99, ask=7.01, dollar_volume=2e7),
          reading(symbol="C", last=8.0, hod=8.1, bid=7.99, ask=8.01),
          reading(symbol="D", last=6.6, hod=6.7, bid=6.59, ask=6.61),
          reading(symbol="E", rvol=1.0)]
    s = m.scan(rs)
    assert [r.symbol for r in s.qualifying] == ["C", "A", "B", "D"]
    assert [(c.rank, c.symbol, c.size) for c in s.candidates] == [(1, "C", 1.0), (2, "A", 1.0), (3, "B", 1.0)]
    assert s.failed == {"rvol": 1}


def test_unknown_float_only_at_rank_one_with_fifty_times_and_half_size():
    top = reading(symbol="U", last=9.0, hod=9.1, bid=8.99, ask=9.01, float_shares=None, rvol=60.0)
    other = reading(symbol="K")
    s = m.scan([top, other])
    assert [(c.rank, c.symbol, c.size) for c in s.candidates] == [(1, "U", 0.5), (2, "K", 1.0)]
    s = m.scan([replace(top, rvol=49.0), other])                  # the leader is not admitted: the scan sits out
    assert s.candidates == () and s.notes == {"leader_failed": 1, "leader_float_unknown": 1}
    second = reading(symbol="V", last=6.6, hod=6.7, bid=6.59, ask=6.61, float_shares=None, rvol=90.0)
    s = m.scan([reading(symbol="K", last=8.0, hod=8.1, bid=7.99, ask=8.01), second,
                reading(symbol="L", last=6.55, hod=6.7, bid=6.54, ask=6.56),
                reading(symbol="M", last=6.52, hod=6.7, bid=6.51, ask=6.53)])
    assert [(c.rank, c.symbol) for c in s.candidates] == [(1, "K"), (3, "L")]    # rank 2 dropped, not refilled


def test_no_name_no_candidate():
    s = m.scan([])
    assert s.candidates == () and s.qualifying == ()


# ---- DEC-0088 rules b, c and d ------------------------------------------------------------------------------------------
def test_news_before_the_open_needs_an_item_in_the_last_day():
    assert m.failures(reading(fresh_news=False)) == ["news"]
    assert m.failures(reading(fresh_news=None)) == ["news_unknown"]           # never passes silently
    assert m.failures(reading(fresh_news=False, minute=9 * 60 + 29)) == ["news"]


def test_no_news_condition_from_the_open():
    assert m.failures(reading(fresh_news=False, minute=9 * 60 + 30)) == []
    assert m.failures(reading(fresh_news=None, minute=9 * 60 + 45)) == []


def test_news_unknown_is_counted_for_the_page():
    s = m.scan([reading(fresh_news=None)])
    assert s.failed == {"news_unknown": 1} and s.candidates == ()


def test_the_leader_failing_any_rule_sits_the_minute_out():
    lead = reading(symbol="L", last=9.0, hod=9.1, bid=8.99, ask=9.01, volume=500_000.0)   # +80%, fails volume
    s = m.scan([lead, reading(symbol="K")])
    assert [r.symbol for r in s.qualifying] == ["K"] and s.candidates == ()
    assert s.notes == {"leader_failed": 1, "leader_volume": 1}


def test_the_leader_is_ranked_before_the_other_rules_but_only_in_the_price_band():
    high = reading(symbol="H", last=25.0, prev_close=10.0, hod=25.5, vwap=24.0, bid=24.99, ask=25.01)  # over $20
    small = reading(symbol="S", last=6.4)                                     # +28%: not in the pool
    s = m.scan([high, small, reading(symbol="K")])
    assert [(c.rank, c.symbol) for c in s.candidates] == [(1, "K")] and "leader_failed" not in s.notes


def test_a_qualifying_leader_keeps_the_top_three():
    s = m.scan([reading(symbol="L", last=9.0, hod=9.1, bid=8.99, ask=9.01), reading(symbol="K")])
    assert [(c.rank, c.symbol) for c in s.candidates] == [(1, "L"), (2, "K")]


def test_a_foreign_listing_is_a_candidate_marked_foreign():
    s = m.scan([reading(symbol="F", foreign=True)])
    assert m.failures(reading(foreign=True)) == []
    assert [(c.symbol, c.size, c.foreign) for c in s.candidates] == [("F", 1.0, True)]


def test_a_name_without_a_daily_chart_fails_room_unknown():
    assert m.failures(reading(room_known=False)) == ["room_unknown"]
    assert m.scan([reading(room_known=False)]).failed == {"room_unknown": 1}
