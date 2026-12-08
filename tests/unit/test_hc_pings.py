"""Pings that used to vanish: a refused ping now leaves a line without the key, the armed check hears about a weekday
with no session (only when the exchange calendar agrees), and the restore test reports to its own check."""
from __future__ import annotations

import datetime as dt

import pytest
import requests

from wt.live import runner_o
from wt.ops import backup, hc
from wt.ops.window import Session

KEY = "k3y-should-never-print"


class Resp:
    def __init__(self, ok: bool, status: int) -> None:
        self.ok, self.status_code = ok, status


def test_a_refused_ping_is_logged_without_the_key(monkeypatch: pytest.MonkeyPatch,
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("HC_PING_KEY", KEY)
    monkeypatch.delenv("WT_ROLE", raising=False)
    monkeypatch.setattr(hc.requests, "post", lambda *a, **k: Resp(False, 404))
    assert hc.ping("wt-routine", "fail", "exit 1") is False
    err = capsys.readouterr().err
    assert "wt-routine fail refused (HTTP 404)" in err and KEY not in err


def test_an_unreachable_ping_is_logged_without_the_url(monkeypatch: pytest.MonkeyPatch,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("HC_PING_KEY", KEY)
    monkeypatch.delenv("WT_ROLE", raising=False)

    def boom(url: str, **_: object) -> Resp:
        raise requests.ConnectionError(f"cannot reach {url}")
    monkeypatch.setattr(hc.requests, "post", boom)
    assert hc.ping("wt-routine") is False
    err = capsys.readouterr().err
    assert "wt-routine success not sent (ConnectionError)" in err and KEY not in err


def test_an_accepted_ping_prints_nothing(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("HC_PING_KEY", KEY)
    monkeypatch.delenv("WT_ROLE", raising=False)
    monkeypatch.setattr(hc.requests, "post", lambda *a, **k: Resp(True, 200))
    assert hc.ping("wt-routine") is True
    assert capsys.readouterr().err == ""


DAY = dt.date(2026, 12, 25)


def session(d: dt.date) -> Session:
    return Session(d, dt.datetime.combine(d, dt.time(9, 30), runner_o.NEW_YORK),
                   dt.datetime.combine(d, dt.time(16), runner_o.NEW_YORK))


@pytest.mark.parametrize(("cal", "want"), [
    (({}, True), [("wt-paper-o-armed", "", "no session today")]),                         # both agree: no session
    (({DAY: session(DAY)}, True), [("wt-paper-o-armed", "fail",
                                    "calendar disagree: the exchange calendar has a session today")]),
    (({}, False), []),                                                                     # unreadable: say nothing
])
def test_a_weekday_with_no_session_tells_the_armed_check(monkeypatch: pytest.MonkeyPatch, cal: tuple[object, bool],
                                                         want: list[tuple[str, str, str]]) -> None:
    pings: list[tuple[str, str, str]] = []
    rows: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(runner_o.hc, "ping", lambda slug, signal="", body="": pings.append((slug, signal, body)))
    monkeypatch.setattr(runner_o, "write", lambda event, **kw: rows.append((event, kw)))
    monkeypatch.setattr("wt.ops.window.load_sessions", lambda now, back=5, ahead=10: cal)
    runner_o.armed_no_session(DAY)
    assert pings == want
    assert rows and rows[0][0] == "armed_check"


@pytest.mark.parametrize(("code", "signal"), [(0, ""), (1, "fail")])
def test_the_restore_test_reports_to_its_own_check(monkeypatch: pytest.MonkeyPatch, code: int, signal: str) -> None:
    pings: list[tuple[str, str, str]] = []
    monkeypatch.setattr(backup, "_restore_test", lambda: code)
    monkeypatch.setattr(backup.hc, "ping", lambda slug, signal="", body="": pings.append((slug, signal, body)))
    assert backup.restore_test() == code
    assert pings == [("wt-restore-test", signal, f"exit {code}")]
