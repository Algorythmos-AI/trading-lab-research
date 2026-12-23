"""Pages that could vanish without a trace (alerting review, 2026-12-09).

The spool is each page's outbox: written under the state lock before the network is tried, removed only once ntfy
took it, and claimed by a rename so two processes never post the same file. A runner that restarts raises the
entry and exit pages it never raised, and a SIGTERM gives the pager's queue time to go out."""
from __future__ import annotations

import datetime as dt
import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from wt.live import runner_o
from wt.ops import alerts

ROOT = Path(__file__).resolve().parents[2]


class Ntfy:
    """A fake ntfy: records what it took; `up` False refuses everything."""

    def __init__(self, delay: float = 0.0) -> None:
        self.got: list[dict] = []
        self.up, self.delay = True, delay
        self.lock = threading.Lock()

    def __call__(self, msg: dict, topic: str | None, server: str, timeout: float = 5.0) -> bool:
        if self.delay:
            time.sleep(self.delay)
        if not self.up:
            return False
        with self.lock:
            self.got.append(msg)
        return True


@pytest.fixture
def ntfy(monkeypatch: pytest.MonkeyPatch) -> Ntfy:
    n = Ntfy()
    monkeypatch.setattr(alerts, "_send", n)
    return n


def spooled(root: Path) -> list[str]:
    return sorted(p.name for p in (root / "spool").glob("*")) if (root / "spool").exists() else []


def test_a_page_is_in_the_spool_before_the_network_and_leaves_it_once_sent(tmp_path, ntfy, monkeypatch):
    a = alerts.Alerts(root=tmp_path, topic="t")
    seen: list[list[str]] = []
    real = a._post
    monkeypatch.setattr(a, "_post", lambda msg: (seen.append(spooled(tmp_path)), real(msg))[1])
    assert a.fire("k", "Title", "Body", 4) is True
    assert seen and len(seen[0]) == 1 and seen[0][0].endswith(f"{alerts.INFLIGHT}{os.getpid()}")
    assert [m["title"] for m in ntfy.got] == ["Title"] and spooled(tmp_path) == []


def test_a_process_that_dies_after_deciding_to_page_still_pages_once(tmp_path, ntfy, monkeypatch):
    """The gap behind the 12-08 review: a runner gone between the state write and the POST lost the page for good."""
    monkeypatch.setattr(alerts, "_now", lambda: dt.datetime(2026, 12, 8, 15, 0, tzinfo=dt.UTC))   # the key's day
    a = alerts.Alerts(root=tmp_path, topic="t")
    with monkeypatch.context() as m:
        m.setattr(alerts.Alerts, "_deliver", lambda self, path, msg: False)      # dies before the POST
        m.setattr(alerts.Alerts, "flush", lambda self: 0)
        a.fire("options-clone:entry-X:2026-12-08", "Options clone entered", "Body", 4)
    assert ntfy.got == [] and len(spooled(tmp_path)) == 1
    assert a.known("options-clone:entry-X:2026-12-08")
    assert alerts.Alerts(root=tmp_path, topic="t").flush() == 1                     # any later job's flush
    assert alerts.Alerts(root=tmp_path, topic="t").flush() == 0
    assert [m["title"] for m in ntfy.got] == ["Options clone entered"] and spooled(tmp_path) == []


