"""Every phone alert the code can send stays inside the allowlist (wt.ops.alerts, "What a page may carry").

The ntfy topic is public. tests/unit/alert_sites.py finds every place in src/ and scripts/ where an alert's title and
message are made, from the code itself. Each one needs an entry in SITES below; a new alert without one fails
`test_every_alert_the_code_can_send_has_an_entry`. An entry gives hostile values for the names the text uses (a
symbol from the desks' own universe, a price, a dollar amount, an exception carrying a path and a URL, a very long
string), or drives the real formatting function with them; the rendered page must then hold none of those, and only
PAGE_CHARS within the length caps. A value the code legitimately sends (a count, an enum word, a time) is given as
what it is, and the guard it goes through is what the test proves.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest
import yaml

import alert_sites
from wt.ops import alerts
from wt.ops.alerts import MESSAGE_MAX, PAGE_CHARS, TITLE_MAX

ROOT = Path(__file__).resolve().parents[2]


def universe() -> list[str]:
    """The desks' tradable names, read from the repository's config (never a hand list)."""
    desk = yaml.safe_load((ROOT / "config" / "options_desk.yaml").read_text())["names"]
    risk = yaml.safe_load((ROOT / "config" / "risk.yaml").read_text())
    b = [s for block in risk.values() if isinstance(block, dict) for s in block.get("allowlist") or []]
    return sorted({*map(str, desk), *map(str, b)})


NAMES = universe()
LONG = "Z" * 4000
T = (f"{' '.join(NAMES)} broke 123.45 for US$1,234.56 at PA3XKQ7Z9R; RuntimeError: [Errno 2] No such file: "
     f"/home/wt/trading/var/alerts/state.json see https://lab.example/api?token=sekrit {LONG}")
N = 123.45
E = RuntimeError(T)
MARKERS = ("123.45", "1,234", "$", "PA3XKQ", "/home/", "var/alerts", "://", "lab.example", "sekrit", "Errno",
           "No such file", "Z" * 20)


def problems(title: str, message: str) -> list[str]:
    out = []
    for name, text, cap in (("title", title, TITLE_MAX), ("message", message, MESSAGE_MAX)):
        if not PAGE_CHARS.fullmatch(text):
            out.append(f"{name} has a character outside the allowlist: {text[:160]!r}")
        if len(text) > cap or not text.strip():
            out.append(f"{name} length {len(text)}")
        out += [f"{name} carries {m!r}" for m in MARKERS if m in text]
        out += [f"{name} names {s}" for s in NAMES if re.search(rf"\b{re.escape(s)}\b", text)]
    return out


class Recorder:
    """Stands in for wt.ops.alerts.Alerts: records what would be sent, rendered as it would be. Sends nothing."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def _add(self, title: str, message: str) -> bool:
        self.sent.append(alerts.render(title, message))
        return True

    def fire(self, key, title, message, priority=4, tags=()):
        return self._add(title, message)

    def resolve(self, key, title, message, priority=2):
        return self._add(title, message)

    def once_per_day(self, key, title, message, priority=3, day=None):
        return self._add(title, message)

    def notify(self, title, message, priority=3, tags=()):
        return self._add(title, message)


# ---- drivers: the real formatting functions, called with hostile inputs --------------------------------------------

def drive_summary(tmp: Path) -> list[tuple[str, str]]:
    from wt.ops import jobs
    # R is what the summary is for (R13: R and % only), so R values are R-like here; everything else is hostile.
    led = tmp / "ledger.jsonl"
    led.write_text("\n".join(json.dumps(x) for x in [
        {"session": T, "strategy": f"watchlist_bull_flag {T}", "symbol": NAMES[0], "R": 1.25},
        {"session": T, "strategy": "B_qqq_qqqm", "R": -1.0},
        {"session": T, "session_marker": True}]))
    line = jobs.forward_summary(led)
    assert line
    from wt.ops import control                     # every desk's kill file on: the longest note the page can carry
    with pytest.MonkeyPatch.context() as mp:
        s, o = tmp / "s" / "KILL", tmp / "o" / "KILL"
        for f in (tmp / "KILL", s, o):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x")
        mp.setattr(control, "DESK_KILLS", {"root": None, "options": o, "s": s})
        note = control.paused_note(tmp)
    assert note.count(",") == 2
    return [alerts.render("Trading Lab daily summary", line + note)]


