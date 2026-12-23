"""DEC-0091's shadow arms on the options clone: `trail_next` (HYP-0080) in the second book, `or_reclaim` (HYP-0081)
as virtual own trades. Virtual only: the control's decisions, orders, journal rows and plans are compared raw with the
arms on and off."""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import test_options_clone_research_arms as tra
import yaml
from test_options_clone_strategy import bar

from wt.live import runner_o
from wt.options import opening_range as orr
from wt.options import or_reclaim_verdict as orv
from wt.options import shadow, shadow2, setups
from wt.options import trail_next as tn
from wt.options import trail_next_verdict as tnv
from wt.options.regime import NEW_YORK, Bar, Tape

ROOT = Path(__file__).resolve().parents[2]
RAW = yaml.safe_load((ROOT / "config" / "options_clone.yaml").read_text())
EX = RAW["exits"]
FEE = float(RAW["costs"]["fee_per_contract_each_way"])
SYM = "SPY261019C00582000"
TID = "2026-10-19-O-1"
ALL3 = {"time_mid": {"enabled": True}, "trail_next": {"enabled": True}, "or_reclaim": {"enabled": True}}
ON3 = {**tra.CFG, "research_arms": {**tra.CFG["research_arms"], "shadow2": ALL3}}


def at(hhmm: str, s: int = 0) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    return dt.datetime(2026, 10, 19, h, m, s, tzinfo=NEW_YORK)


def tape(close: float = 582.0, ema: float = 581.5) -> Tape:
    return Tape(close=close, vwap=581.0, ema_fast=ema, ema_slow=581.0, atr=0.5, day_high=583.0, day_low=579.0,
                last_range=0.4, word="trend-up")


def book(arms: tuple[str, ...] = ("trail_next",)) -> shadow2.Book2:
    return shadow2.Book2("2026-10-19", arms, EX, FEE, at("15:10"))


def filled(bk: shadow2.Book2, following: float | None = 586.0) -> list[dict[str, Any]]:
    return bk.on_fill(TID, "SPY", SYM, "call", "retest", 580.0, 584.0, 1.00, at("10:26").isoformat(), at("10:26"),
                      following)


def two_min(end: str, c: float, low: float | None = None) -> Bar:
    e = at(end)
    return Bar(e - dt.timedelta(minutes=2), e, c, c + 0.05, c - 0.05 if low is None else low, c, 1000.0, c * 1000.0)


# ---------------------------------------------------------------- config and imports
def test_the_parity_baseline_has_every_arm_off():
    """The "off" run of every parity test is tra.CFG: it must stay off whatever the repository config switches on."""
    ra = tra.CFG["research_arms"]
    assert ra["enabled"] is False
    assert shadow2.arms_on(ra["shadow2"]) == () and shadow2.arms_on(ra["shadow2"], (orr.ARM,)) == ()
    assert set(ra["shadow2"]) == set(RAW["research_arms"]["shadow2"])


def test_or_reclaim_alone_is_off_and_the_controls_hash_and_windows_are_as_frozen():
    ra = RAW["research_arms"]
    assert ra["enabled"] is False
    assert ra["shadow2"]["trail_next"] == {"enabled": True} and ra["shadow2"]["or_reclaim"] == {"enabled": False}
    assert runner_o.control_config_hash(RAW) == "47c51234229b2842"
    assert runner_o.exits_order_hash(RAW) == tnv.EXITS_ORDER
    assert runner_o.or_window_hash(RAW) == orv.OR_WINDOW
    assert shadow2.arms_on(ALL3) == ("time_mid", "trail_next")
    assert shadow2.arms_on(ALL3, (orr.ARM,)) == ("or_reclaim",)
    assert shadow2.arms_on({"or_reclaim": {"enabled": "yes"}}, (orr.ARM,)) == ()


def test_the_new_modules_import_no_order_path():
    allowed = {"__future__", "datetime", "collections", "collections.abc", "dataclasses", "typing", "numpy",
               "wt.options", "wt.options.regime", "wt.options.shadow", "wt.options.time_mid_verdict"}
    for name in ("trail_next.py", "opening_range.py", "trail_next_verdict.py", "or_reclaim_verdict.py"):
        tree = ast.parse((ROOT / "src" / "wt" / "options" / name).read_text())
        imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
            {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert imported <= allowed, (name, imported - allowed)
    code = ("import sys, wt.options.shadow2, wt.options.opening_range, wt.options.trail_next_verdict, "
            "wt.options.or_reclaim_verdict; print(sorted(m for m in sys.modules if "
            "m.startswith(('wt.oms', 'wt.brokers', 'wt.risk', 'wt.live', 'requests', 'alpaca'))))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": str(ROOT / "src")})
    assert out.stdout.strip() == "[]"


