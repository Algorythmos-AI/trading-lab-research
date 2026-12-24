"""DEC-0079 (HYP-0073, EXP-0055): the second shadow book and its `time_mid` arm, on synthetic quotes and the scripted
session of the research-arms tests. The book follows the control until the control's first time-stop decision, splits
there on the midpoint, and changes nothing the control decides, orders or books. Fixtures only."""
from __future__ import annotations

import ast
import datetime as dt
import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
import test_options_clone_research_arms as tra
import yaml

from wt.live import runner_o
from wt.options import opening_range as orr
from wt.options import shadow, shadow2
from wt.options import time_mid_verdict as tv
from wt.options.regime import NEW_YORK, Bar, Tape

ROOT = Path(__file__).resolve().parents[2]
RAW = yaml.safe_load((ROOT / "config" / "options_clone.yaml").read_text())
EX = RAW["exits"]
FEE = float(RAW["costs"]["fee_per_contract_each_way"])
SYM = "SPY261019C00582000"
ON2 = {**tra.CFG, "research_arms": {**tra.CFG["research_arms"], "shadow2": {"time_mid": {"enabled": True}}}}


def at(hhmm: str, s: int = 0) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    return dt.datetime(2026, 10, 19, h, m, s, tzinfo=NEW_YORK)


def book() -> shadow2.Book2:
    return shadow2.Book2("2026-10-19", ["time_mid"], EX, FEE, at("15:10"))


def filled(bk: shadow2.Book2, fill: float = 1.00, tid: str = "2026-10-19-O-1") -> list[dict[str, Any]]:
    return bk.on_fill(tid, "SPY", SYM, "call", "retest", 580.0, 584.0, fill, at("10:26").isoformat(), at("10:26"))


def tape(close: float = 582.0) -> Tape:
    return Tape(close=close, vwap=581.0, ema_fast=581.5, ema_slow=581.0, atr=0.5, day_high=583.0, day_low=579.0,
                last_range=0.4, word="trend-up")


# ---------------------------------------------------------------- the switch and the book
def test_only_an_arm_switched_on_by_its_own_key_builds_the_book():
    assert shadow2.arms_on(None) == () and shadow2.arms_on({"time_mid": {"enabled": False}}) == ()
    assert shadow2.arms_on({"time_mid": {"enabled": "yes"}}) == () and shadow2.arms_on(["time_mid"]) == ()
    assert shadow2.arms_on({"time_mid": {"enabled": True}, "runner": {"enabled": True}}) == ("time_mid",)
    for old in ("runner", "trap", "reclaim_fast"):
        with pytest.raises(ValueError):
            shadow2.Book2("2026-10-19", [old], EX, FEE, at("15:10"))


def test_the_repository_config_turns_on_time_mid_and_trail_next_only_and_keeps_the_controls_hash():
    ra = RAW["research_arms"]
    assert ra["enabled"] is False and ra["shadow2"] == {"time_mid": {"enabled": True},      # owner, 2026-12-09
                                                        "trail_next": {"enabled": True},     # owner, 2026-12-24
                                                        "or_reclaim": {"enabled": False}}
    assert shadow2.arms_on(ra["shadow2"]) == ("time_mid", "trail_next")     # read as on: True, not "true"
    assert shadow2.arms_on(ra["shadow2"], (orr.ARM,)) == ()
    assert runner_o.control_config_hash(RAW) == "47c51234229b2842"          # the hash before the block was added
    assert runner_o.exits_order_hash(RAW) == tv.EXITS_ORDER                  # the window key frozen at acceptance


def test_a_fill_opens_one_virtual_contract_and_a_restart_seeing_it_again_adds_none():
    bk = book()
    (rec,) = filled(bk)
    assert rec["event"] == "filled" and rec["vid"] == "2026-10-19-O-1-time_mid" and rec["fill"] == 1.00
    assert filled(bk) == [] and len(bk.trades) == 1


