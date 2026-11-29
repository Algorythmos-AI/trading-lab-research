"""The options clone on the host trades only while it holds its own primary lease (`wt-leases/paper-o`), as Gap Hunter
holds `paper-s` (audit 2026-11-28, finding F): two hosts can never both enter for it. Refused, or any doubt, means
entries off for the session, exits still managed, and a page. A shadow host and a console checkout take no lease."""
import datetime as dt

import pytest

from wt.live import runner_o
from wt.ops import lease


class Adapter:
    def __init__(self, *a):
        pass


class Stop(Exception):
    pass


class Pages:
    def __init__(self, *a, **k):
        self.fired: list[tuple] = []
        self.resolved: list[tuple] = []

    def fire(self, key, title, msg, prio):
        self.fired.append((key, title, msg, prio))

    def resolve(self, key, title, msg):
        self.resolved.append((key, title, msg))

    def close(self, *a):
        pass


@pytest.fixture
def started(monkeypatch, tmp_path):
    """Run runner_o.run() up to the Runner's construction; keep its exits-only reason, the journal, the pages and the
    leases asked for."""
    import wt.brokers.alpaca_options_paper as aop
    seen: dict = {"asked": []}
    events: list = []
    pages = Pages()
    monkeypatch.setenv("MODE", "paper")
    monkeypatch.setenv("WT_HOST", "systemd")
    monkeypatch.delenv("WT_ROLE", raising=False)
    monkeypatch.delenv("WT_EXITS_ONLY", raising=False)
    monkeypatch.setattr("wt.ops.locks.LOCK_DIR", tmp_path / "locks")
    monkeypatch.setattr(runner_o.lv, "is_session", lambda d: True)
    monkeypatch.setattr(aop, "keys", lambda: ("k", "s", True))
    monkeypatch.setattr(aop, "AlpacaOptionsPaperBroker", Adapter)
    monkeypatch.setattr(runner_o, "ARM_AT", dt.time(0, 0))
    monkeypatch.setattr(runner_o, "Pager", lambda *a, **k: pages)
    monkeypatch.setattr(runner_o, "write", lambda event, **kw: events.append((event, kw)) or True)
    monkeypatch.setattr(runner_o, "load_events", lambda: ([], []))
    monkeypatch.setattr(runner_o, "AlpacaFeeds", lambda *a, **k: None)
    monkeypatch.setattr(runner_o.clone_site, "publisher_from_env", lambda: None)

    def runner(day, cfg, lim, feeds, broker, *a, **kw):
        seen["exits_only"] = kw.get("exits_only")
        raise Stop
    monkeypatch.setattr(runner_o, "Runner", runner)

    def go(result=None, raises=None):
        def acquire(client=None, holder=None, key=lease.KEY):
            seen["asked"].append(key)
            if raises is not None:
                raise raises
            return result
        monkeypatch.setattr(lease, "acquire", acquire)
        with pytest.raises(Stop):
            runner_o.run(dt.date(2026, 11, 25))   # a past day: the arm wait is over at once
        return seen, events, pages
    return go


def test_a_held_lease_leaves_entries_on_and_clears_the_page(started):
    seen, events, pages = started(lease.Result(True, "held by gcp-use1 until 2026-12-01T09:00:00+00:00"))
    assert seen["asked"] == ["paper-o"]                       # its own lease, never Gap Hunter's or the retired one
    assert seen["exits_only"] is None
    assert ("lease", {"held": True, "reason": "held by gcp-use1 until 2026-12-01T09:00:00+00:00"}) in events
    assert [k for k, *_ in pages.resolved] == ["options-clone:lease"] and pages.fired == []


def test_a_refused_lease_turns_entries_off_and_pages_without_the_reason(started):
    why = "held by other-host until 2026-12-01T09:00:00+00:00"
    seen, events, pages = started(lease.Result(False, why))
    assert seen["exits_only"] == "primary lease not held"
    assert ("lease", {"held": False, "reason": why}) in events                 # the why is in the journal
    assert len(pages.fired) == 1 and pages.resolved == []
    key, title, msg, prio = pages.fired[0]
    assert (key, title, prio) == ("options-clone:lease", "Options clone: no primary lease, entries off", 4)
    assert "other-host" not in msg and "other-host" not in title and "other-host" not in seen["exits_only"]
    assert ("page", {"key": "lease", "title": title}) in events            # so the daily review lists it


def test_a_lease_check_that_raises_is_a_refusal(started):
    seen, events, pages = started(raises=RuntimeError("boom"))
    assert seen["exits_only"] == "primary lease not held"
    assert ("lease", {"held": False, "reason": "lease check failed (RuntimeError)"}) in events
    assert [k for k, *_ in pages.fired] == ["options-clone:lease"]


def test_an_exits_only_launch_keeps_its_own_reason_when_the_lease_is_refused(started, monkeypatch):
    monkeypatch.setenv("WT_EXITS_ONLY", "1")
    seen, _, pages = started(lease.Result(False, "lease store unreachable (ConnectionError)"))
    assert seen["exits_only"] == "exits-only launch" and len(pages.fired) == 1


def test_a_shadow_host_takes_no_lease(started, monkeypatch):
    monkeypatch.setenv("WT_ROLE", "shadow")
    seen, events, pages = started(lease.Result(True, "x"))
    assert seen["asked"] == [] and not any(e == "lease" for e, _ in events)
    assert seen["exits_only"] == "shadow host: this session never places orders"
    assert pages.fired == [] and pages.resolved == []


@pytest.mark.parametrize("host", [None, "", "launchd", "Systemd"])
def test_a_console_checkout_takes_no_lease(started, monkeypatch, host):
    if host is None:
        monkeypatch.delenv("WT_HOST", raising=False)
    else:
        monkeypatch.setenv("WT_HOST", host)
    seen, events, _ = started(lease.Result(False, "x"))
    assert seen["asked"] == [] and seen["exits_only"] is None and not any(e == "lease" for e, _ in events)