def test_the_opening_range_arm_has_no_put_path():
    src = (ROOT / "src" / "wt" / "options" / "opening_range.py").read_text()
    code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith(("#", "-", "`")))
    assert '"put"' not in code and "'put'" not in code


# ---------------------------------------------------------------- trail_next: the split
def test_the_following_mark_is_the_next_mark_beyond_the_controls_next_mark():
    marks = [("PDL", 576.0), ("PDH", 581.0), ("PWH", 584.0), ("PMH", 586.0), ("PMOH", 590.0)]
    assert tn.following_mark("call", 584.0, marks) == 586.0
    assert tn.following_mark("put", 581.0, marks) == 576.0
    assert tn.following_mark("call", 590.0, marks) is None and tn.following_mark("call", None, marks) is None


def test_a_target_decision_splits_a_unit_that_keeps_the_controls_next_mark():
    bk = book()
    filled(bk)
    (rec,) = bk.control_decided(TID, "target", 1.50, 1.54, True, True, at("10:40"))
    assert rec["event"] == "split" and rec["split"] == "unit" and rec["keep_next"] is True
    assert bk.control_closed(TID, "target", 1.50, at("10:40", 10)) == []          # the unit stays open
    assert bk.step(at("10:41"), {SYM: (1.60, 1.64)}, {}, {"SPY": tape(583.0)}) == []
    (rec,) = bk.step(at("10:42"), {SYM: (1.80, 1.84)}, {}, {"SPY": tape(584.0)})
    assert rec["exit_reason"] == "next-level" and rec["exit_fill"] == 1.80
    assert rec["rop"] == shadow2.rop_of(1.00, 1.80, FEE) and rec["control_rop"] == shadow2.rop_of(1.00, 1.50, FEE)


def test_a_next_level_split_trails_to_the_following_mark():
    bk = book()
    filled(bk)
    bk.control_decided(TID, "next-level", 1.70, 1.74, True, True, at("10:40"))
    bk.control_closed(TID, "next-level", 1.70, at("10:40", 5))
    assert bk.step(at("10:41"), {SYM: (1.60, 1.64)}, {}, {"SPY": tape(584.5)}) == []   # the next mark is not an exit
    (rec,) = bk.step(at("10:50"), {SYM: (2.40, 2.44)}, {}, {"SPY": tape(586.0)})
    assert rec["exit_reason"] == "following-mark" and rec["exit_fill"] == 2.40


def test_a_finished_bar_after_the_split_closing_through_the_ema9_ends_the_trail():
    bk = book()
    filled(bk, following=None)
    bk.control_decided(TID, "next-level", 1.70, 1.74, True, True, at("10:40"))
    before = [two_min("10:40", 583.0)]
    assert bk.step(at("10:41"), {SYM: (1.60, 1.64)}, {"SPY": before}, {"SPY": tape(583.0, ema=583.5)}) == []
    after = before + [two_min("10:42", 583.0)]
    (rec,) = bk.step(at("10:42", 5), {SYM: (1.55, 1.59)}, {"SPY": after}, {"SPY": tape(583.0, ema=583.5)})
    assert rec["exit_reason"] == "trail" and rec["exit_fill"] == 1.55


def test_after_the_split_the_premium_breakeven_time_and_chart_stops_do_not_apply():
    bk = book()
    filled(bk, following=None)
    bk.control_decided(TID, "next-level", 1.70, 1.74, True, True, at("10:40"))
    low = [two_min("10:42", 579.0)]                                            # below the invalidation (580)
    assert bk.step(at("10:43"), {SYM: (0.50, 0.54)}, {"SPY": low}, {"SPY": tape(579.0, ema=578.0)}) == []


@pytest.mark.parametrize("reason", ["time", "premium", "breakeven", "chart", "day-loss", "blind"])
def test_any_other_first_close_event_closes_it_with_the_control_and_is_no_unit(reason):
    bk = book()
    filled(bk)
    assert bk.control_decided(TID, reason, 0.90, 0.94, True, False, at("10:31")) == []
    (rec,) = bk.control_closed(TID, "target", 0.91, at("10:32"))          # a resting target filled while exiting
    assert rec["exit_reason"] == "with-control:target" and rec["split"] == "" and rec["control_reason"] == reason
    assert rec["rop"] == rec["control_rop"]