# ---------------------------------------------------------------- before the split: the control's trade
def test_before_the_split_the_arm_makes_no_exit_of_its_own():
    bk = book()
    filled(bk)
    q = {SYM: (0.60, 0.62)}                                   # far under the premium stop, past the flatten
    assert bk.step(at("10:40"), q, {}, {}) == [] and bk.step(at("15:20"), q, {}, {}) == []
    assert bk.trades[0].state == "open" and bk.trades[0].last_bid == 0.60


@pytest.mark.parametrize("reason", ["target", "broker-stop", "premium", "breakeven", "chart", "next-level", "blind",
                                    "flatten", "operational"])
def test_every_control_close_but_the_time_stop_closes_it_with_the_control_at_the_controls_price(reason):
    bk = book()
    filled(bk)
    assert bk.control_decided("2026-10-19-O-1", reason, 1.30, 1.32, True, False, at("10:35")) == []
    (rec,) = bk.control_closed("2026-10-19-O-1", reason, 1.29, at("10:35", 20))
    assert rec["exit_reason"] == f"with-control:{reason}" and rec["exit_fill"] == 1.29
    assert rec["split"] == "" and rec["rop"] == rec["control_rop"]


def test_a_control_close_with_no_price_closes_it_at_its_own_last_bid_and_says_so():
    bk = book()
    filled(bk)
    bk.step(at("10:30"), {SYM: (1.10, 1.12)}, {}, {})
    (rec,) = bk.control_closed("2026-10-19-O-1", "unresolved", None, at("10:40"))
    assert rec["exit_reason"] == "with-control:unresolved:last-bid" and rec["exit_fill"] == 1.10


# ---------------------------------------------------------------- the split
def test_a_time_decision_with_the_mid_above_the_fill_is_a_unit_that_stays_open():
    bk = book()
    filled(bk)
    (rec,) = bk.control_decided("2026-10-19-O-1", "time", 0.99, 1.03, True, False, at("10:31"))
    assert rec["event"] == "split" and rec["split"] == "unit" and rec["split_mid"] == 1.01
    assert bk.control_closed("2026-10-19-O-1", "time", 0.99, at("10:31", 10)) == []    # the control leaves alone
    v = bk.trades[0]
    assert v.state == "open" and v.control_exit_fill == 0.99
    # a retry of the control's exit, or a restart, decides nothing again
    assert bk.control_decided("2026-10-19-O-1", "time", 0.90, 0.91, True, False, at("10:32")) == []


def test_a_time_decision_with_the_mid_at_or_below_the_fill_closes_it_with_the_control():
    bk = book()
    filled(bk)
    (rec,) = bk.control_decided("2026-10-19-O-1", "time", 0.98, 1.02, True, False, at("10:31"))
    assert rec["split"] == "with-control" and rec["split_mid"] == 1.00
    (closed,) = bk.control_closed("2026-10-19-O-1", "time", 0.98, at("10:31", 10))
    assert closed["exit_reason"] == "with-control:time" and closed["exit_fill"] == 0.98


@pytest.mark.parametrize("bid,ask,fresh", [(0.99, None, True), (0.99, 1.03, False), (None, None, False),
                                           (1.05, 1.01, True)])
def test_a_time_decision_without_a_fresh_two_sided_quote_is_unknown_and_never_a_unit(bid, ask, fresh):
    bk = book()
    filled(bk)
    (rec,) = bk.control_decided("2026-10-19-O-1", "time", bid, ask, fresh, False, at("10:31"))
    assert rec["split"] == "unknown" and rec["split_mid"] is None
    (closed,) = bk.control_closed("2026-10-19-O-1", "time", 0.99, at("10:31", 10))
    assert closed["exit_reason"] == "with-control:time" and closed["split"] == "unknown"


# ---------------------------------------------------------------- after the split: the unit
def unit(bk: shadow2.Book2, breakeven: bool = False) -> None:
    filled(bk)
    bk.control_decided("2026-10-19-O-1", "time", 0.99, 1.03, True, breakeven, at("10:31"))
    bk.control_closed("2026-10-19-O-1", "time", 0.99, at("10:31", 10))


