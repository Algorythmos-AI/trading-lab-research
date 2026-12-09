"""The healthchecks.io table in docs/runbooks/dead-man-switches.md must match what the jobs actually do.

For every job that pings its own check (`wt.ops.jobs.HC_JOBS`), on a normal session, an early close and a weekday
with no session:
  * the check's cron tick comes no later than the job's start;
  * tick + grace reaches past the job's latest possible ping (a deploy wait, the job's own in-process wait, its
    deadline, the kill grace and the ping timeout), so a normal day never pages;
  * grace alone covers start -> latest ping, because a job that sends `/start` is held to "success within grace of
    the start" (healthchecks.io, "Measuring script run time").
The table's other rows are pinged outside the job runner and are listed below with the reason they are not derived.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import pytest

from wt.ops import jobs
from wt.ops.schedule import JOBS, NEW_YORK, et_days
from wt.ops.window import Session

ROOT = Path(__file__).resolve().parents[2]
BOOK = ROOT / "docs" / "runbooks" / "dead-man-switches.md"
PING_TIMEOUT_S = 5
# pinged outside wt.ops.jobs, so not derived from the job table: each says why
OTHER_ROWS = {
    "wt-paper-o-armed": "runner_o pings it once armed (ARM_AT 09:25, retries until 2 min before the first entry)",
    "wt-backup": "wt-backup.timer (deploy/oci/systemd), daily 19:30, RuntimeMaxSec 2 h",
    "wt-restore-test": "wt-restore-test.timer (deploy/oci/systemd), Sat 12:00, RuntimeMaxSec 2 h",
}
MONDAY, FRIDAY = dt.date(2026, 12, 7), dt.date(2026, 12, 11)


def rows() -> dict[str, tuple[str, dt.timedelta]]:
    """slug -> (cron, grace) from the runbook's table."""
    out = {}
    for line in BOOK.read_text().splitlines():
        m = re.match(r"\|\s*`(wt-[a-z0-9-]+)`\s*\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|", line)
        if m:
            out[m.group(1)] = (m.group(2), grace(m.group(3)))
    return out


def grace(text: str) -> dt.timedelta:
    h = re.search(r"(\d+)\s*h", text)
    m = re.search(r"(\d+)\s*min", text)
    assert h or m, f"unreadable grace {text!r}"
    return dt.timedelta(hours=int(h.group(1)) if h else 0, minutes=int(m.group(1)) if m else 0)


def ticks(cron: str, day: dt.date) -> list[dt.datetime]:
    """The ticks of a `M H[,H...] * * D` cron on one day (America/New_York); [] when the day is not in it."""
    minute, hours, dom, month, dow = cron.split()
    assert (dom, month) == ("*", "*"), f"only weekly crons are modelled: {cron!r}"
    days: set[int] = set()
    for part in dow.split(","):
        a, _, b = part.partition("-")
        days.update(range(int(a), int(b or a) + 1))
    if (day.isoweekday() % 7) not in days:         # cron: 0 = Sunday ... 5 = Friday
        return []
    return [dt.datetime.combine(day, dt.time(int(h), int(minute)), NEW_YORK) for h in hours.split(",")]


def starts(name: str, day: dt.date) -> list[dt.datetime]:
    """When the systemd timer starts the job on `day` (America/New_York)."""
    job = JOBS[name]
    specs = [job.et] if job.et else [c for c in job.calendars if c.endswith("America/New_York")]
    out = []
    for spec in specs:
        days, time = spec.split()[:2]
        if day.weekday() in et_days(days):
            hh, mm = time.split(":")[:2]
            out.append(dt.datetime.combine(day, dt.time(int(hh), int(mm)), NEW_YORK))
    return out


def sessions(day: dt.date, kind: str) -> dict[dt.date, Session]:
    if kind == "none":
        return {}
    close = dt.time(13, 0) if kind == "early" else dt.time(16, 0)
    return {day: Session(day, dt.datetime.combine(day, dt.time(9, 30), NEW_YORK),
                         dt.datetime.combine(day, close, NEW_YORK))}


def latest_ping(name: str, start: dt.datetime, s: dict[dt.date, Session]) -> dt.datetime:
    """The latest the job can ping its check after a timer start at `start` (worst case of every wait)."""
    job = JOBS[name]
    work = start + dt.timedelta(seconds=jobs.DEPLOY_WAIT_S)          # waits out a deploy switching the checkout
    if name == "forward" and (until := jobs.forward_wait_until(work, s)) is not None:
        work = max(work, until)
    if name == "weekly":
        work += dt.timedelta(seconds=jobs.WEEKLY_WAIT_S)
    deadline = jobs.deadline_for(job, work, s)
    assert deadline is not None, f"{name} has no deadline, so its check cannot be bounded"
    return max(deadline, work) + dt.timedelta(seconds=jobs.KILL_GRACE_S + PING_TIMEOUT_S)


def test_every_job_check_is_in_the_table() -> None:
    table = rows()
    missing = sorted(jobs.hc_slug(JOBS[n]) for n in jobs.HC_JOBS if jobs.hc_slug(JOBS[n]) not in table)
    assert not missing, f"no runbook row for {missing}"
    assert set(OTHER_ROWS) <= set(table)


@pytest.mark.parametrize("name", sorted(jobs.HC_JOBS))
@pytest.mark.parametrize("kind", ["normal", "early", "none"])
def test_check_never_pages_on_a_normal_run(name: str, kind: str) -> None:
    cron, g = rows()[jobs.hc_slug(JOBS[name])]
    day = FRIDAY if JOBS[name].et and JOBS[name].et.startswith("Fri") else MONDAY
    tks = ticks(cron, day)
    assert tks, f"{name}: the cron {cron!r} does not tick on a day the job runs"
    for start in starts(name, day):
        before = [t for t in tks if t <= start]
        assert before, f"{name}: no tick at or before the {start:%H:%M} start (cron {cron!r})"
        tick = max(before)
        last = latest_ping(name, start, sessions(day, kind))
        assert tick + g >= last, (f"{name} ({kind}): the check alarms at {tick + g:%H:%M} but the job can ping as late "
                                  f"as {last:%H:%M:%S} ET")
        assert g >= last - start, (f"{name} ({kind}): grace {g} is shorter than start-to-ping {last - start}; with "
                                   f"/start the check would page a run that is still inside its deadline")


def test_the_routine_check_outlasts_its_1131_step() -> None:
    """2026-12-08: cron 0 5 with 5 h alarmed at 10:00 while the routine pings at about 11:31 (it waits for 11:31)."""
    cron, g = rows()["wt-routine"]
    start = starts("routine", MONDAY)[0]
    assert max(t for t in ticks(cron, MONDAY) if t <= start) + g > dt.datetime.combine(MONDAY, dt.time(11, 32),
                                                                                       NEW_YORK)
