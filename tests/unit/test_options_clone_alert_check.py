"""The nightly check that every clone trade of the session raised its entry and exit pages (plan item 2)."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

from wt.ops import alerts

ROOT = Path(__file__).resolve().parents[2]
DAY = "2026-12-08"
CHECK = f"options-clone:alert-check:{DAY}"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)          # never a real page from a test


@pytest.fixture(autouse=True)
def _on_the_session(monkeypatch):
    """The clock is the session's evening, so the 14-day prune never drops this session's keys as the date ages."""
    monkeypatch.setattr(alerts, "_now", lambda: dt.datetime.fromisoformat(f"{DAY}T22:00:00+00:00"))


def script():
    spec = importlib.util.spec_from_file_location("options_clone_review", ROOT / "scripts" / "options_clone_review.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def plan(state: Path, tid: str, fill: float | None, st: str, recorded: bool) -> None:
    d = state / "plans"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"plan_{tid}.json").write_text(json.dumps({"trade_id": tid, "date": tid[:10], "fill": fill, "state": st,
                                                    "recorded": recorded}))


def raised(root: Path, *keys: str) -> None:
    a = alerts.Alerts(root=root, topic="")
    for k in keys:
        a.fire(k, "t", "m")


def two_trades(tmp_path: Path) -> tuple[Path, Path]:
    state, root = tmp_path / "options", tmp_path / "alerts"
    plan(state, f"{DAY}-O-1", 2.0, "closed", True)
    plan(state, f"{DAY}-O-2", 1.5, "closed", True)
    plan(state, "2026-12-07-O-1", 1.0, "closed", True)          # yesterday's: not this session's
    plan(state, f"{DAY}-O-3", None, "cancelled", False)         # never filled: no page owed
    return state, root


def state_of(root: Path) -> dict:
    p = root / "state.json"
    return json.loads(p.read_text()) if p.exists() else {}


def test_a_trade_without_its_entry_page_pages_once(tmp_path, monkeypatch):
    monkeypatch.delenv("WT_ROLE", raising=False)
    state, root = two_trades(tmp_path)
    raised(root, f"options-clone:entry-{DAY}-O-2:{DAY}",
           f"options-clone:exit-{DAY}-O-1:{DAY}", f"options-clone:exit-{DAY}-O-2:{DAY}")
    m = script()
    got = m.alert_check(DAY, state, root)
    assert got == {"entries": 2, "exits": 2, "entry_pages": 1, "exit_pages": 2, "unsent": 0, "paged": True}
    assert state_of(root)[CHECK]["firing"]
    assert m.alert_check(DAY, state, root)["paged"] is False                  # once per session


def test_every_trade_paged_is_silent(tmp_path, monkeypatch):
    monkeypatch.delenv("WT_ROLE", raising=False)
    state, root = two_trades(tmp_path)
    raised(root, *(f"options-clone:{k}-{DAY}-O-{n}:{DAY}" for k in ("entry", "exit") for n in (1, 2)))
    got = script().alert_check(DAY, state, root)
    assert got["paged"] is False and got["entries"] == got["entry_pages"] == 2
    assert CHECK not in state_of(root)


def test_a_fill_found_by_reconcile_still_owes_its_page(tmp_path, monkeypatch):
    """The plan file is the source, not the journal's filled row: a fill reconcile found at a restart writes none."""
    monkeypatch.delenv("WT_ROLE", raising=False)
    state, root = tmp_path / "options", tmp_path / "alerts"
    plan(state, f"{DAY}-O-1", 2.0, "open", False)
    got = script().alert_check(DAY, state, root)
    assert (got["entries"], got["exits"], got["entry_pages"]) == (1, 0, 0) and got["paged"]


def test_pages_left_in_the_spool_count_as_unsent(tmp_path, monkeypatch):
    monkeypatch.delenv("WT_ROLE", raising=False)
    state, root = two_trades(tmp_path)
    raised(root, *(f"options-clone:{k}-{DAY}-O-{n}:{DAY}" for k in ("entry", "exit") for n in (1, 2)))
    (root / "spool").mkdir(parents=True)
    (root / "spool" / "00000000000000000001-x.json").write_text("{}")
    (root / "spool" / "00000000000000000002-y.json.inflight-123").write_text("{}")
    got = script().alert_check(DAY, state, root)
    assert got["unsent"] == 2 and got["paged"]


def test_a_shadow_host_checks_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("WT_ROLE", "shadow")
    state, root = two_trades(tmp_path)
    assert script().alert_check(DAY, state, root) is None
    assert state_of(root) == {}


def test_a_failing_check_never_costs_the_review(tmp_path, monkeypatch, capsys):
    m = script()
    doc = {"names": {}, "setups": {}, "cap15": {}, "spread5": {}, "no_oi": {}, "qqq": {},
           "quality": {"day": None, "error": "X", "trades": []}}
    monkeypatch.setattr(m, "build", lambda day: doc)
    monkeypatch.setattr(m, "OPT", tmp_path)

    def boom(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(m, "alert_check", boom)
    assert m.main(["--date", DAY]) == 0
    assert json.loads((tmp_path / "review" / f"{DAY}.json").read_text()) == doc
    assert "alert check: not run (RuntimeError)" in capsys.readouterr().err