def test_a_unit_takes_the_time_stop_at_the_mid_and_prices_the_exit_at_the_bid():
    bk = book()
    unit(bk)
    assert bk.step(at("10:32"), {SYM: (0.99, 1.03)}, {}, {}) == []            # mid 1.01: still above the fill
    (rec,) = bk.step(at("10:33"), {SYM: (0.97, 1.01)}, {}, {})                # mid 0.99
    assert rec["exit_reason"] == "time-mid" and rec["exit_fill"] == 0.97 and rec["split"] == "unit"
    assert rec["rop"] == shadow2.rop_of(1.00, 0.97, FEE) and rec["control_rop"] == shadow2.rop_of(1.00, 0.99, FEE)


def test_a_unit_without_an_ask_is_not_judged_on_the_mid_but_keeps_its_other_exits():
    bk = book()
    unit(bk)
    assert bk.step(at("10:33"), {SYM: (0.97, None)}, {}, {}) == []
    (rec,) = bk.step(at("10:34"), {SYM: (0.74, None)}, {}, {})
    assert rec["exit_reason"] == "premium" and rec["exit_fill"] == 0.74


def test_a_unit_has_the_controls_target_breakeven_next_level_chart_and_flatten():
    bk = book()
    unit(bk)
    be, rec = bk.step(at("10:40"), {SYM: (1.50, 1.52)}, {}, {})          # +25% reached on the way: breakeven first
    assert be["event"] == "breakeven" and rec["exit_reason"] == "target" and rec["exit_fill"] == 1.50
    bk = book()
    unit(bk)
    (be,) = bk.step(at("10:40"), {SYM: (1.25, 1.27)}, {}, {})
    assert be["event"] == "breakeven"
    (rec,) = bk.step(at("10:41"), {SYM: (1.00, 1.02)}, {}, {})
    assert rec["exit_reason"] == "breakeven"
    bk = book()
    unit(bk)
    (rec,) = bk.step(at("10:40"), {SYM: (1.10, 1.12)}, {}, {"SPY": tape(584.0)})
    assert rec["exit_reason"] == "next-level"
    bk = book()
    unit(bk)
    bars = {"SPY": [Bar(at("10:36"), at("10:38"), 580.0, 580.0, 579.5, 579.6, 1000, 579600.0)]}
    (rec,) = bk.step(at("10:40"), {SYM: (1.10, 1.12)}, bars, {})
    assert rec["exit_reason"] == "chart"
    bk = book()
    unit(bk)
    (rec,) = bk.step(at("15:10"), {}, {}, {})
    assert rec["exit_reason"] == "flatten:last-bid" and rec["exit_fill"] == 0.99


def test_a_unit_split_after_the_controls_breakeven_keeps_its_stop_at_the_fill():
    bk = book()
    unit(bk, breakeven=True)
    (rec,) = bk.step(at("10:32"), {SYM: (0.99, 1.05)}, {}, {})
    assert rec["exit_reason"] == "breakeven"


# ---------------------------------------------------------------- restarts
def open_unit(bk: shadow2.Book2) -> None:
    """A unit whose control is still open: its time-stop order has not filled."""
    filled(bk)
    bk.control_decided("2026-10-19-O-1", "time", 0.99, 1.03, True, False, at("10:31"))


@pytest.mark.parametrize("reason", sorted(shadow.SAFETY_EXITS))
def test_a_safety_exit_of_the_still_open_control_closes_the_unit_with_the_control(reason):
    bk = book()
    open_unit(bk)
    (rec,) = bk.control_safety("2026-10-19-O-1", reason, at("10:33"))
    assert rec["event"] == "safety" and rec["control_safety"] == reason and rec["state"] == "open"
    assert bk.step(at("10:34"), {SYM: (0.70, 0.74)}, {}, {}) == []          # its own premium stop no longer fires
    assert bk.control_safety("2026-10-19-O-1", "kill", at("10:35")) == []   # the first safety reason stands
    (rec,) = bk.control_closed("2026-10-19-O-1", "time", 0.72, at("10:36"))
    assert rec["exit_reason"] == f"with-control:{reason}" and rec["exit_fill"] == 0.72
    assert rec["rop"] == rec["control_rop"]