def test_a_resting_target_fill_with_no_decision_before_it_is_a_split_at_its_booking():
    bk = book()
    filled(bk)
    (rec,) = bk.control_closed(TID, "target", 1.50, at("10:40"))
    assert rec["event"] == "split" and rec["split"] == "unit" and rec["split_bid"] is None and rec["keep_next"]
    assert rec["control_exit_fill"] == 1.50 and rec["state"] == "open"
    (rec,) = bk.step(at("15:10"), {SYM: (1.65, 1.69)}, {}, {"SPY": tape(583.0)})
    assert rec["exit_reason"] == "flatten" and rec["control_rop"] == shadow2.rop_of(1.00, 1.50, FEE)


def test_a_broker_stop_fill_with_no_decision_closes_it_with_the_control():
    bk = book()
    filled(bk)
    (rec,) = bk.control_closed(TID, "broker-stop", 0.75, at("10:40"))
    assert rec["exit_reason"] == "with-control:broker-stop" and rec["exit_fill"] == 0.75


def test_later_control_decisions_and_its_close_leave_a_unit_alone():
    bk = book()
    filled(bk)
    bk.control_decided(TID, "target", 1.50, 1.54, True, True, at("10:40"))
    assert bk.control_safety(TID, "day-loss", at("10:41")) == []
    assert bk.control_decided(TID, "day-loss", 1.40, 1.44, True, True, at("10:41")) == []
    assert bk.control_closed(TID, "target", None, at("10:42")) == []
    (v,) = bk.trades
    assert v.state == "open" and v.split == "unit" and v.control_safety == ""


# ---------------------------------------------------------------- trail_next: the safety exits
def unit_on_target(bk: shadow2.Book2) -> None:
    filled(bk, following=None)
    bk.control_decided(TID, "target", 1.50, 1.54, True, True, at("10:40"))
    bk.control_closed(TID, "target", 1.50, at("10:40", 5))


def test_the_kill_file_closes_a_unit_at_the_bid():
    bk = book()
    unit_on_target(bk)
    (rec,) = bk.step(at("10:41"), {SYM: (1.52, 1.56)}, {}, {"SPY": tape(583.0)}, killed=True)
    assert rec["exit_reason"] == "kill" and rec["exit_fill"] == 1.52


def test_a_stalled_stock_feed_closes_a_unit_at_its_last_bid_without_a_quote():
    bk = book()
    unit_on_target(bk)
    bk.step(at("10:41"), {SYM: (1.52, 1.56)}, {}, {"SPY": tape(583.0)})
    (rec,) = bk.step(at("10:41", 30), {}, {}, {}, stalled={"SPY"})
    assert rec["exit_reason"] == "stock-feed-stalled:last-bid" and rec["exit_fill"] == 1.52


def test_no_quote_for_more_than_120_seconds_is_blind_at_the_last_bid():
    bk = book()
    unit_on_target(bk)
    bk.step(at("10:41"), {SYM: (1.52, 1.56)}, {}, {"SPY": tape(583.0)})
    ema_cross = [two_min("10:42", 582.0)]
    assert bk.step(at("10:43"), {}, {"SPY": ema_cross}, {"SPY": tape(582.0, ema=583.0)}) == []   # 120 s: waits
    (rec,) = bk.step(at("10:43", 1), {}, {}, {})
    assert rec["exit_reason"] == "blind:last-bid" and rec["exit_fill"] == 1.52


def test_the_flatten_closes_a_unit_with_or_without_a_quote():
    bk = book()
    unit_on_target(bk)
    (rec,) = bk.step(at("15:10"), {}, {}, {})
    assert rec["exit_reason"] == "flatten:last-bid" and rec["exit_fill"] == 1.50


def test_a_restart_keeps_the_trails_state():
    bk = book()
    recs = filled(bk) + bk.control_decided(TID, "target", 1.50, 1.54, True, True, at("10:40"))
    recs += bk.step(at("10:41"), {SYM: (1.52, 1.56)}, {}, {"SPY": tape(583.0)})
    again = book()
    again.restore(recs, at("10:50"))
    (v,) = again.trades
    assert v.split == "unit" and v.keep_next and v.following == 586.0 and v.last_bid == 1.50
    assert v.bid_at == at("10:50").isoformat()                       # the blind clock restarts with the runner
    assert again.step(at("10:51"), {}, {}, {}) == []


