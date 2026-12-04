"""The stocks desk's pre-registered stop (DEC-0037): three triggers, a latch, and a reset that needs a record."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
import yaml

from wt.risk import stop_rule
from wt.risk.virtual_account import STOP_RULE_PREFIX, StateError, VirtualAccount, reset_latch

ROOT = Path(__file__).resolve().parents[2]
RULE = stop_rule.StopRule(decision="DEC-0037", cum_r_max_loss=-6.0, review_at_trades=30, stop_date=dt.date(2027, 1, 30))


def closed(r: float, i: int, estimated: bool = False) -> dict:
    return {"event": "trade_closed", "trade_id": f"2026-10-{i:02d}-B-QQQM-0", "day": f"2026-10-{i:02d}", "R": r,
            "exit_price_estimated": estimated}


def test_the_shipped_config_carries_the_rule_and_names_its_record():
    rule = stop_rule.load()
    assert rule == RULE
    cfg = yaml.safe_load((ROOT / "config/risk.yaml").read_text())["B"]["stop_rule"]
    assert cfg["decision"] == "DEC-0037"


def test_only_real_closed_trades_count_once():
    rows = [closed(-1.0, 1), closed(-1.0, 1), closed(0.5, 2, estimated=True), {"event": "decision"},
            {"event": "trade_closed", "trade_id": "x", "origin": "orphan", "R": -5.0}, closed(0.2, 3),
            {"event": "trade_closed", "trade_id": "b", "day": "2026-10-04", "R": True}]
    assert stop_rule.rs_of(rows) == [-1.0, 0.2]


def test_cumulative_loss_fires_first():
    rows = [closed(-1.0, i) for i in range(1, 7)]
    fired = stop_rule.evaluate(RULE, rows, dt.date(2026, 10, 24))
    assert fired is not None and fired.kind == "cum_r" and "-6.00R" in fired.detail
    assert stop_rule.evaluate(RULE, rows[:-1], dt.date(2026, 10, 24)) is None


def test_the_review_fires_at_the_count_only_when_the_upper_bound_is_below_zero():
    losing = [closed(-0.4 if i % 2 else 0.1, i) for i in range(1, 31)]           # cum -4.5: above the cum_r line
    fired = stop_rule.evaluate(RULE, losing, dt.date(2026, 12, 1))
    assert fired is not None and fired.kind == "review" and "below zero" in fired.detail
    doubtful = [closed(-0.5 if i % 2 else 0.4, i) for i in range(1, 31)]        # mean -0.05, upper bound above zero
    assert stop_rule.evaluate(RULE, doubtful, dt.date(2026, 12, 1)) is None
    assert stop_rule.evaluate(RULE, losing[:29], dt.date(2026, 12, 1)) is None    # under the count: no review yet
    assert stop_rule.evaluate(RULE, [closed(-5.9999, 1)], dt.date(2026, 12, 1)) is None
    assert stop_rule.evaluate(RULE, [closed(-2.1, 1), closed(-1.9, 2), closed(-2.0, 3)], dt.date(2026, 12, 1)) is not None


def test_the_date_fires_whatever_the_count():
    assert stop_rule.evaluate(RULE, [], dt.date(2027, 1, 29)) is None
    fired = stop_rule.evaluate(RULE, [], dt.date(2027, 1, 30))
    assert fired is not None and fired.kind == "date" and "0 trades" in fired.detail


def test_the_latch_reason_carries_the_prefix_and_the_record():
    reason = stop_rule.latch_reason(stop_rule.Stop("cum_r", "x"), RULE)
    assert reason.startswith(STOP_RULE_PREFIX) and reason.endswith("(DEC-0037)")


def test_the_scorecard_line_says_where_each_trigger_stands():
    line = stop_rule.state_line(RULE, [closed(-1.0, 1)], dt.date(2026, 10, 24))
    assert line.startswith("- Stop rule (DEC-0037): cumulative -1.00R of -6.0R · 1 of 30 trades to the review")
    assert "FIRED" not in line
    fired = stop_rule.state_line(RULE, [closed(-1.0, i) for i in range(1, 7)], dt.date(2026, 10, 24))
    assert "**FIRED: cum_r" in fired


def test_a_stop_rule_latch_is_cleared_only_with_a_decision_record(tmp_path, monkeypatch):
    path = tmp_path / "virtual_account.json"
    va = VirtualAccount()
    va.latch(stop_rule.latch_reason(stop_rule.Stop("cum_r", "cumulative -6.00R"), RULE))
    va.save(path)
    with pytest.raises(StateError, match="only a new decision record clears it"):
        reset_latch(path, "losses look like noise, resuming")
    with pytest.raises(StateError, match="not the rule's own"):
        reset_latch(path, "DEC-0037 says resume")                                  # the rule's own record is not new
    with pytest.raises(StateError, match="no such decision record"):
        reset_latch(path, "DEC-9999 resumes B")                                    # a record that was never written
    assert VirtualAccount.load(path).latched
    import wt.risk.virtual_account as va_mod
    registry = tmp_path / "decisions"
    registry.mkdir()
    (registry / "DEC-0041-b-resumes-with-a-wider-stop.md").write_text("# DEC-0041")
    monkeypatch.setattr(va_mod, "DECISIONS_DIR", registry)
    cleared = reset_latch(path, "DEC-0041 resumes B with a wider stop after the review")
    assert not cleared.latched and cleared.latch_history[-1]["note"].startswith("DEC-0041")


def test_an_ordinary_latch_still_clears_with_a_plain_reason(tmp_path):
    path = tmp_path / "virtual_account.json"
    va = VirtualAccount()
    va.latch("daily loss limit -2%")
    va.save(path)
    assert not reset_latch(path, "new session, limits reviewed").latched


def test_a_config_without_a_record_id_is_refused(tmp_path):
    bad = tmp_path / "risk.yaml"
    bad.write_text("B:\n  stop_rule: {decision: later, cum_r_max_loss: -6, review_at_trades: 30, stop_date: 2027-01-30}\n")
    with pytest.raises(ValueError, match="decision record id"):
        stop_rule.load("B", bad)
    none = tmp_path / "none.yaml"
    none.write_text("B: {allowlist: [QQQM]}\n")
    assert stop_rule.load("B", none) is None


def test_the_dashboard_view_says_where_each_trigger_stands(monkeypatch):
    from wt.ops import status
    now = dt.datetime(2026, 10, 24, 21, 0, tzinfo=dt.UTC)
    rows = [closed(-1.0, 1), closed(-0.94, 2), closed(-1.0, 3), closed(0.0, 4, estimated=True)]   # the estimate never counts
    assert status.stop_rule_view(rows, now) == {"present": True, "decision": "DEC-0037", "cum_r": -2.94, "cum_r_max_loss": -6.0,
                                                "trades": 3, "review_at_trades": 30, "stop_date": "2027-01-30", "fired": None}
    assert status.stop_rule_view([closed(-3.0, 1), closed(-3.0, 2)], now)["fired"] == "cum_r"
    assert status.stop_rule_view(rows, dt.datetime(2027, 1, 30, 15, 0, tzinfo=dt.UTC))["fired"] == "date"
    monkeypatch.setattr(stop_rule, "load", lambda strategy="B": None)
    assert status.stop_rule_view(rows, now) == {"present": False}


# ---- sleeve S counts only the trial switched on, from its switch-on date (DEC-0066 note of 2026-12-02) -------------
S_RULE = stop_rule.StopRule(decision="DEC-0066", cum_r_max_loss=-6.0, review_at_trades=30,
                            stop_date=dt.date(2027, 3, 31), trial="HYP-0076", since=dt.date(2026, 12, 8))


def s_closed(r: float, day: str, trial: str, i: int = 0) -> dict:
    return {"event": "trade_closed", "trade_id": f"{day}-S-{trial}-{i}", "day": day, "trial": trial, "R": r,
            "origin": "entry", "exit_price_estimated": False}


def test_earlier_trials_losses_do_not_count_under_a_scope():
    earlier = [s_closed(-2.0, "2026-11-24", "HYP-0071"), s_closed(-2.0, "2026-11-26", "HYP-0072"),
               s_closed(-2.0, "2026-11-28", "HYP-0072", 1), s_closed(-2.0, "2026-11-20", "HYP-0070")]
    assert stop_rule.rs_of(earlier, S_RULE) == []
    assert stop_rule.evaluate(S_RULE, earlier, dt.date(2026, 12, 9)) is None
    unscoped = stop_rule.StopRule("DEC-0066", -6.0, 30, dt.date(2027, 3, 31))
    fired = stop_rule.evaluate(unscoped, earlier, dt.date(2026, 12, 9))          # pooled, the same rows latch
    assert fired is not None and fired.kind == "cum_r"


def test_the_scoped_trials_losses_count_from_its_date_only():
    rows = [s_closed(-2.0, "2026-12-05", "HYP-0076"),                          # before the switch-on date: out
            s_closed(-1.0, "2026-12-08", "HYP-0072"),                          # another trial on the date: out
            *[s_closed(-2.0, f"2026-12-{d:02d}", "HYP-0076") for d in (8, 9)],
            {"event": "trade_closed", "trade_id": "no-trial", "day": "2026-12-10", "R": -3.0, "origin": "entry"}]
    assert stop_rule.rs_of(rows, S_RULE) == [-2.0, -2.0]
    assert stop_rule.evaluate(S_RULE, rows, dt.date(2026, 12, 11)) is None
    more = [*rows, s_closed(-2.0, "2026-12-11", "HYP-0076")]
    fired = stop_rule.evaluate(S_RULE, more, dt.date(2026, 12, 12))
    assert fired is not None and fired.kind == "cum_r" and "over 3 trades" in fired.detail


def test_the_review_counts_only_the_scoped_trials_trades():
    old = [s_closed(-0.4, f"2026-11-{d:02d}", "HYP-0072") for d in range(1, 30)]          # 29 earlier losers
    v2 = [s_closed(-0.4 if i % 2 else 0.1, f"2026-12-{8 + i // 6:02d}", "HYP-0076", i) for i in range(1, 30)]
    assert stop_rule.evaluate(S_RULE, old + v2, dt.date(2027, 1, 5)) is None        # 29 v2 trades: no review yet
    line = stop_rule.state_line(S_RULE, old + v2, dt.date(2027, 1, 5))
    assert line.startswith("- Stop rule (DEC-0066, HYP-0076 since 2026-12-08): cumulative")
    assert "29 of 30 trades to the review" in line
    v2.append(s_closed(-0.4, "2026-12-20", "HYP-0076", 30))
    fired = stop_rule.evaluate(S_RULE, old + v2, dt.date(2027, 1, 5))
    assert fired is not None and fired.kind == "review" and fired.detail.startswith("30 trades")


def test_without_a_scope_every_trial_counts_as_before(tmp_path):
    cfg = tmp_path / "risk.yaml"
    cfg.write_text("S:\n  stop_rule: {decision: DEC-0066, cum_r_max_loss: -6.0, review_at_trades: 30, "
                   "stop_date: 2027-03-31}\n")
    rule = stop_rule.load("S", cfg)
    assert rule is not None and rule.trial is None and rule.since is None
    rows = [s_closed(-1.0, "2026-11-26", "HYP-0072"), s_closed(-1.0, "2026-12-09", "HYP-0076"),
            {"event": "trade_closed", "trade_id": "t", "day": "2026-11-01", "R": -1.0}]
    assert stop_rule.rs_of(rows, rule) == stop_rule.rs_of(rows) == [-1.0, -1.0, -1.0]
    assert stop_rule.state_line(rule, rows, dt.date(2026, 12, 9)).startswith("- Stop rule (DEC-0066): cumulative")


def test_a_scope_is_read_from_the_config_and_needs_both_a_trial_and_a_date(tmp_path):
    cfg = tmp_path / "risk.yaml"
    base = "S:\n  stop_rule: {decision: DEC-0066, cum_r_max_loss: -6.0, review_at_trades: 30, stop_date: 2027-03-31"
    cfg.write_text(base + ", counts: {trial: HYP-0076, since: 2026-12-08}}\n")
    assert stop_rule.load("S", cfg) == S_RULE
    for bad in ("{trial: HYP-0076}", "{since: 2026-12-08}", "HYP-0076", "{trial: v2, since: 2026-12-08}"):
        cfg.write_text(base + f", counts: {bad}}}\n")
        with pytest.raises(ValueError, match="stop_rule.counts"):
            stop_rule.load("S", cfg)


def test_the_shipped_config_scopes_sleeve_s_once_gap_hunter_v2_is_switched_on():
    """The owner's decision of 2026-12-02 (DEC-0066 note): with HYP-0076 switched on, S.stop_rule.counts names it
    and its switch-on date, in the same change, so the earlier trials' trades never latch it."""
    s = yaml.safe_load((ROOT / "config/risk.yaml").read_text())["S"]
    rule = stop_rule.load("S")
    assert rule is not None and rule.cum_r_max_loss == -6.0 and rule.review_at_trades == 30
    if "HYP-0076" in s.get("switched_on", []):
        assert rule.trial == "HYP-0076" and rule.since is not None
    if "HYP-0079" in s.get("switched_on", []):                     # DEC-0090: HYP-0079's trades only, from its switch-on
        assert rule.trial == "HYP-0079" and rule.since is not None