def test_a_safety_exit_closes_the_unit_at_its_last_bid_when_the_control_has_no_price():
    bk = book()
    open_unit(bk)
    assert bk.step(at("10:32"), {SYM: (0.98, 1.04)}, {}, {}) == []          # mid 1.01: still open
    bk.control_safety("2026-10-19-O-1", "blind", at("10:33"))
    (rec,) = bk.control_closed("2026-10-19-O-1", "", None, at("10:40"))
    assert rec["exit_reason"] == "with-control:blind:last-bid" and rec["exit_fill"] == 0.98


def test_a_safety_exit_touches_only_units():
    bk = book()
    filled(bk)
    assert bk.control_safety("2026-10-19-O-1", "day-loss", at("10:28")) == []   # before the split
    bk2 = book()
    filled(bk2)
    bk2.control_decided("2026-10-19-O-1", "time", 0.97, 0.99, True, False, at("10:31"))   # mid at the fill
    assert bk2.control_safety("2026-10-19-O-1", "day-loss", at("10:33")) == []


def test_a_restart_after_a_safety_exit_keeps_the_unit_waiting_for_the_control():
    bk = book()
    recs: list[dict[str, Any]] = []
    recs += filled(bk)
    recs += bk.control_decided("2026-10-19-O-1", "time", 0.99, 1.03, True, False, at("10:31"))
    recs += bk.control_safety("2026-10-19-O-1", "stock-feed-stalled", at("10:33"))
    again = book()
    again.restore(recs)
    (v,) = again.trades
    assert v.control_safety == "stock-feed-stalled" and v.state == "open"
    assert again.step(at("10:34"), {SYM: (0.70, 0.74)}, {}, {}) == []
    (rec,) = again.control_closed("2026-10-19-O-1", "time", 0.71, at("10:35"))
    assert rec["exit_reason"] == "with-control:stock-feed-stalled"


def test_the_runner_tells_the_second_book_of_a_later_safety_exit_only():
    calls: list[tuple[str, str]] = []

    class Oms:
        def exit_now(self, p: Any, reason: str) -> bool:
            return False

        def note(self, p: Any, what: str) -> None:
            pass

    class Fake:
        def __init__(self) -> None:
            self.exit_tries: dict[str, list[dt.datetime]] = {}
            self.paged_exit: set[str] = set()
            self.oms = Oms()
            self.book2 = object()

        def page(self, *a: Any) -> None:
            pass

        def arms2_guard(self, name: str, fn: Any, p: Any, reason: str, now: dt.datetime) -> None:
            calls.append((name, reason))

        arms2_decided = arms2_safety = None

    p = types.SimpleNamespace(trade_id="2026-10-19-O-1", side="call")
    f = Fake()
    for i, reason in enumerate(["time", "retry", "time", "day-loss"]):
        runner_o.Runner.exit(f, p, reason, at("10:31", i))   # type: ignore[arg-type]
    assert calls == [("decided", "time"), ("safety", "day-loss")]


def test_a_restart_restores_the_book_and_ignores_other_rows():
    bk = book()
    recs = filled(bk) + bk.control_decided("2026-10-19-O-1", "time", 0.99, 1.03, True, False, at("10:31"))
    again = book()
    again.restore([*recs, {"event": "levels"}, {"vid": "x", "arm": "runner", "event": "filled"},
                   {"event": "fault", "arm": "book2:step"}])
    (v,) = again.trades
    assert v.split == "unit" and v.state == "open" and again.symbols() == [SYM]
    assert again.control_decided("2026-10-19-O-1", "time", 0.5, 0.6, True, False, at("10:40")) == []