def test_both_mirror_arms_on_the_same_fill_split_on_their_own_reasons():
    bk = book(("time_mid", "trail_next"))
    filled(bk)
    (rec,) = bk.control_decided(TID, "time", 1.01, 1.05, True, False, at("10:31"))
    assert rec["arm"] == "time_mid" and rec["split"] == "unit"
    (rec,) = bk.control_closed(TID, "time", 1.01, at("10:31", 10))
    assert rec["arm"] == "trail_next" and rec["exit_reason"] == "with-control:time"
    assert {v.arm: v.state for v in bk.trades} == {"time_mid": "open", "trail_next": "closed"}


# ---------------------------------------------------------------- or_reclaim: the range and the trigger
def session_bars(lows: dict[int, float], closes: dict[int, float], n: int) -> list[Bar]:
    """n 2-minute bars from 09:30 at 581.0, with chosen lows and closes; bars 0-2 (to 09:36) make the range."""
    out = []
    for i in range(n):
        c = closes.get(i, 581.0)
        out.append(bar(i, c, max(c, 581.0) + 0.1, lows.get(i, min(c, 581.0) - 0.1), c))
    return out


def test_the_range_is_the_bars_ending_by_0936_and_none_without_one():
    bs = session_bars({1: 580.0}, {}, 10)
    assert orr.opening_range(bs) == (581.1, 580.0)
    assert orr.opening_range(bs[3:]) is None
    assert orr.opening_range([bs[0], bs[2]]) == (581.1, 580.9)                # a missing bar is allowed


def test_a_sweep_before_ten_and_a_close_back_above_after_ten_is_a_call():
    # range low 580.9; bar 12 (ends 09:56) sweeps to 579.5 and closes 580.5; bar 13 (09:58) closes 580.6;
    # bar 14 (10:00) closes back above
    bs = session_bars({12: 579.5}, {12: 580.5, 13: 580.6, 14: 581.2}, 15)
    sig = orr.trigger(bs)
    assert sig is not None and sig.side == "call" and sig.setup == "or_reclaim"
    assert sig.level == setups.Mark("ORL", 580.9) and sig.entry == 581.2 and sig.bar_end == "10:00"
    assert sig.invalidation == 579.5


def test_no_signal_before_ten_after_1430_or_beyond_six_bars():
    early = session_bars({10: 579.5}, {10: 580.5, 11: 581.2}, 12)                # entry bar ends 09:54
    assert orr.trigger(early) is None
    far = session_bars({12: 579.5}, {k: 580.5 for k in range(12, 20)} | {20: 581.2}, 21)
    assert orr.trigger(far) is None                                            # the sweep 8 bars back
    on_time = session_bars({148: 579.5}, {148: 580.5, 149: 581.2}, 150)       # entry bar ends 14:30: inside
    assert orr.trigger(on_time) is not None
    late = session_bars({149: 579.5}, {149: 580.5, 150: 581.2}, 151)          # entry bar ends 14:32
    assert orr.trigger(late) is None


def test_only_the_first_close_back_above_is_an_entry_and_the_high_is_never_a_trigger():
    bs = session_bars({14: 579.5}, {14: 580.5, 15: 581.2, 16: 581.3}, 17)
    assert orr.trigger(bs[:16]) is not None and orr.trigger(bs) is None
    high = session_bars({}, {14: 581.5, 15: 581.0}, 16)                       # above the high, then back inside
    high[14] = Bar(high[14].start, high[14].end, 581.0, 582.5, 580.95, 581.5, 1000.0, 581500.0)
    assert orr.trigger(high) is None


# ---------------------------------------------------------------- or_reclaim: the book
def virtual(root: str = "SPY", bar_end: str = "10:00", limit: float | None = 1.02) -> shadow.Virtual:
    return shadow.Virtual(orr.ARM, orr.vid_of("2026-10-19", root, bar_end), root, SYM, "call", orr.SETUP, "ORL",
                          580.9, 579.5, 584.0, bar_end, limit=limit, deadline=at("10:02").isoformat())


