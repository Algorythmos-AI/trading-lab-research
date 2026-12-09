"""The private ntfy topic (owner waiver of 2026-12-09): full trade detail goes there and nowhere else.

Every value here is synthetic (XYZ, round prices, a fake account id). The public topic, the spool, state.json,
history.jsonl, the journal and stderr must never see a private byte."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from wt.ops import alerts, private_text as pt

SENTINEL = "SENTINELSETUP"          # stands in for a setup name or level: it must reach no sink at all
ET = dt.timezone(dt.timedelta(hours=-5))


class Net:
    """requests.post stand-in: records every call by URL; `fail` makes the private (root) URL fail."""

    def __init__(self, status: int = 200, private_status: int = 200) -> None:
        self.calls: list[dict[str, Any]] = []
        self.status, self.private_status = status, private_status
        self.raise_private = False

    def __call__(self, url: str, data: Any = None, json: Any = None, headers: Any = None, timeout: Any = None) -> Any:
        private = json is not None
        if private and self.raise_private:
            raise alerts.requests.ConnectionError("down")
        self.calls.append({"url": url, "data": data, "json": json, "headers": dict(headers or {})})

        class R:
            status_code = self.private_status if private else self.status
        return R()

    def public(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["json"] is None]

    def private(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["json"] is not None]


@pytest.fixture
def net(monkeypatch: pytest.MonkeyPatch) -> Net:
    n = Net()
    monkeypatch.setattr(alerts.requests, "post", n)
    for k in ("NTFY_TOPIC", "NTFY_PRIVATE_TOPIC", "NTFY_PRIVATE_TOKEN", "NTFY_PRIVATE_SERVER"):
        monkeypatch.delenv(k, raising=False)
    return n


def make(tmp_path: Path, **kw: Any) -> alerts.Alerts:
    priv = alerts.PrivateAlerts(root=tmp_path / "alerts-private", topic="privtopic", server="https://ntfy.test",
                                token="tk_test")
    return alerts.Alerts(root=tmp_path / "alerts", topic="pubtopic", server="https://ntfy.test", private=priv, **kw)


def everything_public(tmp_path: Path, net: Net, err: str) -> str:
    """Every byte a public reader could see: the public posts, the public alert dir, stderr."""
    parts = [json.dumps(c, default=str) for c in net.public()]
    for f in (tmp_path / "alerts").rglob("*"):
        if f.is_file():
            parts.append(f.read_text(errors="replace"))
    return "\n".join(parts + [err])


# ---- the texts -------------------------------------------------------------------------------------------------------
def test_contract_label_reads_an_occ_symbol() -> None:
    assert pt.contract("XYZ260115C00100000", "2026-01-15") == "XYZ 100C 01/15 0DTE"
    assert pt.contract("XYZ260116P00102500", "2026-01-15") == "XYZ 102.5P 01/16"
    assert pt.contract("not an occ", "2026-01-15") == "not an occ"


def test_account_label_masks_all_but_the_last_three() -> None:
    assert pt.account_label("PA0000000ABC") == "…ABC"
    assert pt.account_label(None) == ""
    assert pt.account_label("") == ""


def test_clone_entry_text() -> None:
    t, m = pt.clone_entry(contract="XYZ 100C 01/15 0DTE", qty=1, fill=2.0, stop_pct=25, target_pct=25,
                          account="…ABC", at=dt.datetime(2026, 1, 15, 17, 6, tzinfo=dt.UTC))
    assert t == "Clone ENTRY XYZ 100C 01/15 0DTE"
    assert m == ("PAPER-O clone …ABC | BUY 1 XYZ 100C 01/15 0DTE at 2.00 = $200.00 | stop 1.50 (-25%) | "
                 "target 2.50 (+25%) | 12:06 ET")


def test_clone_exit_text() -> None:
    t, m = pt.clone_exit(contract="XYZ 100C 01/15", qty=1, fill=2.0, exit_fill=2.5, pnl=49.3, rop=0.246,
                         reason="target", account="…ABC", filled_at=dt.datetime(2026, 1, 15, 17, 6, tzinfo=dt.UTC),
                         at=dt.datetime(2026, 1, 15, 17, 41, tzinfo=dt.UTC))
    assert t == "Clone EXIT XYZ 100C 01/15 +$49.30 (+24.6%)"
    assert m == ("PAPER-O clone …ABC | SELL 1 XYZ 100C 01/15 at 2.50 (in 2.00 at 12:06 ET) | "
                 "P&L +$49.30 / +24.6% after fees | reason target | 12:41 ET")


def test_clone_exit_reason_is_a_closed_set() -> None:
    assert pt.clone_reason("premium", "closed") == "stop"
    assert pt.clone_reason("next-level", "closed") == "target"
    assert pt.clone_reason("flatten", "closed") == "close"
    assert pt.clone_reason("anything", "unresolved") == "hand"
    assert pt.clone_reason(SENTINEL, "closed") == "other"


def test_gap_hunter_texts() -> None:
    t, m = pt.gh_entry(symbol="XYZ", qty=100, fill=10.0, stop=9.5, account="…DEF",
                       at=dt.datetime(2026, 1, 15, 14, 41, tzinfo=dt.UTC))
    assert t == "Gap Hunter ENTRY XYZ 100 sh"
    assert m == "PAPER-S Gap Hunter …DEF | BUY 100 XYZ at 10.00 = $1,000.00 | stop 9.50 (-5.0%, 1R = $50.00) | 09:41 ET"
    t, m = pt.gh_exit(symbol="XYZ", qty=100, entry=10.0, exit_px=10.5, r_mult=1.0, reason="runner_prior_5m_low",
                      estimated=True, account="…DEF", at=dt.datetime(2026, 1, 15, 15, 12, tzinfo=dt.UTC))
    assert t == "Gap Hunter EXIT XYZ +$50.00 (+5.0%)"
    assert m == ("PAPER-S Gap Hunter …DEF | SELL 100 XYZ at 10.50 (in 10.00) | P&L +$50.00 / +5.0% / +1.00R | "
                 "reason trail | exit price estimated | 10:12 ET")
    assert pt.gh_reason("eod_flatten") == "close"
    assert pt.gh_reason(SENTINEL) == "other"


def test_a_text_never_raises_on_bad_values() -> None:
    t, m = pt.clone_exit(contract="XYZ", qty=None, fill=None, exit_fill=float("nan"), pnl=None, rop=None, reason=None,
                         account="", filled_at=None, at=None)
    assert t.startswith("Clone EXIT") and "?" in m and "reason other" in m
    _, m = pt.clone_exit(contract="XYZ", qty=1, fill=2, exit_fill=1, pnl=-100, rop=-0.5, reason=SENTINEL,
                         account="", filled_at=None, at=None)
    assert SENTINEL not in m and "reason other" in m


# ---- the channel -----------------------------------------------------------------------------------------------------
def test_without_private_env_nothing_changes(tmp_path: Path, net: Net, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NTFY_TOPIC", "pubtopic")
    a = alerts.Alerts(root=tmp_path / "alerts")
    assert a.private is None
    assert alerts.Pager(a).private_on is False
    assert a.fire("k", "Title", "Body", 4, private=("never", "sent")) is True
    assert len(net.public()) == 1 and net.private() == []
    assert not (tmp_path / "alerts-private").exists()


def test_private_env_builds_the_channel(tmp_path: Path, net: Net, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NTFY_TOPIC", "pubtopic")
    monkeypatch.setenv("NTFY_PRIVATE_TOPIC", "privtopic")
    monkeypatch.setenv("NTFY_PRIVATE_TOKEN", "tk_test")
    a = alerts.Alerts(root=tmp_path / "alerts")
    assert a.private is not None and a.private.root == tmp_path / "alerts-private"
    assert alerts.Pager(a).private_on is True


def test_a_trade_page_goes_to_both_topics_and_private_text_only_to_private(
        tmp_path: Path, net: Net, capsys: pytest.CaptureFixture[str]) -> None:
    a = make(tmp_path)
    assert a.fire("t:1", "Clone entry", "Public words", 4,
                  private=(f"Clone ENTRY XYZ {SENTINEL}", "PAPER-O … | BUY 1 at 2.00 = $200.00 | 12:06 ET"))
    assert [c["headers"]["Title"] for c in net.public()] == ["Clone entry"]
    [p] = net.private()
    assert p["url"] == "https://ntfy.test/"                       # JSON publish goes to the root URL
    assert p["headers"]["Authorization"] == "Bearer tk_test"
    assert p["json"]["topic"] == "privtopic" and p["json"]["priority"] == 4
    assert "$200.00" in p["json"]["message"] and "…" in p["json"]["message"]     # not scrubbed, unicode kept
    leak = everything_public(tmp_path, net, capsys.readouterr().err)
    for bad in (SENTINEL, "$200.00", "tk_test", "privtopic"):
        assert bad not in leak
    assert list((tmp_path / "alerts-private" / "spool").glob("*.json")) == []


def test_a_repeat_of_a_firing_key_sends_no_private_page(tmp_path: Path, net: Net) -> None:
    a = make(tmp_path)
    a.fire("t:1", "T", "M", 4, private=("P", "p"))
    assert a.fire("t:1", "T", "M", 4, private=("P", "p")) is False
    assert len(net.private()) == 1


def test_resolve_and_once_per_day_carry_the_private_text(tmp_path: Path, net: Net) -> None:
    a = make(tmp_path)
    a.fire("pos:1", "In", "M", 3, private=("PIN", "p"))
    a.resolve("pos:1", "Out", "M", private=("POUT", "p"))
    a.once_per_day("e", "E", "M", 4, day="2026-01-15", private=("PDAY", "p"))
    assert [c["json"]["title"] for c in net.private()] == ["PIN", "POUT", "PDAY"]


def test_a_failed_private_send_is_spooled_never_sent_public_and_a_later_flush_delivers_it(
        tmp_path: Path, net: Net) -> None:
    net.raise_private = True
    a = make(tmp_path)
    a.fire("t:1", "T", "M", 4, private=(SENTINEL, "$200.00"))
    assert net.private() == [] and len(net.public()) == 1
    assert len(list((tmp_path / "alerts-private" / "spool").glob("*.json"))) == 1
    net.raise_private = False
    a.flush()                                                     # any job's flush drains the private spool too
    assert len(net.private()) == 1
    a.flush()
    assert len(net.private()) == 1                                # exactly once
    assert all(SENTINEL not in json.dumps(c, default=str) for c in net.public())


def test_a_crash_after_the_claim_still_delivers_the_private_page(tmp_path: Path, net: Net,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    a = make(tmp_path)
    monkeypatch.setattr(alerts.Alerts, "_send", lambda self, path, msg: (_ for _ in ()).throw(SystemExit(9)))
    with pytest.raises(SystemExit):
        a.fire("t:1", "T", "M", 4, private=("P", "p"))
    monkeypatch.undo()
    monkeypatch.setattr(alerts.requests, "post", net)
    assert a.known("t:1")                                         # the key is claimed: catch-up will not re-raise it
    make(tmp_path).flush()                                        # the next process
    assert len(net.private()) == 1 and len(net.public()) == 1


def test_a_refused_token_pages_the_public_topic_once_a_day(tmp_path: Path, net: Net) -> None:
    net.private_status = 401
    a = make(tmp_path)
    a.fire("t:1", "T", "M", 4, private=("P", "p"))
    a.fire("t:2", "T", "M", 4, private=("P", "p"))
    refused = [c for c in net.public() if c["headers"]["Title"] == "Private alert topic refused"]
    assert len(refused) == 1
    assert alerts.PAGE_CHARS.fullmatch(refused[0]["data"].decode())


def test_pager_passes_the_private_text_by_name(tmp_path: Path, net: Net) -> None:
    pg = alerts.Pager(make(tmp_path))
    pg.fire("t:1", "T", "M", 4, private=("PF", "p"))
    pg.once_per_day("t:2", "T", "M", 4, day="2026-01-15", private=("PD", "p"))
    pg.resolve("t:1", "T", "M", private=("PR", "p"))
    pg.close(5)
    assert [c["json"]["title"] for c in net.private()] == ["PF", "PD", "PR"]


def test_the_private_token_and_topic_are_redacted_from_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NTFY_PRIVATE_TOKEN", "tk_secretvalue1")
    monkeypatch.setenv("NTFY_PRIVATE_TOPIC", "secret-topic-name")
    assert alerts.redact("x tk_secretvalue1 secret-topic-name y") == "x *** *** y"


def test_a_delayed_page_says_when_in_new_york_time(tmp_path: Path, net: Net) -> None:
    a = make(tmp_path)
    net.status = 500
    a.notify("T", "M", 4)
    spooled = next((tmp_path / "alerts" / "spool").glob("*.json"))
    msg = json.loads(spooled.read_text())
    raised = dt.datetime.now(dt.UTC).replace(second=0, microsecond=0) - dt.timedelta(hours=3)
    msg["at"] = raised.isoformat()
    spooled.write_text(json.dumps(msg))
    net.status = 200
    a.flush()
    ny = raised.astimezone(alerts.NY)
    assert net.public()[-1]["data"].decode() == f"(delayed: raised {ny:%Y-%m-%d %H:%M} ET) M"


# ---- the runners: named fields only -----------------------------------------------------------------------------------
def _clone_plan() -> Any:
    from wt.oms.options import OptionPlan
    return OptionPlan(trade_id="2026-01-15-O-1", date="2026-01-15", root="XYZ", symbol="XYZ260115C00100000",
                      side="call", setup=SENTINEL, level=SENTINEL, level_price=99.0, invalidation=98.0,
                      next_level=101.0, limit=2.0, quoted_ask=2.0, quote_age_s=0.1, signal_bar="12:05", state="closed",
                      fill=2.0, filled_at="2026-01-15T17:06:00+00:00", own_qty=1, exit_fill=2.5,
                      exit_at="2026-01-15T17:41:00+00:00", exit_reason="target", notes=[[SENTINEL]], recorded=True)


class _Stub:
    def __init__(self, on: bool) -> None:
        from types import SimpleNamespace
        self.pager = SimpleNamespace(private_on=on)
        self.broker = SimpleNamespace(account_number="PA0000000ABC")
        self.cfg = {"exits": {"premium_stop_pct": 25, "target_pct": 25}}
        self.session, self.fee = "2026-01-15", 0.35


def test_clone_private_page_is_built_only_when_the_pager_has_a_private_topic() -> None:
    from wt.live.runner_o import Runner
    assert Runner.private_page(_Stub(False), "entry", _clone_plan()) == {}       # type: ignore[arg-type]
    entry = Runner.private_page(_Stub(True), "entry", _clone_plan())["private"]  # type: ignore[arg-type]
    exit_ = Runner.private_page(_Stub(True), "exit", _clone_plan())["private"]   # type: ignore[arg-type]
    assert entry[0] == "Clone ENTRY XYZ 100C 01/15 0DTE" and "…ABC" in entry[1] and "12:06 ET" in entry[1]
    assert exit_[0] == "Clone EXIT XYZ 100C 01/15 0DTE +$49.30 (+24.6%)" and "reason target" in exit_[1]
    assert SENTINEL not in repr((entry, exit_)) and "PA0000000" not in repr((entry, exit_))


def test_clone_private_page_never_raises() -> None:
    from wt.live.runner_o import Runner
    stub = _Stub(True)
    stub.cfg = {}                                                                # no exits block at all
    assert Runner.private_page(stub, "entry", _clone_plan()) == {}               # type: ignore[arg-type]


def test_gap_hunter_private_page() -> None:
    from types import SimpleNamespace

    from wt.live import runner_s
    broker = SimpleNamespace(account_number="PA0000000DEF")
    off = runner_s.private_page(SimpleNamespace(private_on=False), broker, "entry", symbol="XYZ", qty=100,
                                fill=10.0, stop=9.5, at=None)
    assert off == {}
    on = runner_s.private_page(SimpleNamespace(private_on=True), broker, "exit", symbol="XYZ", qty=100, entry=10.0,
                               exit_px=10.5, r_mult=1.0, reason="stop", estimated=False,
                               at=dt.datetime(2026, 1, 15, 15, 12, tzinfo=dt.UTC))["private"]
    assert on[0] == "Gap Hunter EXIT XYZ +$50.00 (+5.0%)" and "…DEF" in on[1] and "reason stop" in on[1]
    bad = runner_s.private_page(SimpleNamespace(private_on=True), broker, "exit", bogus=1)["private"]
    assert bad[0] == "Trade page"                                                # never raises