def test_a_control_trade_closed_while_the_runner_was_down_closes_its_mirror_on_restore():
    bk = book()
    recs = filled(bk)
    again = book()
    again.restore(recs)
    (rec,) = again.control_closed("2026-10-19-O-1", "target", 1.50, at("11:00"))
    assert rec["exit_reason"] == "with-control:target" and rec["exit_fill"] == 1.50


# ---------------------------------------------------------------- no order path
def test_the_second_book_imports_no_order_path():
    for name in ("shadow2.py", "time_mid_verdict.py"):
        tree = ast.parse((ROOT / "src" / "wt" / "options" / name).read_text())
        imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
            {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert imported <= {"__future__", "datetime", "collections.abc", "dataclasses", "typing", "numpy",
                            "wt.options", "wt.options.regime"}, name                 # wt.options: trail_next
    code = ("import sys, wt.options.shadow2, wt.options.time_mid_verdict; print(sorted(m for m in sys.modules if "
            "m.startswith(('wt.oms', 'wt.brokers', 'wt.risk', 'wt.live', 'requests', 'alpaca'))))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": str(ROOT / "src")})
    assert out.stdout.strip() == "[]"


# ---------------------------------------------------------------- the scripted session
def test_the_control_is_byte_identical_with_the_second_book_on_and_off(tmp_path, monkeypatch):
    off = tra.session_run(tmp_path / "off", monkeypatch, tra.CFG)
    on = tra.session_run(tmp_path / "on", monkeypatch, ON2)
    assert off["shadow"] == []
    # raw: no key is stripped from the decision lines, and none carries the DEC-0041 arms' tags
    assert on["decisions"] == off["decisions"]
    assert not any("arms" in s for d in on["decisions"] for s in json.loads(d).get("signals", []))
    assert on["orders"] == off["orders"] and on["rows"] == off["rows"] and on["plans"] == off["plans"]
    assert on["calls"] == off["calls"]                                      # no extra feed call while the control quotes
    (p,) = on["r"].plans
    assert p.exit_reason == "time" and on["r"].shadow is None and on["r"].arms_cfg == {}
    mine = [x for x in on["shadow"] if x.get("arm") == "time_mid"]
    assert [x["event"] for x in mine] == ["filled", "split", "closed"]
    assert all(x["exits_order"] == tv.EXITS_ORDER and x["config"] == runner_o.control_config_hash(ON2)
               for x in mine)
    split, closed = mine[1], mine[2]
    assert split["split"] == "unit" and split["split_mid"] > p.fill      # the bid at the fill, the ask two cents up
    assert closed["exit_reason"] == "flatten" and closed["exit_fill"] == 1.45 and closed["control_exit_fill"] == 1.40
    assert not [x for x in on["shadow"] if x.get("arm") != "time_mid"]