def test_the_caps_one_open_two_a_session_one_a_name():
    ob = orr.OrBook("2026-10-19", EX, FEE, at("15:10"))
    (rec,) = ob.signal(virtual(), True, {}, at("10:00", 5))
    assert rec["event"] == "pending" and ob.capped("QQQ") == "arm-busy"
    assert ob.signal(virtual(), True, {}, at("10:00", 6)) == []                  # the same id again
    ob.step(at("10:00", 10), {SYM: (0.98, 1.00)}, {}, {})
    ob.step(at("10:30"), {SYM: (0.70, 0.74)}, {}, {})                           # the premium stop
    assert ob.capped("SPY") == "name-taken" and ob.capped("QQQ") is None
    (rec,) = ob.signal(virtual("QQQ", "10:40"), True, {}, at("10:40", 5))
    assert rec["event"] == "pending"
    ob.trades[-1].state = "closed"
    assert ob.capped("IWM") == "max-entries"
    (rec,) = ob.signal(virtual("IWM", "11:00"), True, {}, at("11:00", 5))
    assert rec["event"] == "signal" and rec["refused"] == "max-entries"


def test_an_entry_fills_at_the_ask_within_the_limit_or_is_unfilled_and_exits_as_the_control():
    ob = orr.OrBook("2026-10-19", EX, FEE, at("15:10"))
    ob.signal(virtual(), True, {}, at("10:00", 5))
    assert ob.step(at("10:00", 10), {SYM: (1.00, 1.05)}, {}, {}) == []        # above the limit: waits
    (rec,) = ob.step(at("10:00", 20), {SYM: (0.98, 1.01)}, {}, {})
    assert rec["event"] == "filled" and rec["fill"] == 1.01
    (rec,) = ob.step(at("10:10"), {SYM: (1.30, 1.34)}, {}, {})                # +25%: the stop moves to the fill
    assert rec["event"] == "breakeven"
    (rec,) = ob.step(at("10:11"), {SYM: (1.53, 1.57)}, {}, {})
    assert rec["exit_reason"] == "target" and rec["exit_fill"] == 1.53
    ob2 = orr.OrBook("2026-10-19", EX, FEE, at("15:10"))
    ob2.signal(virtual(), True, {}, at("10:00", 5))
    (rec,) = ob2.step(at("10:02", 1), {SYM: (1.00, 1.05)}, {}, {})
    assert rec["event"] == "unfilled" and ob2.capped("SPY") is None


def test_a_refused_signal_is_written_once_and_a_restart_remembers_it():
    ob = orr.OrBook("2026-10-19", EX, FEE, at("15:10"))
    recs = ob.signal(virtual(), False, {"gates": {}}, at("10:00", 5))
    assert recs[0]["refused"] == "gates"
    again = orr.OrBook("2026-10-19", EX, FEE, at("15:10"))
    again.restore(recs + [{"arm": "time_mid", "vid": "x", "event": "filled"}])
    assert again.signal(virtual(), True, {}, at("10:00", 9)) == [] and again.trades == []


# ---------------------------------------------------------------- the runner
def test_the_control_is_byte_identical_with_all_three_arms_on_and_off(tmp_path, monkeypatch):
    off = tra.session_run(tmp_path / "off", monkeypatch, tra.CFG)
    on = tra.session_run(tmp_path / "on", monkeypatch, ON3)
    assert on["decisions"] == off["decisions"]                                # raw: nothing stripped
    assert not any("arms" in s for d in on["decisions"] for s in json.loads(d).get("signals", []))
    assert on["orders"] == off["orders"] and on["rows"] == off["rows"] and on["plans"] == off["plans"]
    assert on["calls"] == off["calls"]                                        # no or_reclaim signal: no chain read
    trail = [x for x in on["shadow"] if x.get("arm") == "trail_next"]
    assert [x["event"] for x in trail] == ["filled", "closed"] and trail[1]["exit_reason"] == "with-control:time"
    assert all(x["or_window"] == orv.OR_WINDOW and x["exits_order"] == tnv.EXITS_ORDER for x in on["shadow"])
    assert not [x for x in on["shadow"] if x.get("arm") == orr.ARM]
    assert on["r"].arms_cfg == {} and on["r"].shadow is None