def drive_flag_chain(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Every desk's chain page, and one for a desk with a hostile name. The flag files land in tmp."""
    from wt.core.desk import DESKS
    from wt.ops import backup
    monkeypatch.setattr(backup, "CHAIN_FLAG", tmp / "chain-broken")
    r = Recorder()
    for desk in [*DESKS.values(), NS(name=T, alert_prefix="x:")]:
        backup.flag_chain([T, T], r, NS(name=desk.name, alert_prefix=desk.alert_prefix,
                                        chain_flag=tmp / f"chain-{len(r.sent)}"))
    return r.sent


def drive_clear_chain(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Every desk's chain-restored notice, and one for a desk with a hostile name."""
    from wt.core.desk import DESKS
    from wt.ops import backup
    monkeypatch.setattr(backup, "CHAIN_FLAG", tmp / "chain-broken")
    r = Recorder()
    for desk in [*DESKS.values(), NS(name=T, alert_prefix="x:")]:
        d = NS(name=desk.name, alert_prefix=desk.alert_prefix, chain_flag=tmp / f"absent-{len(r.sent)}")
        backup.clear_chain(r, d)
    return r.sent


def drive_gap_watch() -> list[tuple[str, str]]:
    """Every finding of wt.ops.gap_watch, from hostile heartbeats and counts, as the watch would page it."""
    from wt.core.clock import ET
    from wt.ops import gap_watch as gw
    day = dt.date(2026, 11, 24)
    op, cl = (dt.datetime.combine(day, dt.time(h, m), tzinfo=ET) for h, m in ((9, 30), (16, 0)))
    now = dt.datetime.combine(day, dt.time(11, 0), tzinfo=ET)
    started = op.isoformat()
    out = [alerts.render("Gap Hunter: running and armed", "The session is watched again.")]
    for hb in (None, {"started": T}, {"started": started, "status": T}, {"started": started, "status": "refused"},
               {"started": started, "status": "running"}):
        for alive, armed in ((True, False), (False, True), (False, False)):
            for held in (0, 1, N, T):
                out += [alerts.render(f.title, f.message) for f in gw.findings(now, op, cl, hb, alive, armed, held)]
    for held in (1, N, T):                                               # Gap Hunter v2: open with no runner
        f = gw.v2_finding(dt.datetime.combine(day, dt.time(7, 30), tzinfo=ET), cl, False, held)
        if f is not None:
            out.append(alerts.render(f.title, f.message))
    out.append(alerts.render("Gap Hunter v2: no unwatched position", "Its positions are watched again."))
    assert len(out) > 20
    return out


def drive_stop_page() -> list[tuple[str, str]]:
    from wt.ops import evidence
    out = []
    for step in (*evidence.STEPS, T):
        for outcome in (*evidence.OUTCOMES, T):
            for files in (0, 1, N, T):
                e = evidence.Stop(step, outcome, T)
                out.append(alerts.render(*evidence.stop_page(e, T, files)))
                out.append(alerts.render(*evidence.stop_page(e, "2026-W46", files)))
    return out


def drive_visibility() -> list[tuple[str, str]]:
    from wt.ops import visibility as v
    out = []
    for st in (v.State(confirmed=T, last_cause=T, unknown_streak=N), v.State(confirmed="public", last_cause="timeout",
                                                                            unknown_streak=3)):
        for ev in ("not-private", "private-again", "unknown", "known-again", "gh-missing", "gh-back"):
            r = Recorder()
            v.page(ev, st, r)
            out += r.sent
    return out


def drive_pipeline_check() -> list[tuple[str, str]]:
    from wt.options import pipeline_check as pc
    checks = [pc.Check(f"options.levels.{s}", "fail", False, T) for s in NAMES]
    checks += [pc.Check(T, "fail", False, T), pc.Check("calendar.earnings", "fail", False, T)]
    return [alerts.render(*pc.alert_text(slot, date, checks))
            for slot in ("pre-open", "after-close", T) for date in ("2026-11-12", T)]


def drive_shadow_not_clean() -> list[tuple[str, str]]:
    """The Radar -> Options shadow's not-clean page: hostile dates and reasons, and every real reason code."""
    from wt.options import radar_select as rs
    return [alerts.render(*rs.page_text(day, reasons))
            for day in ("2026-11-24", T) for reasons in (list(rs.NOT_CLEAN), [T, *NAMES], [])]


def drive_webull_alarms() -> list[tuple[str, str]]:
    """Every alarm page of the Webull journal publisher, with hostile values where the code takes any."""
    from wt.webull import publish as wp
    keys = sorted({k for k, _e in wp.ALARM_KEYS} | {T})
    out = []
    for key in keys:
        for event in ("start", "still", "clear", T):
            for since in (None, dt.datetime(2026, 11, 16, 15, 4, tzinfo=dt.UTC), T):
                out.append(alerts.render(*wp.page_text(key, event, since, T, N)))       # type: ignore[arg-type]
                out.append(alerts.render(*wp.page_text(key, event, None, "transient", 3)))
    return out


# ---- the entries ----------------------------------------------------------------------------------------------------

def p_obj() -> NS:
    return NS(root=NAMES[0], symbol=T, side=T, setup=T, level=N, trade_id=T, exit_reason=T, fill=N, own_qty=N, state=T,
              filled_at=T, exit_at=T)


S: dict[str, Any] = {}           # site id -> bindings dict, or a callable(tmp_path, monkeypatch) -> pages

def site(sid: str, value: Any) -> None:
    sid = alert_sites.norm_id(sid)
    assert sid not in S, sid
    S[sid] = value


def drive_exp0037(tmp_path, monkeypatch) -> list[tuple[str, str]]:
    import importlib.util
    spec = importlib.util.spec_from_file_location("exp0037_replay_alert", ROOT / "scripts" / "exp0037_replay.py")
    drv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(drv)
    sent: list[tuple[str, str]] = []

    class Capture:
        def once_per_day(self, key, title, message, priority):
            sent.append((title, message))
    monkeypatch.setattr(alerts, "Alerts", Capture)
    drv.page_done(40, ["supported", "falsified", f"{NAMES[0]} at 581.40 /home/wt/x https://h.example " * 20])
    drv.page_done(10 ** 6, ["too_few"] * 3)
    return sent


site("scripts/exp0037_replay.py::page_done::'exp0037:ran' | 'EXP-0037: the replay has run'",
     lambda tmp_path, monkeypatch: drive_exp0037(tmp_path, monkeypatch))
site("scripts/forward_test.py::Context.ensure_pool::'forward:scan-failed' | 'Forward test: the scan had no data'",
     {"d": T, "e": E})
site("scripts/forward_test.py::Context.ensure_pool::'forward:scan-thin' | 'Forward test: the scan looks thin'",
     {"d": T, "low": [T, (T, T, T), ("tier1", T, N), [T]]})
site("scripts/options_clone_review.py::alert_check::'options-clone:alert-check' | 'Options clone: alert check failed'",
     {"day": T, "entries": N, "exits": T, "entry_pages": N, "exit_pages": T, "unsent": N})
site("scripts/premarket_routine.py::run::'routine:scan-failed' | 'Dry run: the scan had no data'",
     {"d": T, "hhmm": T, "failed": {"scan_failed": T}})
site("scripts/premarket_routine.py::run::'routine:sip-fallback' | 'Dry run: no consolidated bars'", {"d": T, "hhmm": T})
site("scripts/premarket_routine.py::run::'routine:live-pool' | 'Gap Hunter: no morning pool'", {})
RB = "src/wt/live/runner_b.py::_session"
site(f"{RB}.adopt_orphan::'paper-b:orphan' | 'Paper B adopted a position it did not open'", {"qty": N})
site(f"{RB}.check_positions::f'paper-b:out-of-mandate:{{sym}}' | \"Position outside strategy B's mandate\"",
     {"qty": N, "sym": NAMES[0]})
site(f"{RB}.page_reconcile::'paper-b:unknown-position' | 'Paper B: position needs attention'", {"bad": [T, T]})
site(f"{RB}::'paper-b:clock-skew' | 'Paper B clock check: ok'", {})
site(f"{RB}::'paper-b:clock-skew' | 'Paper B skipped an entry: clock check failed'", {"skew": N})
site(f"{RB}::'paper-b:close-unknown' | 'Paper B: session close unknown'", {})
site(f"{RB}::'paper-b:lease' | 'Paper B: no primary lease, entries off'", {"held": NS(reason=T)})
site(f"{RB}::'paper-b:no-inputs' | 'Paper B could not check its signal today'", {})
site(f"{RB}::'paper-b:not-flat' | 'Paper B NOT FLAT at the close'", {"qty": N})
site(f"{RB}::'paper-b:not-flat' | 'Paper B could not verify flat after the close'", {})
site(f"{RB}::'paper-b:not-flat' | 'Paper B is SHORT at the close'", {"qty": -N})
site(f"{RB}::'paper-b:not-flat' | 'Paper B is SHORT'", {"qty": -N})
site(f"{RB}::'paper-b:signal-not-acted' | 'Paper B had a signal and did not act'", {})
site(f"{RB}::'paper-b:stop-rule' | f'paper-b stopped by its stop rule ({{page.record(r",
     {"rule": NS(decision=T), "fired": NS(kind=T, detail=T)})
site("src/wt/live/runner_b.py::run::'paper-b:second-runner' | 'paper-b: a second runner refused to start'", {})
RS = "src/wt/live/runner_s.py"
site(f"{RS}::_start::'paper-s:refused-keys' | 'Gap Hunter refused to start: key pair'", {})
site(f"{RS}::_start::'paper-s:second-runner' | 'paper-s: a second runner refused to start'", {})
site(f"{RS}::_session.adopt::'paper-s:orphan' | 'Sleeve S adopted a position it did not open'", {"qty": N})
site(f"{RS}::_session.consider::'paper-s:clock-skew' | 'Sleeve S clock check: ok'", {})
site(f"{RS}::_session.consider::'paper-s:clock-skew' | 'Sleeve S skipped an entry: clock check failed'", {"skew": N})
site(f"{RS}::_session.gap_place::'paper-s:clock-skew' | 'Sleeve S clock check: ok'", {})
site(f"{RS}::_session.gap_place::'paper-s:clock-skew' | 'Sleeve S skipped an entry: clock check failed'", {"skew": N})
site(f"{RS}::_session.sweep_positions::'paper-s:over-caps' | 'Sleeve S: a position over its hard caps'",
     {"pos": NS(symbol=NAMES[0], qty=N, avg_price=N)})
site(f"{RS}::_session.sweep_positions::'paper-s:short' | 'Sleeve S is SHORT'",
     {"pos": NS(symbol=NAMES[0], qty=-N, avg_price=N)})
site(f"{RS}::_session::'paper-s:close-unknown' | 'Sleeve S: session close unknown'", {})
site(f"{RS}::_session::'paper-s:lease' | 'Sleeve S: no primary lease, entries off'", {})
site(f"{RS}::_session::'paper-s:lease' | 'Sleeve S: primary lease held'", {})
site(f"{RS}::_session::'paper-s:not-flat' | 'Sleeve S NOT FLAT at the close'",
     {"pos": NS(symbol=NAMES[0], qty=N, avg_price=N)})
site(f"{RS}::_session::'paper-s:not-flat' | 'Sleeve S could not verify flat after the close'", {})
site(f"{RS}::_session::'paper-s:not-flat' | 'Sleeve S: no long position after the close'", {})
site(f"{RS}::after_close_check::'paper-s:not-flat' | 'Sleeve S NOT FLAT at the close'",
     {"longs": [NS(symbol=NAMES[0], qty=N, avg_price=N)]})
site(f"{RS}::after_close_check::'paper-s:not-flat' | 'Sleeve S could not verify flat after the close'", {})
site(f"{RS}::after_close_check::'paper-s:short-at-close' | 'Sleeve S is SHORT at the close'",
     {"shorts": [NS(symbol=NAMES[0], qty=-N, avg_price=N)]})
site(f"{RS}::_session::'paper-s:not-paper' | 'Sleeve S stopped: not a paper account'", {})
site(f"{RS}::_session::'paper-s:short-at-close' | 'Sleeve S is SHORT at the close'",
     {"pos": NS(symbol=NAMES[0], qty=-N, avg_price=N)})
site(f"{RS}::_session::'paper-s:short-at-close' | 'Sleeve S: no short position after the close'", {})
site(f"{RS}::_session::'paper-s:stop-rule' | f'paper-s stopped by its stop rule ({{page.record(r",
     {"rule": NS(decision=T), "fired": NS(kind=T, detail=T)})
site(f"{RS}::_session.x_check::'paper-s:execution-stop' | f'Gap Hunter stopped: execution stop {{x.code}} ({{pa",
     {"x": NS(code="X3", detail=T), "xrules": NS(decision=T)})          # a code from the closed set X1 to X5
site(f"{RS}::_session.protect::'paper-s:protect-failed' | 'Gap Hunter could not protect a position'", {})   # DEC-0077
site(f"{RS}::_session.book::position_key(p, day) | 'Gap Hunter closed its trade'",
     {"r_mult": T, "estimated": True})                                   # R goes through page.ratio: "?R" for junk
site(f"{RS}::_session.manage::'paper-s:data-timeout' | 'Gap Hunter has no quotes for an open position'", {})
site(f"{RS}::_session.on_entry::position_key(p, day) | 'Gap Hunter is in a trade'", {})
# Gap Hunter v2 (HYP-0076): its entry's clock check and its watched position's quote outage, as the others word them
site(f"{RS}::_session.mom_place::'paper-s:clock-skew' | 'Sleeve S clock check: ok'", {})
site(f"{RS}::_session.mom_place::'paper-s:clock-skew' | 'Sleeve S skipped an entry: clock check failed'", {"skew": N})
site(f"{RS}::_session.mom_manage::mom_key('data-timeout', p) | 'Gap Hunter has no quotes for an open position'", {})
site(f"{RS}::_session.mom_stop_bid::mom_key('stop-unconfirmed', p) | 'Gap Hunter\'s bid is at its stop, unconfirmed'", {})
site(f"{RS}::_session.mom_send_exit::mom_key('exit-missed', p) | 'Gap Hunter\'s exit is not filling'", {})
site(f"{RS}::_session.mom_send_exit::mom_key('exit-halted', p) | 'Gap Hunter cannot sell: no fresh quote'", {})
site(f"{RS}::_session.mom_send_exit::mom_key('exit-rejected', p) | 'Gap Hunter\'s exit is being refused'", {})
site(f"{RS}::_session.book::mom_key(kind, p) | 'Gap Hunter\'s exit is done'", {})
site(f"{RS}::_session.mom_scan_bad::f'paper-s:scan-failed:{{day.isoformat()}}' | 'Gap Hunter v2\'s scan keeps failing'",
     {"scan_bad": [T]})
site(f"{RS}::_session.mom_scan_collect::f'paper-s:scan-failed:{{day.isoformat()}}' | 'Gap Hunter v2\'s scan: ok'", {})
site(f"{RS}::_session::'paper-s:v2-inputs' | 'Gap Hunter v2 armed with an input missing'", {"lacking": [T, T], "x": T})
site(f"{RS}::_session.news_probe::f'paper-s:news-down:{{day.isoformat()}}' | 'Gap Hunter v2: news unreadable, entries wait'", {})
site(f"{RS}::_session.news_probe::f'paper-s:news-down:{{day.isoformat()}}' | 'Gap Hunter v2: news readable again'", {})
site(f"{RS}::_session::'paper-s:entries-off' | 'Gap Hunter armed with new entries off'", {"off": [T, T]})
site(f"{RS}::_session::'paper-s:loop-error' | 'Gap Hunter\'s poll keeps failing'", {"loop_errs": [T]})
site("src/wt/ops/gap_watch.py::run::f'{f.key}:{day}' | f.title", lambda *_: drive_gap_watch())
site("src/wt/ops/gap_watch.py::run::f'{key}:{day}' | 'Gap Hunter: running and armed'", lambda *_: drive_gap_watch())
site("src/wt/ops/gap_watch.py::run::f'{V2_KEY}:{day}' | 'Gap Hunter v2: no unwatched position'",
     lambda *_: drive_gap_watch())
RO = "src/wt/live/runner_o.py::Runner"
NOW = NS(now=lambda: T)                     # a Runner whose clock answers junk: the time guard must still hold
site(f"{RO}.give_up_arm::'arm-broker' | 'Clone: broker unreachable at arm'", {"e": E, "self": NOW})
site(f"{RO}.connect_at_arm::'flatten-required' | 'Clone: a position no plan knows'", {"at": T})
site(f"{RO}.arm::'options-level' | 'Clone: account cannot buy options'", {"level": N, "self": NOW})
site(f"{RO}.arm::'plans-unreadable' | 'Clone: plan files unreadable'", {"e": E, "self": NOW})
site(f"{RO}.check_feed_fit::'options-clone:feed-unfit' | 'Clone: feed unfit, entries off'",
     {"what": T, "value": N, "now": T})
site(f"{RO}.entry_page::key | f'Clone entry: {{lots(p.own_qty or 1, p.side)}}'",
     {"p": p_obj(), "ex": {"premium_stop_pct": T, "target_pct": N}})
site(f"{RO}.exit::f'exit-failed-{{p.trade_id}}' | 'Options clone: an exit has not filled'",
     {"p": p_obj(), "tries": [T, T]})
site(f"{RO}.finish::'lot-taken-by-hand' | 'Clone: a lot was sold by hand'", {"p": p_obj(), "at": T})
site(f"{RO}.exit_page::key | f'Clone exit: {{lots(p.own_qty or 1, p.side)}}' + ('", {"p": p_obj(), "rop": N})
site(f"{RO}.give_up_arm::'levels' | 'Clone: no levels today'", {"e": E, "self": NOW})
site(f"{RO}.step::'broker unreachable for five minutes with a positi", {})
site(f"{RO}.step::'broker' | 'Clone: broker unreachable'", {"now": T})
site(f"{RO}.step::'premarket-unavailable' | 'Clone: pre-market levels unavailable'", {"now": T})
site(f"{RO}.step::f'options-clone:latched-{{latched}}' | f'Clone latched: {{pg.word(latched, LATCH_KINDS, 'u",
     {"latched": T, "now": T})
site(f"{RO}.step::f'{{pg.count(len(held))}} position still open at {{pg", {"held": [T], "self": NS(ck=NS(critical=T))})
site(f"{RO}.verify::'not-flat' | 'Clone NOT FLAT'", {"own": {T}, "now": T})
site(f"{RO}.verify::'not-flat-unplanned' | 'Clone NOT FLAT: position no plan holds'", {"unplanned": [T], "now": T})
site("src/wt/live/runner_o.py::_run::f'options-clone:broker:{day.isoformat()}' | 'Clone could not connect'",
     {"day": NS(isoformat=lambda: T)})
site("src/wt/live/runner_o.py::take_lease::LEASE_PAGE | 'Clone: no primary lease, entries off'", {})
site("src/wt/live/runner_o.py::take_lease::LEASE_PAGE | 'Clone: primary lease held'", {})
site("src/wt/ops/backup.py::flag_chain::key | title", drive_flag_chain)
site("src/wt/ops/backup.py::nightly::'anchor' | 'Daily evidence anchor failed'", {"why": T})
site("src/wt/ops/backup.py::nightly::'anchor' | 'Daily evidence anchor: ok'", {"why": T})
site("src/wt/ops/backup.py::nightly::'backup' | 'Nightly backup failed'", {"r": NS(returncode=T)})
site("src/wt/ops/backup.py::nightly::'backup' | 'Nightly backup: ok'", {})
site("src/wt/ops/backup.py::clear_chain::key | f'Evidence chain restored: {who}'", drive_clear_chain)
DP = "src/wt/ops/deploy.py"
site(f"{DP}::_settle_ready::f'{{NOTIFY_KEY}}:{{d.astimezone().date().isoformat()}} | 'Host is up to date'", {})
site(f"{DP}::_stuck::'deploy-stuck' | 'A release has waited for hours'",
     {"head": T, "target": T, "waited_h": N, "why": T})
site(f"{DP}::_switch::'deploy' | 'Deploy healthy'", {"after": T})
site(f"{DP}::_switch::'deploy' | 'Deploy rolled back'", {"after": T, "tag": T})
site(f"{DP}::_switch::'deploy-broken' | 'Host left between two releases'", {"after": T, "tag": T, "e": E})
site(f"{DP}::auto::'Deployed automatically' | f\"The host moved {{short_sha(head)}} -> {{short_sha(t",
     {"head": T, "target": T, "n": T})
site(f"{DP}::auto::'deploy-auto-fault' | 'Automatic deploy could not run'", {"e": E})
site(f"{DP}::auto::TOKEN_KEY | 'The host's GitHub token was refused'", {"target": T})
site(f"{DP}::auto::'deploy-broken' | 'Automatic deploy stopped half way'", {"e": E, "head": T})
site(f"{DP}::auto::'deploy-stuck' | 'Release deployed'", {"target": T})
site(f"{DP}::auto::NOTIFY_KEY | 'A deploy needs you'", {"head": T, "target": T, "owner": T})
site(f"{DP}::deploy::'deploy' | 'Deploy refused: tests failed'", {"target": T})
site(f"{DP}::ready::NOTIFY_KEY | 'A deploy is ready'", {"head": T, "target": T, "n": T})
site(f"{DP}::sync_ml::'deploy-ml' | 'ML environment built, not yet in use'", {})
site(f"{DP}::sync_ml::'deploy-ml' | 'ML environment did not sync'", {"e": E})
site(f"{DP}::sync_ml::'deploy-ml' | 'ML environment in sync'", {})
site("src/wt/ops/evidence.py::run::ALERT_PREFIX + step | 'Weekly evidence published again'", {"week": T})
site("src/wt/ops/evidence.py::run::ALERT_PREFIX + word(e.step, STEPS, 'other') | title", lambda *_: drive_stop_page())
JB = "src/wt/ops/jobs.py"
site(f"{JB}::publish_evidence::'evidence' | 'Weekly evidence PR failed'", {})
site(f"{JB}::publish_evidence::'evidence' | 'Weekly evidence PR failed'#2", {})
site(f"{JB}::run_job::'summary' | 'Trading Lab daily summary'", lambda tmp, mp: drive_summary(tmp))


def _job() -> NS:
    return NS(name=T, log=T, desk="stocks")


def _fails() -> list[Any]:
    from wt.ops.preflight import Check
    return [Check(T, False, T), Check("free disk", False, T)]


site(f"{JB}::run_job::job | 'a deploy is still changing the checkout after 30 ", {"job": _job()})
site(f"{JB}::run_job::job | 'another run of this job is still in progress'", {"job": _job()})
site(f"{JB}::run_job::job | 'the stock desk's key pair is not on this host'", {"job": _job()})
site(f"{JB}::run_job::job | 'the forward test is still running after 3 hours'", {"job": _job()})
site(f"{JB}::run_job::job | reason", {"job": _job(), "reason": T, "fails": _fails()})
VP = "src/wt/ops/visibility.py::page"
for _sid in (f"{VP}::KEY_NOT_PRIVATE | 'Repository is not private'", f"{VP}::KEY_NOT_PRIVATE | 'Repository is private again'",
             f"{VP}::KEY_NO_GH | 'gh is installed again'", f"{VP}::KEY_NO_GH | 'gh is not installed on the host'",
             f"{VP}::KEY_UNKNOWN | 'Repository visibility readable again'", f"{VP}::KEY_UNKNOWN | 'Repository visibility unknown'"):
    site(_sid, lambda *_: drive_visibility())
WB = "src/wt/webull/publish.py::page"
for _sid in (f"{WB}::f'webull:{{key}}' | title", f"{WB}::f'webull:{{key}}' | title#2", f"{WB}::title | msg"):
    site(_sid, lambda *_: drive_webull_alarms())
site("src/wt/options/live.py::announce::f'options:rule:{sym}:{rule}' | 'Options: a probation rule triggered'",
     {"bar": T, "hhmm": alerts.hhmm, "sym": NAMES[0], "rule": T, "labels": {T: T}})
site("src/wt/options/pipeline_check.py::run::f'pipeline-check:{slot}' | title", lambda *_: drive_pipeline_check())
site("src/wt/options/pipeline_check.py::run::key | title", lambda *_: drive_pipeline_check())
site("src/wt/options/radar_select.py::page_not_clean::'options-select:not-clean' | title",
     lambda *_: drive_shadow_not_clean())


SITES_FOUND = alert_sites.sites()
# The two job-outcome pages ("<job> failed", "<job> recovered") are keyed by an f-string whose quoting is awkward to
# retype: they take the entry of whichever site's id has this prefix (exactly two must).
JOB_OUTCOME = f"{JB}::run_job::key | "
for _s in SITES_FOUND:
    if _s.id.startswith(JOB_OUTCOME):
        site(_s.id, {"job": _job(), "killed": False, "terminated": False, "code": T, "log": NS(path=Path(T[:200]))})


def test_every_alert_the_code_can_send_has_an_entry():
    found = {s.id for s in SITES_FOUND}
    missing = sorted(found - set(S))
    stale = sorted(set(S) - found)
    assert not missing, "new alert(s) without an allowlist entry in this test:\n  " + "\n  ".join(missing)
    assert not stale, "entries for alerts the code no longer sends:\n  " + "\n  ".join(stale)
    assert len(found) >= 80                        # the scan itself still sees the code


@pytest.mark.parametrize("site_", SITES_FOUND, ids=lambda s: s.id[:120])
def test_every_alert_holds_only_allowlisted_text_with_hostile_inputs(site_, tmp_path, monkeypatch):
    entry = S[site_.id]
    if callable(entry):
        pages = entry(tmp_path, monkeypatch)
    else:
        missing = alert_sites.free_names(site_) - set(entry)
        assert not missing, f"{site_.id}: the entry must give values for {sorted(missing)}"
        pages = [alert_sites.render(site_, entry)]
    assert pages
    bad = [f"{p}" for title, msg in pages for p in problems(title, msg)]
    assert not bad, f"{site_.id}:\n  " + "\n  ".join(sorted(set(bad))[:20])


# ---- the rules themselves --------------------------------------------------------------------------------------

def test_the_universe_comes_from_config_and_is_more_than_one_name():
    assert len(NAMES) >= 10 and "QQQM" in NAMES and "SPY" in NAMES


def test_the_checker_refuses_what_must_never_be_sent():
    ok = ("Paper B NOT FLAT at the close", "3 share(s) still open after the close. Check the broker.")
    assert problems(*ok) == []
    for title, msg in [("x", "SPY broke 123.45"), ("x", "see https://lab.example"), ("x", "US$5 lost"),
                       ("x", "[Errno 2] /home/wt/trading/var/x"), ("x", "a " + "Z" * 30), ("x", "a\"quote\""),
                       ("x" * 121, "fine"), ("x", "y" * 1001), ("x", "NVDA call"), ("", "empty title"),
                       ("x", alerts.render("t", "US$1,234.56 to PA1234567890")[1])]:
        assert problems(title, msg), (title, msg)


@pytest.mark.parametrize(("fn", "good", "out"), [
    (alerts.count, 3, "3"), (alerts.count, 3.0, "3"), (alerts.count, "12", "?"), (alerts.count, N, "?"),
    (alerts.count, True, "?"), (alerts.count, "1e9", "?"), (alerts.count, float("nan"), "?"),
    (alerts.sha, "0123abcd" * 5, "0123abcd"), (alerts.sha, T, "unknown"), (alerts.sha, "XYZ12345", "unknown"),
    (alerts.day, "2026-11-12", "2026-11-12"), (alerts.day, dt.date(2026, 11, 12), "2026-11-12"),
    (alerts.day, T, "unknown date"), (alerts.hhmm, "09:30", "09:30"), (alerts.hhmm, dt.time(9, 30), "09:30"),
    (alerts.hhmm, T, "?"), (alerts.exc_name, E, "RuntimeError"), (alerts.exc_name, T, "an error"),
    (alerts.record, "DEC-0044", "DEC-0044"), (alerts.record, T, "a decision record"),
    (alerts.tag, "runtime-20261112-1", "runtime-20261112-1"), (alerts.tag, T, "the last good tag"),
])
def test_guards(fn, good, out):
    assert fn(good) == out


def test_word_and_ratio_guards():
    assert alerts.word("call", ("call", "put")) == "call" and alerts.word(T, ("call",)) == "other"
    assert alerts.word(NAMES[0], ("call",), "option") == "option"
    assert alerts.ratio(1.234, "+.2f") == "+1.23" and alerts.ratio(0.5, "+.0%") == "+50%"
    assert alerts.ratio(T, "+.2f") == "?" and alerts.ratio(float("inf"), ".0f") == "?" and alerts.ratio(N, "s") == "?"


def test_render_is_what_notify_sends(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "_send", lambda msg, topic, server, timeout=5.0: sent.append(msg) or True)
    alerts.Alerts(root=tmp_path, topic="t").notify("T" * 300, f"US$5 {T}")
    assert (sent[0]["title"], sent[0]["message"]) == alerts.render("T" * 300, f"US$5 {T}")
    assert "[url]" in sent[0]["message"] and "https" not in sent[0]["message"] and len(sent[0]["title"]) == 120


def test_preflight_check_names_are_a_closed_set():
    """A refusal page names the failed checks (preflight.page_reason): every Check(...) the module makes is in it."""
    import ast
    from wt.ops import preflight
    tree = ast.parse((ROOT / "src" / "wt" / "ops" / "preflight.py").read_text())
    made = {n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Check"
            and n.args and isinstance(n.args[0], ast.Constant)}
    assert made and made <= preflight.CHECK_NAMES
    assert preflight.page_reason([preflight.Check(T, False, T)]) == "Preflight failed: a check. The job's log has the detail."


def test_the_deploy_reasons_a_page_names_match_what_the_code_says():
    from wt.ops import deploy
    assert deploy.owner_page("it changes the units, the host helpers or the deploy itself (3 files): deploy it, then "
                             "run sudo wt-install-units").startswith("it changes the units, the host helpers or the "
                                                                    "deploy itself (3 files):")
    assert deploy.owner_page(T) == "it needs the owner" and deploy.stuck_page(T) == "see the log"
    assert deploy.stuck_page("not green (test: failure https://x)") == "main is not green"


def test_the_scan_follows_wrappers_to_where_the_text_is_made():
    ids = {s.id for s in SITES_FOUND}
    assert any("Runner.give_up_arm::'arm-broker'" in i for i in ids)             # runner_o's page()
    assert any("Context.ensure_pool::'forward:scan-failed'" in i for i in ids)  # the forward test's page()
    assert not any(i.endswith("::page::key | title") for i in ids)            # the wrappers themselves are not sites


def test_a_new_alert_without_an_entry_is_caught(tmp_path):
    """The enumeration is the code's own: a module with one more alert, sent directly or through a wrapper, yields
    one more site each, and its free names are what an entry must give."""
    probe = tmp_path / "probe.py"
    probe.write_text("def f(a, sym):\n    a.fire('k', f'{sym} broke out', 'now', 3)\n\n\n"
                     "def page(a, title, msg):\n    a.once_per_day('w', title, msg, 3)\n\n\n"
                     "def g(a, level):\n    page(a, 'Level', f'at {level}')\n")
    found = alert_sites.sites([probe])
    assert sorted(s.id for s in found) == ["probe.py::f::'k' | f'{sym} broke out'", "probe.py::g::a | 'Level'"]
    assert [alert_sites.free_names(s) for s in sorted(found, key=lambda s: s.id)] == [{"sym"}, {"level"}]
    assert {s.id for s in found} - set(S)                    # neither has an entry: the main test would fail


def test_subprocess_is_not_used_to_send(monkeypatch):
    """Belt and braces: nothing in this module's drivers reaches the network or a shell."""
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("no subprocess in the allowlist drivers"))
    assert drive_stop_page() and drive_visibility() and drive_pipeline_check() and drive_shadow_not_clean()


def test_a_job_failed_page_names_its_dated_log_and_how_it_ended():
    from wt.ops import jobs
    name = next(iter(sorted(jobs.KNOWN_LOGS)))
    assert jobs.log_page(Path(f"/x/logs/{name}_20261112.log")) == f"logs/{name}_20261112.log"
    assert jobs.log_page(Path("/x/logs/NVDA_20261112.log")) == "the job's log"
    assert jobs.log_page(Path(f"/x/logs/{name}_2026111.log")) == "the job's log"
    assert jobs.failed_how(True, False, 124) == "was stopped at its deadline"
    assert jobs.failed_how(False, True, 143) == "was stopped by the system (SIGTERM)"
    assert jobs.failed_how(False, False, 2) == "exited with code 2" and jobs.failed_how(False, False, T) == "exited with code ?"


def test_a_sink_whose_text_is_passed_by_keyword_fails_the_scan(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text("def f(a, sym):\n    a.fire('k', title=f'{sym}', message='m')\n")
    with pytest.raises(ValueError, match="by keyword"):
        alert_sites.sites([probe])


def test_the_scan_reads_scripts_recursively():
    assert all(p.suffix == ".py" for p in alert_sites.source_files())
    nested = [p for p in (ROOT / "scripts").rglob("*.py") if p.parent != ROOT / "scripts"]
    assert set(nested) <= set(alert_sites.source_files())


class _Evil:
    def __str__(self):
        raise RuntimeError("str")

    def __format__(self, spec):
        raise RuntimeError("format")

    def __repr__(self):
        raise RuntimeError("repr")


class _EvilStr(str):
    def __format__(self, spec):
        raise RuntimeError("format")


def _hostile_values():
    import numpy as np
    from decimal import Decimal
    return [None, True, False, -1, -3.0, float("nan"), float("inf"), -float("inf"), 10**400, -(10**400), b"SPY",
            np.int64(3), np.float64(2.0), np.float64("nan"), Decimal("3"), Decimal("3.5"), Decimal("NaN"),
            Decimal("1e400"), [1], {"a": 1}, _Evil(), _EvilStr("09:30"), T, "", object(), dt.datetime.max]


def test_every_guard_is_total():
    import inspect
    guards = [alerts.count, alerts.sha, alerts.day, alerts.hhmm, alerts.et, alerts.record, alerts.tag, alerts.exc_name]
    for g in guards:
        for x in _hostile_values():
            out = g(x)
            assert type(out) is str and PAGE_CHARS.fullmatch(out), (g.__name__, x, out)
    for x in _hostile_values():
        for fmt in (*alerts.RATIO_FORMATS, "s", _Evil()):
            out = alerts.ratio(x, fmt)
            assert type(out) is str and PAGE_CHARS.fullmatch(out), (x, fmt, out)
        for allowed in (("call",), [_Evil()], _Evil(), None):
            out = alerts.word(x, allowed)
            assert type(out) is str
    wrapped = {n for n, f in inspect.getmembers(alerts, inspect.isfunction) if getattr(f, "__wrapped__", None)}
    assert wrapped - {"_locked"} == {"count", "word", "sha", "day", "hhmm", "et", "record", "tag", "exc_name", "ratio"}


def test_et_is_new_york_time_and_the_word_et():
    from zoneinfo import ZoneInfo
    utc = dt.datetime(2026, 12, 9, 17, 6, tzinfo=dt.UTC)
    assert alerts.et(utc) == "12:06 ET" and alerts.et(utc.isoformat()) == "12:06 ET"
    assert alerts.et(dt.datetime(2026, 7, 9, 12, 6, tzinfo=ZoneInfo("Australia/Sydney"))) == "22:06 ET"   # EDT
    assert alerts.et(dt.datetime(2026, 12, 9, 12, 6)) == "? ET"                  # naive: the zone is unknown
    assert alerts.et("2026-12-09T12:06:00") == "? ET" and alerts.et(T) == "? ET" and alerts.et("") == "? ET"


def _clone_page(sid: str, bindings: dict[str, Any]) -> tuple[str, str]:
    found = {s.id: s for s in SITES_FOUND}
    return alert_sites.render(found[alert_sites.norm_id(sid)], bindings)


def test_the_clone_trade_pages_read_as_the_owner_approved():
    """The wording table of 2026-12-09, section 1 (public column): what, count and %, a reason word, HH:MM ET."""
    ny = dt.timezone(dt.timedelta(hours=-5))
    plan = NS(side="call", own_qty=1, filled_at=dt.datetime(2026, 12, 9, 12, 6, tzinfo=ny).isoformat(),
              exit_at=dt.datetime(2026, 12, 9, 12, 41, tzinfo=ny).isoformat(), exit_reason="target", state="closed")
    entry = _clone_page(f"{RO}.entry_page::key | f'Clone entry: {{lots(p.own_qty or 1, p.side)}}'",
                        {"p": plan, "ex": {"premium_stop_pct": 25, "target_pct": 50}})
    assert entry == ("Clone entry: 1 call", "Clone entry: 1 call filled; stop -25%, target +50% on premium; 12:06 ET.")
    exit_ = _clone_page(f"{RO}.exit_page::key | f'Clone exit: {{lots(p.own_qty or 1, p.side)}}' + ('",
                        {"p": plan, "rop": 0.246})
    assert exit_ == ("Clone exit: 1 call +25%", "Clone exit: 1 call closed +25% on premium; reason target; 12:41 ET.")
    plan.exit_reason, plan.side, plan.own_qty = "premium", "put", 2
    assert _clone_page(f"{RO}.exit_page::key | f'Clone exit: {{lots(p.own_qty or 1, p.side)}}' + ('",
                       {"p": plan, "rop": None})[1] == "Clone exit: 2 puts closed; reason stop; 12:41 ET."
    plan.state = "unresolved"
    assert "reason hand" in _clone_page(f"{RO}.exit_page::key | f'Clone exit: {{lots(p.own_qty or 1, p.side)}}' + ('",
                                        {"p": plan, "rop": None})[1]
    assert _clone_page(f"{RO}.entry_page::key | f'Clone entry: {{lots(p.own_qty or 1, p.side)}}'",
                       {"p": plan, "ex": {}})[1] == "Clone entry: 2 puts filled; 12:06 ET."


def test_every_clone_exit_reason_has_a_page_word():
    from wt.live import runner_o
    from wt.ops import private_text
    assert {runner_o.reason(c, "closed") for c in private_text.CLONE_REASONS} <= set(runner_o.REASONS)
    assert runner_o.reason("premium", "unresolved") == "hand" and runner_o.reason(T, "closed") == "other"


def test_numpy_and_decimal_quantities_are_counts():
    import numpy as np
    from decimal import Decimal
    assert alerts.count(np.int64(3)) == "3" and alerts.count(np.float64(4.0)) == "4" and alerts.count(Decimal("5")) == "5"
    assert alerts.count(Decimal("5.5")) == "?" and alerts.count(np.int64(-2)) == "-2" and alerts.count(10**400) == "?"
    assert alerts.ratio(np.float64(1.234), "+.2f") == "+1.23" and alerts.ratio(Decimal("0.5"), "+.0%") == "+50%"
    assert alerts.ratio(10**400, "+.2f") == "?" and alerts.ratio(-(10**400), ".0f") == "?"


def test_a_delayed_page_is_cut_to_the_cap_again(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "_send", lambda msg, topic, server, timeout=5.0: sent.append(msg) or True)
    spool = tmp_path / "spool"
    spool.mkdir()
    old = (alerts._now() - dt.timedelta(hours=1)).isoformat()
    (spool / "0001-x.json").write_text(json.dumps({"id": "x", "at": old, "title": "t", "message": "m" * 1000,
                                                    "priority": 4, "tags": []}))
    assert alerts.Alerts(root=tmp_path, topic="t").flush() == 1
    assert sent[0]["message"].startswith("(delayed: raised ") and len(sent[0]["message"]) == MESSAGE_MAX


def test_a_page_outside_the_allowlist_is_still_sent_and_said_in_the_log(tmp_path, monkeypatch, capsys):
    posted = []

    class Resp:
        status_code = 200

    monkeypatch.setattr(alerts.requests, "post", lambda *a, **k: posted.append(k) or Resp())
    before = alerts.OFF_ALLOWLIST["count"]
    a = alerts.Alerts(root=tmp_path, topic="t")
    assert a.notify("Paper B", "plain words") is True and alerts.OFF_ALLOWLIST["count"] == before
    assert a.notify("Paper B", 'a "quoted" <tag>') is True                       # sent all the same, never dropped
    assert alerts.OFF_ALLOWLIST["count"] == before + 1 and len(posted) == 2
    err = capsys.readouterr().err
    assert "outside the allowlist" in err and "quoted" not in err                  # the text itself is not logged


# Every rewritten page points at where its removed detail is. Each row: (file, function, the page's title, the call
# that writes the detail, which must come earlier, on a branch that also holds the page). The routine's dry-run pages
# are not here: they removed nothing (the scan's reason is a closed set and stays on the page). The session tests
# (test_runner_session.py, test_options_clone_session.py) check the same at run time for the paper B and clone pages.
RECORDS = [
    ("src/wt/live/runner_b.py", "_session.adopt_orphan", "Paper B adopted a position", 'log("adopted_orphan"'),
    ("src/wt/live/runner_b.py", "_session.check_positions", "outside strategy B", 'log("out_of_mandate"'),
    ("src/wt/live/runner_b.py", "_session", "stopped by its stop rule", "log('stop_rule'"),
    ("src/wt/live/runner_b.py", "_session", "no primary lease", "refuse(f'primary lease not held"),
    ("src/wt/live/runner_b.py", "_session", "'Paper B is SHORT'", "log('short_position'"),
    ("src/wt/live/runner_b.py", "_session", "NOT FLAT at the close", "log('END_OF_DAY_NOT_FLAT', qty=qty, plan="),
    ("src/wt/live/runner_b.py", "_session", "SHORT at the close", "log('END_OF_DAY_NOT_FLAT', qty=qty, short=True"),
    ("src/wt/live/runner_s.py", "_start", "refused to start: key pair", "log('refuse_to_start'"),
    ("src/wt/live/runner_s.py", "_start", "a second runner refused to start", "log('refuse_to_start'"),
    ("src/wt/live/runner_s.py", "_session", "no primary lease", "refuse(f'primary lease not held"),
    ("src/wt/live/runner_s.py", "_session", "not a paper account", "log('refuse_to_arm', reason='account not paper'"),
    ("src/wt/live/runner_s.py", "_session", "session close unknown", "log('close_unknown'"),
    ("src/wt/live/runner_s.py", "_session", "stopped by its stop rule", "log('stop_rule'"),
    ("src/wt/live/runner_s.py", "_session.adopt", "adopted a position", "log('adopted_orphan'"),
    ("src/wt/live/runner_s.py", "_session.sweep_positions", "over its hard caps", "log('position_over_caps'"),
    ("src/wt/live/runner_s.py", "_session.sweep_positions", "'Sleeve S is SHORT'", "log('short_position'"),
    ("src/wt/live/runner_s.py", "_session.consider", "clock check failed", "log('clock_skew'"),
    ("src/wt/live/runner_s.py", "_session", "NOT FLAT at the close",
     "log('END_OF_DAY_NOT_FLAT', symbol=pos.symbol, qty=pos.qty, protected=protected)"),
    ("src/wt/live/runner_s.py", "_session", "SHORT at the close",
     "log('END_OF_DAY_NOT_FLAT', symbol=pos.symbol, qty=pos.qty, short=True"),
    ("src/wt/live/runner_s.py", "_session", "could not verify flat", "log('END_OF_DAY_NOT_FLAT', error="),
    ("src/wt/live/runner_o.py", "Runner.give_up_arm", "broker unreachable at arm",
     "pg.say(f'broker unreachable at arm"),
    ("src/wt/live/runner_o.py", "Runner.entry_page", "Clone entry", "self.write('notice'"),
    ("src/wt/live/runner_o.py", "Runner.exit_page", "Clone exit", "self.write('notice'"),
    ("src/wt/live/runner_o.py", "Runner.finish", "a lot was sold by hand", "book(p"),
    ("src/wt/live/runner_o.py", "Runner.exit", "an exit has not filled", "self.oms.note(p, 'exit-failed-paged')"),
    ("src/wt/live/runner_o.py", "Runner.check_feed_fit", "feed unfit", "self.write('feed_unfit'"),
    ("src/wt/ops/jobs.py", "refuse", "refused to run", "log(f'REFUSED"),
    ("src/wt/ops/backup.py", "flag_chain", "title", "flag.write_text("),
    ("src/wt/ops/backup.py", "nightly", "Daily evidence anchor failed", "print(f'anchor: {why}')"),
    ("src/wt/ops/deploy.py", "sync_ml", "ML environment did not sync", "say(f'ML environment did not sync"),
    ("src/wt/ops/deploy.py", "auto.wait", "", "print(f'auto deploy: {target[:12]} waits: {reason}')"),
    ("src/wt/ops/evidence.py", "run", "ALERT_PREFIX + word(e.step", "say(f'evidence {week}: stopped at"),
    ("src/wt/options/live.py", "announce", "a probation rule triggered", "print(f'rule triggered:"),
    ("scripts/forward_test.py", "Context.ensure_pool", "the scan looks thin", "say(f'{d}: the scan looks thin"),
]


def _functions(tree):
    out = {}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                q = f"{prefix}.{child.name}" if prefix else child.name
                if not isinstance(child, ast.ClassDef):
                    out[q] = child
                walk(child, q)
            else:
                walk(child, prefix)
    walk(tree, "")
    return out



_BLOCKS = (ast.If, ast.Try, ast.ExceptHandler, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith,
           ast.FunctionDef, ast.AsyncFunctionDef)


def _block_of(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> list[ast.stmt]:
    """The statement list `node` sits in, nearest first: the body of its if / elif / else / try / except / loop / with
    branch, or of its function."""
    child, up = node, parents.get(node)
    while up is not None:
        if isinstance(up, _BLOCKS):
            for field in ("body", "orelse", "finalbody"):
                stmts = getattr(up, field, None) or []
                if child in stmts:
                    return stmts
        child, up = up, parents.get(up)
    raise AssertionError("no enclosing block")


def record_problem(source: str, func: str, title: str, record: str) -> str | None:
    """Why the page with `title` in `func` is not preceded, on its own branch, by the call `record` (None: it is).
    The write must come earlier and sit in a branch that also holds the page."""
    fn = _functions(ast.parse(source))[func]
    parents = {c: p for p in ast.walk(fn) for c in ast.iter_child_nodes(p)}
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]

    def name(c):
        return c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")
    if title:
        sinks = [c for c in calls if name(c) in {*alert_sites.SINKS, "page"}
                 and alert_sites.norm_id(title) in alert_sites.norm_id(ast.unparse(c))]
    else:
        sinks = [c for c in calls if name(c) == "_stuck"]
    if not sinks:
        return f"no page with {title!r} in {func}"
    want = record.replace('"', "'")
    writes = [c for c in calls if ast.unparse(c).replace('"', "'").startswith(want)]
    if not writes:
        return f"{func} writes no {record!r}"
    for sink in sinks:
        ok = False
        for w in writes:
            block = _block_of(w, parents)
            inside = any(sink is n for st in block for n in ast.walk(st))
            if inside and w.lineno <= sink.lineno:
                ok = True
        if not ok:
            return f"{func}: no {record!r} before the page at line {sink.lineno} on its branch"
    return None


@pytest.mark.parametrize(("rel", "func", "title", "record"), RECORDS, ids=[f"{r[0]}::{r[1]}::{r[2]}" for r in RECORDS])
def test_the_detail_a_page_leaves_out_is_written_before_it(rel, func, title, record):
    assert record_problem((ROOT / rel).read_text(), func, title, record) is None


def test_the_record_check_is_branch_aware():
    """Removing one branch's record must fail the check, even though the other branch writes the same event."""
    src = (ROOT / "src" / "wt" / "live" / "runner_b.py").read_text()
    row = next(r for r in RECORDS if r[2] == "SHORT at the close")
    assert record_problem(src, row[1], row[2], row[3]) is None
    cut = src.replace('log("END_OF_DAY_NOT_FLAT", qty=qty, short=True, cancelled=cancelled)', "pass", 1)
    assert cut != src
    assert record_problem(cut, row[1], row[2], row[3]) is not None
    # the other at-close write (the long one) is on another branch and does not count for this page
    loose = (row[0], row[1], row[2], "log('END_OF_DAY_NOT_FLAT'")
    assert record_problem(cut, loose[1], loose[2], loose[3]) is not None
    toy = ("def f(x, a, log):\n    if x:\n        log('rec')\n    else:\n        a.fire('k', 'T page', 'm')\n")
    assert record_problem(toy, "f", "T page", "log('rec'") is not None
    toy_ok = ("def f(x, a, log):\n    log('rec')\n    if x:\n        a.fire('k', 'T page', 'm')\n")
    assert record_problem(toy_ok, "f", "T page", "log('rec'") is None


def test_say_never_raises(monkeypatch):
    import sys

    class Broken:
        def write(self, *a):
            raise BrokenPipeError(32, "EPIPE")

        def flush(self):
            raise ValueError("closed")
    monkeypatch.setattr(sys, "stdout", Broken())
    monkeypatch.setattr(sys, "stderr", Broken())
    alerts.say("x")
    alerts.say("x", err=True)


def test_no_negative_zero_and_no_digit_strings():
    assert alerts.ratio(-0.0, "+.2f") == "+0.00" and alerts.ratio(-0.001, "+.0%") == "+0%"
    assert alerts.ratio(-0.04, ".0f") == "0" and alerts.ratio(-1.0, "+.2f") == "-1.00"
    assert alerts.count("3") == "?" and alerts.count(" 3") == "?" and alerts.count(3) == "3"
    from wt.ops import deploy
    assert deploy._digits("12") == 12 and deploy._digits(T) is None and deploy._digits(12) is None


TOKENS = ["ghp_" + "A1b2" * 6, "gho_" + "x" * 24, "ghs_" + "y" * 30, "github_pat_" + "11AB_" * 6,
          "https://x-access-token:sekritvalue@github.com/o/r.git", "Authorization: Bearer abc.def.ghi"]


@pytest.mark.parametrize("tok", TOKENS)
def test_redact_takes_every_token_form(tok, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "env-exact-value-123")
    out = alerts.redact(f"fatal: {tok} and env-exact-value-123")
    assert "env-exact-value-123" not in out and "***" in out
    for secret in ("A1b2A1b2", "xxxxxxxx", "yyyyyyyy", "11AB_11AB", "sekritvalue", "abc.def.ghi"):
        assert secret not in out


def test_a_bounded_sender_spools_once_its_time_is_up(tmp_path, monkeypatch):
    """The evidence run's Alerts: a slow ntfy cannot hold it past send_until; what is left waits in the spool."""
    t = {"now": 0.0}
    calls = []

    def slow(msg, topic, server, timeout=5.0):
        calls.append(timeout)
        t["now"] += timeout                   # every send takes its whole timeout
        return False
    monkeypatch.setattr(alerts, "_send", slow)
    a = alerts.Alerts(root=tmp_path, topic="t", send_until=12.0, clock=lambda: t["now"])
    spool = tmp_path / "spool"
    spool.mkdir()
    for i in range(50):                        # a backed-up spool
        (spool / f"{i:04d}-x.json").write_text(json.dumps({"id": str(i), "at": alerts._now().isoformat(),
                                                             "title": "t", "message": "m", "priority": 4}))
    for _ in range(5):
        a.notify("Weekly evidence not published", "Week 2026-W46: the push step failed.")
    assert t["now"] <= 12.0 + 1.0 and all(c <= 5.0 for c in calls)
    assert len(list(spool.glob("*.json"))) == 55                    # nothing lost: spooled for the next job