def test_a_fault_in_the_second_book_is_written_and_costs_the_control_nothing(tmp_path, monkeypatch):
    off = tra.session_run(tmp_path / "off", monkeypatch, tra.CFG)
    monkeypatch.setattr(shadow2.Book2, "step", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(shadow2.Book2, "control_decided", lambda *a, **k: 1 / 0)
    on = tra.session_run(tmp_path / "on", monkeypatch, ON2)
    assert on["decisions"] == off["decisions"] and on["orders"] == off["orders"] and on["rows"] == off["rows"]
    faults = {x["arm"] for x in on["shadow"] if x["event"] == "fault"}
    assert faults == {"book2:step", "book2:decided"}


def test_a_malformed_second_block_is_a_fault_and_never_stops_the_runner(tmp_path, monkeypatch):
    bad = {**tra.CFG, "research_arms": {**tra.CFG["research_arms"], "shadow2": {"time_mid": {"enabled": True}}}}
    monkeypatch.setattr(shadow2, "Book2", lambda *a, **k: 1 / 0)
    off = tra.session_run(tmp_path / "off", monkeypatch, tra.CFG)
    on = tra.session_run(tmp_path / "on", monkeypatch, bad)
    assert on["r"].book2 is None and on["decisions"] == off["decisions"] and on["orders"] == off["orders"]
    assert [x["arm"] for x in on["shadow"] if x["event"] == "fault"] == ["book2:setup"]


# ---------------------------------------------------------------- the verdict
def row(session: str, n: int, diff: float, split: str = "unit", hash_: str = tv.EXITS_ORDER,
        release: str = "abc") -> dict[str, Any]:
    ctrl = shadow2.rop_of(1.00, 0.99, FEE)
    assert ctrl is not None
    return {"arm": "time_mid", "event": "closed", "vid": f"{session}-O-{n}-time_mid", "paired": f"{session}-O-{n}",
            "split": split, "rop": round(ctrl + diff, 4), "control_rop": ctrl, "exits_order": hash_,
            "release": release, "ts": f"{session}T15:10:00"}


def sessions(n: int) -> list[str]:
    d, out = dt.date(2027, 1, 4), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def test_the_verdict_shows_counts_only_until_its_count():
    rows = [row(s, 1, 0.05) for s in sessions(10)] + [row(sessions(10)[0], 2, 0.0, split="with-control")]
    res = tv.decide(rows, "2027-02-01")
    assert res["status"] == "pending" and res["units"] == 10 and res["time_splits"] == 11
    assert not {"mean_paired_difference", "ci_session", "first_half", "second_half"} & set(res)


def test_the_verdict_passes_or_falsifies_on_the_paired_difference_by_session():
    days = sessions(20)
    good = [row(s, i, 0.05 + 0.01 * (i % 2)) for s in days for i in (1, 2)]
    assert tv.decide(good, "2027-03-01")["status"] == "passes"
    bad = [row(s, i, -0.05 if j < 10 else 0.08) for j, s in enumerate(days) for i in (1, 2)]
    res = tv.decide(bad, "2027-03-01")
    assert res["status"] == "falsified" and "first-half-not-above-zero" in res["why"]


def test_the_window_ends_at_a_change_of_exits_or_order_and_skips_unknown_releases():
    days = sessions(25)
    rows = [row(s, 1, 0.05) for s in days[:12]] + [row(days[12], 1, 0.05, hash_="other")] + \
        [row(s, 1, 0.05) for s in days[13:]] + [row(days[0], 9, 0.05, release="unknown")]
    assert tv.counts(rows)["units"] == 12
    assert tv.decide(rows, "2027-06-30")["status"] == "closed-no-verdict"


def test_the_script_writes_the_report_once_and_prints_counts_only_before(tmp_path, capsys):
    spec_path = ROOT / "scripts" / "options_clone_time_mid_verdict.py"
    import importlib.util
    spec = importlib.util.spec_from_file_location("tmv", spec_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    state = tmp_path / "options"
    (state / "shadow").mkdir(parents=True)
    days = sessions(20)
    (state / "shadow" / "a.jsonl").write_text("\n".join(json.dumps(row(s, 1, 0.05)) for s in days[:5]) + "\n")
    out = tmp_path / "exp"
    assert mod.main(["--state", str(state), "--out", str(out), "--today", "2027-02-01"]) == 0
    printed = capsys.readouterr().out
    assert "pending, counts only" in printed and "mean" not in printed and not out.exists()
    (state / "shadow" / "a.jsonl").write_text("\n".join(json.dumps(row(s, i, 0.05)) for s in days
                                                        for i in (1, 2)) + "\n")
    mod.main(["--state", str(state), "--out", str(out), "--today", "2027-03-01"])
    assert (out / "report.md").exists() and json.loads((out / "result.json").read_text())["status"] == "passes"
    mod.main(["--state", str(state), "--out", str(out), "--today", "2027-03-01"])
    assert "not written again" in capsys.readouterr().out