def test_an_or_reclaim_signal_reads_the_chain_after_the_control_and_changes_nothing_of_it(tmp_path, monkeypatch):
    off = tra.session_run(tmp_path / "off", monkeypatch, tra.CFG)
    real = orr.trigger

    def once(bars: Any) -> setups.Signal | None:
        if bars and bars[-1].end.strftime("%H:%M") == "10:30":
            return setups.Signal(orr.SETUP, "call", setups.Mark("ORL", 580.0), bars[-1].c, 579.0, "10:30")
        return None
    monkeypatch.setattr(orr, "trigger", once)
    on = tra.session_run(tmp_path / "on", monkeypatch, ON3)
    monkeypatch.setattr(orr, "trigger", real)
    assert on["decisions"] == off["decisions"] and on["orders"] == off["orders"]
    assert on["rows"] == off["rows"] and on["plans"] == off["plans"]
    extra = [c for c in on["calls"] if c not in off["calls"]]
    assert extra and all(c[0] == "chain" for c in extra)                       # one chain read, on the signal
    assert [c for c in on["calls"] if c[0] != "chain"] == [c for c in off["calls"] if c[0] != "chain"]
    mine = [x for x in on["shadow"] if x.get("arm") == orr.ARM]
    assert mine and mine[0]["event"] in ("pending", "signal") and mine[0]["signal_bar"] == "10:30"