def test_two_flushers_never_send_the_same_file_twice(tmp_path, monkeypatch):
    n = Ntfy(delay=0.02)
    monkeypatch.setattr(alerts, "_send", n)
    a = alerts.Alerts(root=tmp_path, topic="t")
    n.up = False
    for i in range(8):
        a.notify(f"T{i}", "m", 3)
    assert len(spooled(tmp_path)) == 8
    n.up = True
    threads = [threading.Thread(target=alerts.Alerts(root=tmp_path, topic="t").flush) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ids = [m["id"] for m in n.got]
    assert len(ids) == 8 and len(set(ids)) == 8 and spooled(tmp_path) == []


def test_a_failed_send_stays_in_the_spool_in_its_place(tmp_path, ntfy):
    a = alerts.Alerts(root=tmp_path, topic="t")
    ntfy.up = False
    assert a.notify("first", "m") is False
    assert a.notify("second", "m") is False
    names = spooled(tmp_path)
    assert len(names) == 2 and all(n.endswith(".json") for n in names)
    ntfy.up = True
    assert a.flush() == 2
    assert [m["title"] for m in ntfy.got] == ["first", "second"]


def test_a_claim_left_by_a_dead_process_is_recovered(tmp_path, ntfy):
    a = alerts.Alerts(root=tmp_path, topic="t")
    ntfy.up = False
    a.notify("orphan", "m")
    (f,) = (tmp_path / "spool").glob("*.json")
    stale = f.with_name(f"{f.name}{alerts.INFLIGHT}99999")
    os.rename(f, stale)
    assert a.flush() == 0                                       # a fresh claim belongs to someone: left alone
    old = time.time() - alerts.INFLIGHT_STALE_S - 5
    os.utime(stale, (old, old))
    ntfy.up = True
    assert a.flush() == 1 and [m["title"] for m in ntfy.got] == ["orphan"]


def test_a_page_that_expires_undelivered_says_so(tmp_path, ntfy, capsys):
    a = alerts.Alerts(root=tmp_path, topic="t")
    ntfy.up = False
    a.notify("old", "m", 3)
    (f,) = (tmp_path / "spool").glob("*.json")
    msg = json.loads(f.read_text())
    msg["at"] = (alerts._now() - alerts.SPOOL_MAX_AGE * 2).isoformat()
    f.write_text(json.dumps(msg))
    ntfy.up = True
    assert a.flush() == 0 and spooled(tmp_path) == []
    assert "a page expired undelivered" in capsys.readouterr().err


def test_history_keeps_only_fired_and_resolved(tmp_path, ntfy):
    """The dashboard's alert log has exactly these two events (publish.py, snapshot.schema.json)."""
    a = alerts.Alerts(root=tmp_path, topic="t")
    ntfy.up = False
    a.fire("k", "T", "m")
    ntfy.up = True
    a.resolve("k", "T ok", "m")
    a.flush()
    events = {json.loads(x)["event"] for x in (tmp_path / "history.jsonl").read_text().splitlines()}
    assert events == {"fired", "resolved"}


def test_the_pager_says_what_it_could_not_deliver(capsys):
    class Broken:
        def fire(self, *a):
            raise OSError("disk full")
    p = alerts.Pager(Broken(), maxsize=1)
    p.fire("k", "T", "m")
    p.close(5.0)
    assert "the pager could not hand over a page (OSError)" in capsys.readouterr().err
    q = alerts.Pager(SimpleNamespace(fire=lambda *a: time.sleep(0.3)), maxsize=1)
    for _ in range(5):
        q.fire("k", "T", "m")
    q.close(5.0)
    assert q.dropped >= 1 and "dropped" in capsys.readouterr().err


def test_a_silent_or_unreadable_pager_never_reraises_a_page():
    assert alerts.Pager(None).known("anything") is True

    class Bad:
        def known(self, key):
            raise ValueError
    assert alerts.Pager(Bad()).known("k") is True


class FakePager:
    def __init__(self, known: set[str]) -> None:
        self.k = known

    def known(self, key: str) -> bool:
        return key in self.k


def plan(tid: str, fill: float | None, state: str, recorded: bool = True) -> SimpleNamespace:
    return SimpleNamespace(trade_id=tid, fill=fill, state=state, recorded=recorded)


K = "options-clone:{}-2026-12-08-O-{}:2026-12-08"


@pytest.mark.parametrize(("exits_only", "known", "want"), [
    (None, set(), ["entry O-1", "entry O-2", "exit O-2", "entry O-4"]),
    (None, {K.format("entry", 1), K.format("entry", 2), K.format("exit", 2), K.format("entry", 4)}, []),
    (None, {K.format("entry", 2)}, ["entry O-1", "exit O-2", "entry O-4"]),
    ("shadow host: exits only", set(), []),                                               # a shadow never pages
])
def test_a_restarted_runner_raises_only_the_trade_pages_it_never_raised(exits_only, known, want):
    """O-3 never filled; O-4 is closed but not yet booked, so its exit page waits for finish()."""
    calls: list[str] = []
    plans = [plan("2026-12-08-O-1", 1.0, "open"), plan("2026-12-08-O-2", 2.0, "closed"),
             plan("2026-12-08-O-3", None, "cancelled"), plan("2026-12-08-O-4", 1.0, "closed", recorded=False)]
    fake = SimpleNamespace(exits_only=exits_only, session="2026-12-08", pager=FakePager(known), today=lambda: plans,
                           entry_page=lambda p: calls.append(f"entry {p.trade_id[-3:]}"),
                           exit_page=lambda p: calls.append(f"exit {p.trade_id[-3:]}"))
    runner_o.Runner.catch_up_pages(fake)        # type: ignore[arg-type]
    assert calls == want


def test_a_problem_page_is_keyed_by_the_session_so_it_pages_again_another_day():
    fired: list[str] = []
    rows: list[tuple] = []
    fake = SimpleNamespace(session="2026-12-08", pager=SimpleNamespace(fire=lambda key, *a: fired.append(key)),
                           write=lambda *a, **k: rows.append((a, k)))
    runner_o.Runner.page(fake, "not-flat", "Options clone NOT FLAT", "m", 5)     # type: ignore[arg-type]
    assert fired == ["options-clone:not-flat:2026-12-08"] and rows[0][0] == ("page",)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_sigterm_lets_queued_pages_go_out_then_ends_as_before(tmp_path):
    out = tmp_path / "sent.txt"
    code = textwrap.dedent(f"""
        import time, sys
        from wt.live.runner_o import flush_on_sigterm
        from wt.ops.alerts import Pager

        class Slow:
            def once_per_day(self, key, title, message, priority, day=None):
                time.sleep(1.0)                      # a slow ntfy: the page is still queued when SIGTERM comes
                open({str(out)!r}, "a").write(key + "\\n")

        p = Pager(Slow())
        flush_on_sigterm(p)
        p.once_per_day("options-clone:exit-X", "T", "m", 4, day="2026-12-08")
        print("ready", flush=True)
        time.sleep(30)
    """)
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "PYTHONPATH": "src"},
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout is not None and proc.stdout.readline().strip() == "ready"
    started = time.monotonic()
    proc.send_signal(signal.SIGTERM)
    rc = proc.wait(timeout=15)
    assert rc == -signal.SIGTERM                            # ends exactly as an unhandled SIGTERM did (143 to jobs)
    assert time.monotonic() - started < runner_o.PAGER_FLUSH_S + 2
    assert out.read_text().splitlines() == ["options-clone:exit-X"]
