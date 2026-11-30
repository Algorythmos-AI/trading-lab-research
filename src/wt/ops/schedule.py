"""The nightly jobs, defined once.

The launchd agents (`wt.ops.agents`), the systemd units (`wt.ops.units`), the job runner (`wt.ops.jobs`) and the
deploy gate (`wt.ops.window`) all read this table, so a schedule can't drift between them.

Two clocks, one table:
  * launchd (the Mac) fires on the host's local clock, Australia/Sydney: `hour`/`minute`/`weekday`.
  * systemd (the Linux VM) fires in America/New_York directly: `et` is an OnCalendar day-and-time spec, rendered
    with the zone, so neither daylight-saving change ever needs a schedule edit (US clocks change on Sundays;
    no job fires on a weekend).
Session logic never trusts either: every job converts to America/New_York itself and waits in-process for its
real start (the routine for 07:55 ET, paper-s for the open, forward for close + 20 min).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

SYDNEY = ZoneInfo("Australia/Sydney")
NEW_YORK = ZoneInfo("America/New_York")
PY = ".venv/bin/python"
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def et_days(spec: str) -> set[int]:
    """Weekdays (Monday = 0) of an OnCalendar day spec: "Mon..Fri", "Fri" or "Mon,Wed"."""
    out: set[int] = set()
    for part in spec.split(","):
        if ".." in part:
            a, b = (_DAYS.index(x) for x in part.split(".."))
            out.update(range(a, b + 1))
        else:
            out.add(_DAYS.index(part))
    return out


@dataclass(frozen=True)
class Job:
    name: str                     # short name used by `python -m wt.ops.jobs run <name>`
    label: str                    # launchd label
    hour: int                     # local (Sydney) fire time
    minute: int
    command: tuple[str, ...]      # argv after the interpreter
    mode: str                     # MODE for the child process
    log: str                      # logs/<log>_<YYYYMMDD>.log
    weekday: int | None = None    # launchd Weekday (0 or 7 = Sunday ... 6 = Saturday); None = every day
    deadline_min: int | None = None   # hard limit once the job's own work starts (after any wait)
    trading: bool = True          # the deploy gate treats it as part of the trading night
    what: str = ""
    interval_s: int | None = None     # run every N seconds (StartInterval) instead of at a clock time
    preflight: bool = True        # refuse on failed preflight; the dashboard publishes the failures instead
    et: str | None = None         # systemd OnCalendar day/time in America/New_York, e.g. "Mon..Fri 07:30"
    runtime_max_h: float = 6.0    # systemd RuntimeMaxSec: above the job's own deadline plus its in-process wait
    desk: str = "stocks"          # wt.core.desk: whose snapshot, alerts and SLA the job belongs to
    # systemd OnCalendar in UTC for an interval job that must stay on a clock boundary (a 15-minute bar close):
    # OnUnitActiveSec counts from the last start and drifts. interval_s still says how often it runs.
    calendar: str | None = None
    # systemd OnCalendar specs, each with its own zone, for a job with more than one rhythm (the stocks publisher:
    # every 5 minutes in the US session, every 15 otherwise). `interval_s` stays the slowest of them: it is what
    # the cadence check holds the job to at any hour.
    calendars: tuple[str, ...] = ()


    def fires(self, after: dt.datetime, days: int = 8) -> list[dt.datetime]:
        """Local fire times strictly after ``after`` (aware), for the next ``days`` days."""
        start = after.astimezone(SYDNEY)
        out: list[dt.datetime] = []
        if self.interval_s:
            return out                # interval jobs have no clock time (and are never trading jobs)
        for i in range(days + 1):
            d = start.date() + dt.timedelta(days=i)
            if self.weekday is not None and (d.isoweekday() % 7) != self.weekday % 7:
                continue
            t = dt.datetime(d.year, d.month, d.day, self.hour, self.minute, tzinfo=SYDNEY)
            if t > start:
                out.append(t)
        return out

    def fires_et(self, after: dt.datetime, days: int = 8) -> list[dt.datetime]:
        """systemd fire times (America/New_York) strictly after ``after``, for the next ``days`` days."""
        if not self.et:
            return []
        day_spec, hhmm = self.et.split()
        wanted, (h, m) = et_days(day_spec), (int(x) for x in hhmm.split(":"))
        start = after.astimezone(NEW_YORK)
        out: list[dt.datetime] = []
        for i in range(days + 1):
            d = start.date() + dt.timedelta(days=i)
            t = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=NEW_YORK)
            if d.weekday() in wanted and t > start:
                out.append(t)
        return out


JOBS: dict[str, Job] = {j.name: j for j in (
    Job("routine", "com.wt.routine", 21, 30, ("scripts/premarket_routine.py",), "backtest", "routine",
        what="SPEC-0001 pre-market dry run; waits in-process until 07:55 ET", et="Mon..Fri 07:30",
        runtime_max_h=6),
    # The QQQ rule's job (`paper-b`, wt.live.runner_b) left this table on 2026-11-20 (DEC-0069: the rule is retired).
    # Its runner module, journal and virtual account stay as an archive; nothing starts them. A unit still installed
    # for it exits 0 and runs nothing (wt.ops.jobs.RETIRED_JOBS) until `sudo wt-install-units` removes it.
    # Gap Hunter, the stock desk (DEC-0066): its own runner, account, key pair, journal, lock and lease. It arms up
    # to 3 h 15 min before the open, scans from the open and ends at the close; its deadline is close + 45 min.
    # Without APCA_S_KEY_ID / APCA_S_SECRET_KEY on the host the runner refuses to start (exit 1).
    Job("paper-s", "com.wt.paper-s", 22, 30, ("-c", "from wt.live.runner_s import run; run()"), "paper", "paper_s",
        what="Sleeve S paper session (stock desk); scans from the open, flat by the close", et="Mon..Fri 08:30",
        runtime_max_h=10),
    # 05:40 Sydney is before the earliest possible close (06:00 AEST / 16:00 EDT). The runner waits in-process
    # until close + 20 min ET, so SIP data is older than the free plan's 15-minute delay.
    # On systemd it starts at 12:40 ET, before the earliest early close (13:00 + 20 min), and waits.
    Job("forward", "com.wt.forward", 5, 40, ("scripts/forward_test.py",), "backtest", "forward", deadline_min=90,
        what="Nightly forward test of the frozen candidates, 20 min after the close", et="Mon..Fri 12:40",
        runtime_max_h=6),
    Job("weekly", "com.wt.weekly", 11, 0, ("scripts/weekly_scorecard.py",), "backtest", "scorecard", weekday=6,
        deadline_min=30, what="Weekly scorecard after Friday's forward test (waits for the forward lock)",
        et="Fri 20:00", runtime_max_h=4),
    Job("dashboard", "com.wt.dashboard", 0, 0, ("-m", "wt.ops.publish"), "backtest", "dashboard", deadline_min=6,
        trading=False, interval_s=900, preflight=False,
        # Minute 3, not 0: the routine writes each stage file at about :02.
        calendars=("Mon..Fri 07..17:03/5:00 America/New_York", "*:03/15:00 UTC"),
        what="Collect status, sanitize, publish to the dashboard: every 5 minutes in the US session, every 15 otherwise",
        runtime_max_h=0.25),
    # The options clone (DEC-0030): one same-day call or put at a time, in a paper account. Starts 09:00 ET, arms at
    # 09:25, trades 10:00 to 14:30, is flat by 15:10 and ends after the close. A trading job: the deploy gate holds.
    Job("paper-o", "com.wt.paper-o", 0, 0, ("-m", "wt.live.runner_o"), "paper", "paper_o", et="Mon..Fri 09:00",
        desk="options", what="Options clone paper session; arms 09:25 ET, flat by 15:10, ends after the close",
        runtime_max_h=8),
    # The Options desk's paper positions (wt.options.live): read only, from the second paper account. A minute
    # after the stocks publisher on both rhythms. Without that account's keys it does nothing and exits 0.
    Job("options-live", "com.wt.options-live", 0, 0, ("-m", "wt.options.live"), "backtest", "options_live",
        deadline_min=4, trading=False, interval_s=900, preflight=False,
        calendars=("Mon..Fri 09..16:04/5:00 America/New_York", "*:04/15:00 UTC"),
        what="Publish the options paper account's open positions, read only: every 5 minutes in the US session, every 15 otherwise",
        runtime_max_h=0.2),
    # Gap Hunter's own document (DEC-0078, wt.ops.gap_live): its `gap_hunter` block on its own, every minute from
    # 08:30 to 16:15 New York, and on the 15-minute rhythm at any hour so the cadence check holds. The job itself
    # sends on a minute only up to the day's close + 15 (13:15 on a half day). Second 30: clear of the publishers'
    # minute starts. Read only; sends nothing until the site says it takes the document.
    Job("gap-hunter-publish", "com.wt.gap-hunter-publish", 0, 0, ("-m", "wt.ops.gap_live"), "backtest",
        "gap_hunter_publish", deadline_min=2, trading=False, interval_s=900, preflight=False,
        calendars=("Mon..Fri 08:30/1:30 America/New_York", "Mon..Fri 09..15:00/1:30 America/New_York",
                   "Mon..Fri 16:00..15:30 America/New_York", "*:05/15:30 UTC"),
        what="Publish Gap Hunter's live state: every minute in the US session, every 15 otherwise",
        runtime_max_h=0.1),
    # ADR 0007: twice an hour the host says, at most once a day, when a deploy would be accepted. It deploys
    # nothing. Minutes 20 and 50: clear of both publishers.
    Job("deploy-notify", "com.wt.deploy-notify", 0, 0, ("-m", "wt.ops.deploy", "ready"), "backtest", "deploy_notify",
        deadline_min=5, trading=False, interval_s=1800, preflight=False, calendars=("*:20/30:00 UTC",),
        what="Tell the owner when a deploy is ready (main ahead, green, gate open); it never deploys",
        runtime_max_h=0.2),
    # ADR 0008: once an hour the host deploys the tip of main itself, when a deploy typed by the owner would be
    # accepted: gate open and staying open, main green and settled, nothing in the release that needs sudo. It
    # runs the same transaction as `wt-deploy deploy` and pages on every deploy. Minute 35: clear of both
    # publishers and the notice. Inside a run no switch starts later than 25 minutes in, so the
    # 50-minute deadline is never reached in the middle of one; systemd's limit also covers the wait for a deploy.
    Job("deploy-auto", "com.wt.deploy-auto", 0, 0, ("-m", "wt.ops.deploy", "auto"), "backtest", "deploy_auto",
        deadline_min=50, trading=False, interval_s=3600, preflight=False, calendars=("*:35:00 UTC",),
        what="Deploy the tip of main when the owner's own deploy would be accepted; dry without var/deploy/AUTO_ON",
        runtime_max_h=1.75),
    # The pipeline check: the radar, the options edition and its focus names verified against the tape and the option
    # listings. 08:55 New York: after the 08:50 focus refresh, before the clone arms at 09:25. 18:30: after the
    # evening edition (21:52 UTC). Reads only; pages on a failed check.
    Job("pipeline-check", "com.wt.pipeline-check", 0, 0, ("-m", "wt.options.pipeline_check"), "backtest",
        "pipeline_check", deadline_min=10, trading=False, interval_s=43200, preflight=False, desk="options",
        calendars=("Mon..Fri 08:55:00 America/New_York", "Mon..Fri 18:30:00 America/New_York"),
        what="Verify the radar, the options edition and its focus names against the tape: before the open and after the evening edition",
        runtime_max_h=0.3),
    # The options clone's nightly review (DEC-0030): the day per name and each setup's figures so far. Reads only.
    Job("options-review", "com.wt.options-review", 0, 0, ("scripts/options_clone_review.py",), "backtest",
        "options_review", deadline_min=10, trading=False, et="Mon..Fri 16:30", desk="options", preflight=False,
        what="Options clone nightly review: the day per name, each setup's figures and verdict so far",
        runtime_max_h=0.5),
    # EXP-0037 (DEC-0054): each evening, fetch and hash the inputs of the session that closed; the evening its list
    # closes, run the one replay. Research only: it places no order and reads no account.
    Job("exp0037", "com.wt.exp0037", 0, 0, ("scripts/exp0037_replay.py", "nightly"), "backtest", "exp0037",
        deadline_min=45, trading=False, et="Mon..Fri 17:15", desk="options", preflight=False,
        what="EXP-0037: fetch and hash the session's replay inputs; run the one replay when its list closes",
        runtime_max_h=1.0),
    # Radar → Options selection, the shadow (DEC-0070, PROPOSED): S's Radar edition through the fail-closed gate into
    # Stage 1 (wt.options.select, unchanged). 06:45 New York, after the Radar's build; it reads the Radar until 07:45
    # while the edition is missing or stale, then runs once and writes var/options-select/<S>/. It publishes nothing,
    # places no order and reads no account. The deadline (from the child's start) ends it by 08:35, before 08:40.
    Job("options-select", "com.wt.options-select", 0, 0, ("-m", "wt.options.radar_select", "job"), "backtest",
        "options_select", deadline_min=110, trading=False, et="Mon..Fri 06:45", desk="options", preflight=False,
        what="Radar to Options selection (shadow): the Radar's candidates through the gate into Stage 1; publishes nothing",
        runtime_max_h=2.5),
    # The options lab's tape (DEC-0060): the focus names' OPRA option quotes and SIP stock quotes, 09:30 to the close,
    # then the day's prints, open interest and the upload. Research only: no order, no account, no trading code
    # (tests/unit/test_lab_boundary.py). Starts 09:15, waits in-process for the 09:25 focus list; done by close + 110.
    # Not a trading job; it restarts on a failure and resumes from its own state (wt.ops.units RESTART_JOBS).
    Job("lab-tape", "com.wt.lab-tape", 0, 0, ("-m", "wt.lab.recorder"), "backtest", "lab_tape", deadline_min=530,
        trading=False, et="Mon..Fri 09:15", desk="options", preflight=False,
        what="Options lab tape: the focus names' option and stock quotes to the close, then prints and the upload",
        runtime_max_h=9.0),
    # The lab's weekly archive check: re-download random archived parts and compare their sha256. Reads only.
    Job("lab-archive-check", "com.wt.lab-archive-check", 0, 0, ("-m", "wt.lab.archive", "check"), "backtest",
        "lab_archive_check", deadline_min=20, trading=False, et="Sat 11:00", desk="options", preflight=False,
        what="Options lab: re-download random archived tape parts and compare their sha256",
        runtime_max_h=0.5),
    # The Calendar page's release dates (wt.ops.econ_calendar): FRED, the Fed, BLS and BEA, read once a week after
    # the weekly scorecard. Display only; it never touches the calendar the runners trade around.
    Job("econ-calendar", "com.wt.econ-calendar", 12, 30, ("-m", "wt.ops.econ_calendar"), "backtest", "econ_calendar",
        weekday=6, deadline_min=10, trading=False, et="Fri 21:30", preflight=False,
        what="Read the economic release calendar (FRED, Fed, BLS, BEA) for the Calendar page and publish it",
        runtime_max_h=0.5),
    # The news archive (DEC-0003 amendment of 2026-11-26, DEC-0081): every weekday evening, the finished New York days
    # of Alpaca's fiscal.ai news that have no done marker (up to 30 back, so a weekend or a missed night is filled),
    # committed and pushed to the PRIVATE archive repository. 20:45 New York: well after the close, clear of the
    # evening jobs. Market data only; no order, no account. Without NEWS_ARCHIVE_TOKEN and a clone it does nothing.
    Job("news-archive", "com.wt.news-archive", 12, 45, ("scripts/news_archive.py", "--catch-up", "30", "--publish"),
        "backtest", "news_archive", deadline_min=60, trading=False, et="Mon..Fri 20:45", preflight=False,
        what="Archive the finished days of Alpaca's news items and push them to the private archive repository",
        runtime_max_h=1.5),
)}
TRADING_JOBS = [j.name for j in JOBS.values() if j.trading]

_STEP = re.compile(r"/(\d+):\d\d")
_FIXED = re.compile(r"^(?P<days>\S+) (?P<h>\d\d):(?P<m>\d\d):00 America/New_York$")


def cadence(job: Job) -> str:
    """When a job runs, in words, with no clock: its New York slot ("Mon-Fri 07:30 New York"), or the rhythm of an
    interval job read from its systemd calendars. Pure and deterministic: the status collector puts the next Sydney
    fire in front of it, and the Engineering page's manifest (scripts/gen_engineering_manifest.py) uses it as is."""
    def days(spec: str) -> str:
        return spec.replace("..", "-")

    if job.et:
        spec, hm = job.et.split()
        return f"{days(spec)} {hm} New York"
    cals = list(job.calendars) or ([job.calendar] if job.calendar else [])
    fixed = [m for c in cals if (m := _FIXED.match(c))]
    if fixed and len(fixed) == len(cals):
        times = " and ".join(f"{m['h']}:{m['m']}" for m in fixed)
        return f"{days(fixed[0]['days'])} {times} New York"
    steps = sorted({int(m) for c in cals for m in _STEP.findall(c)})
    if len(steps) >= 2:
        return f"every {steps[0]} min in the US session, {steps[-1]} otherwise"
    if len(steps) == 1:
        return f"every {steps[0]} min"
    if job.interval_s:
        n = job.interval_s // 60
        return "hourly" if n == 60 else f"every {n} min"
    return "on demand"