def test_a_fault_in_or_reclaim_is_written_and_costs_the_control_nothing(tmp_path, monkeypatch):
    off = tra.session_run(tmp_path / "off", monkeypatch, tra.CFG)
    monkeypatch.setattr(orr.OrBook, "step", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(orr, "trigger", lambda *a, **k: 1 / 0)
    on = tra.session_run(tmp_path / "on", monkeypatch, ON3)
    assert on["decisions"] == off["decisions"] and on["orders"] == off["orders"] and on["rows"] == off["rows"]
    faults = {x["arm"] for x in on["shadow"] if x["event"] == "fault"}
    assert faults == {"book2:or-signals", "book2:step"}


def test_a_fault_on_a_later_name_keeps_the_rows_of_the_names_judged_before_it(tmp_path, monkeypatch):
    seen: list[str] = []

    def first_then_fault(bars: Any) -> setups.Signal | None:
        if not bars or bars[-1].end.strftime("%H:%M") != "10:30":
            return None
        seen.append("x")
        if len(seen) == 1:
            return setups.Signal(orr.SETUP, "call", setups.Mark("ORL", 580.0), bars[-1].c, 579.0, "10:30")
        raise RuntimeError("second name")
    monkeypatch.setattr(orr, "trigger", first_then_fault)
    on = tra.session_run(tmp_path / "on", monkeypatch, ON3, names=("QQQ", "SPY"))
    assert len(seen) >= 2                                                      # two names judged at 10:30
    assert [x for x in on["shadow"] if x.get("arm") == orr.ARM and x.get("signal_bar") == "10:30"]
    assert "book2:or-signals" in {x["arm"] for x in on["shadow"] if x["event"] == "fault"}


def test_a_bar_ending_at_1430_is_judged_at_the_poll_after_it_and_a_later_one_is_not(tmp_path, monkeypatch):
    r = tra.session_run(tmp_path / "on", monkeypatch, ON3, names=("QQQ", "SPY"))["r"]
    judged: list[str] = []
    monkeypatch.setattr(orr, "trigger", lambda bars: judged.append(bars[-1].end.strftime("%H:%M")))
    r.pm_final, r.or_judged = True, {}
    assert r.ck.last_entry == at("14:30")
    r.arms2_signals(at("14:30", 30), {"SPY": [two_min("14:30", 582.0)]}, {})        # point 15: "at or before 14:30"
    r.arms2_signals(at("14:32", 30), {"SPY": [two_min("14:30", 582.0), two_min("14:32", 582.0)]}, {})
    r.arms2_signals(at("14:32", 0), {"QQQ": [two_min("14:30", 500.0), two_min("14:32", 500.0)]}, {})  # first seen late
    r.arms2_signals(at("14:33", 0), {"SPY": [two_min("14:30", 582.0)], "QQQ": [two_min("14:30", 500.0)]}, {})
    assert judged == ["14:30", "14:30"]                                         # SPY at 14:30:30, QQQ at 14:32:00


# ---------------------------------------------------------------- the verdicts
def sessions(n: int) -> list[str]:
    d, out = dt.date(2027, 1, 4), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def trail_row(session: str, n: int, diff: float, hash_: str = tnv.EXITS_ORDER) -> dict[str, Any]:
    ctrl = shadow2.rop_of(1.00, 1.50, FEE)
    assert ctrl is not None
    return {"arm": "trail_next", "event": "closed", "vid": f"{session}-O-{n}-trail_next", "paired": f"{session}-O-{n}",
            "split": "unit", "control_reason": "target", "rop": round(ctrl + diff, 4), "control_rop": ctrl,
            "exits_order": hash_, "release": "abc", "ts": f"{session}T15:10:00"}


def or_row(session: str, n: int, rop: float, hash_: str = orv.OR_WINDOW) -> dict[str, Any]:
    return {"arm": orr.ARM, "event": "closed", "vid": f"{session}-or_reclaim-R{n}-10:00", "paired": "", "fill": 1.0,
            "rop": rop, "exit_reason": "target", "or_window": hash_, "release": "abc", "ts": f"{session}T11:00:00"}


def test_the_trail_verdict_counts_only_then_decides_on_the_paired_difference():
    days = sessions(20)
    few = [trail_row(s, 1, 0.1) for s in days[:5]]
    res = tnv.decide(few, "2027-02-01")
    assert res["status"] == "pending" and "mean_paired_difference" not in res and res["units"] == 5
    many = [trail_row(s, i, 0.1 + 0.01 * i) for s in days for i in (1, 2)]
    assert tnv.decide(many, "2027-03-01")["status"] == "passes"
    worse = [trail_row(s, i, -0.05) for s in days for i in (1, 2)]
    assert tnv.decide(worse, "2027-03-01")["status"] == "falsified"
    cut = many[:10] + [trail_row(days[5], 9, 0.1, "other")] + many[10:]
    assert tnv.counts(cut)["units"] == 10                                    # nothing counts from the changed session
    assert tnv.decide(few, "2027-09-30")["status"] == "closed-no-verdict"


def test_the_or_verdict_counts_only_then_runs_the_own_trade_test():
    days = sessions(20)
    few = [or_row(s, 1, 0.2) for s in days[:4]]
    res = orv.decide(few, "2027-02-01")
    assert res["status"] == "pending" and "mean_return_on_premium" not in res and res["trades"] == 4
    many = [or_row(s, i, 0.1 + 0.01 * i) for s in days for i in (1, 2)]
    assert orv.decide(many, "2027-03-01")["status"] == "passes"
    assert orv.decide([or_row(s, i, -0.1) for s in days for i in (1, 2)], "2027-03-01")["status"] == "falsified"
    assert orv.counts(many[:6] + [or_row(days[3], 9, 0.1, "other")] + many[6:])["trades"] == 6


@pytest.mark.parametrize("arm,make", [("trail_next", trail_row), ("or_reclaim", or_row)])
def test_each_script_writes_its_report_once_and_prints_counts_only_before(tmp_path, capsys, arm, make):
    spec = importlib.util.spec_from_file_location(arm, ROOT / "scripts" / f"options_clone_{arm}_verdict.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    state = tmp_path / "options"
    (state / "shadow").mkdir(parents=True)
    days = sessions(20)
    (state / "shadow" / "a.jsonl").write_text("\n".join(json.dumps(make(s, 1, 0.2)) for s in days[:5]) + "\n")
    out = tmp_path / "exp"
    assert mod.main(["--state", str(state), "--out", str(out), "--today", "2027-02-01"]) == 0
    printed = capsys.readouterr().out
    assert "pending, counts only" in printed and "mean" not in printed and not out.exists()
    (state / "shadow" / "a.jsonl").write_text("\n".join(json.dumps(make(s, i, 0.2)) for s in days
                                                        for i in (1, 2)) + "\n")
    mod.main(["--state", str(state), "--out", str(out), "--today", "2027-03-01"])
    hyp = mod.tv.HYP
    assert json.loads((out / f"result-{hyp}.json").read_text())["status"] == "passes"
    mod.main(["--state", str(state), "--out", str(out), "--today", "2027-03-01"])
    assert "not written again" in capsys.readouterr().out


def test_the_dec0041_readers_ignore_the_new_arms():
    from wt.options import arms_verdict, paper_site
    for arm in ("trail_next", "or_reclaim"):
        assert paper_site.arm_hyp(arm, "retest") is None and paper_site.arm_hyp(arm, orr.SETUP) is None
        assert all(t.base != arm and t.name != arm for t in arms_verdict.TRIALS)
