"""When a job runs, in words, with no clock.

Kept out of wt.ops.schedule on purpose: that file is one of the deploy gate's owner paths (wt.ops.deploy.OWNER_PATHS,
because the systemd units are rendered from it), so any edit there, even one that changes no unit, stops the
automatic deploy and waits for the owner. A helper that only reads the table lives here instead.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from wt.ops.schedule import Job

_STEP = re.compile(r"/(\d+):\d\d")
_FIXED = re.compile(r"^(?P<days>\S+) (?P<h>\d\d):(?P<m>\d\d):00 America/New_York$")


def cadence(job: Job) -> str:
    """Its New York slot ("Mon-Fri 07:30 New York"), or the rhythm of an interval job read from its systemd calendars.
    Pure and deterministic: the status collector puts the next Sydney fire in front of it, and the Engineering page's
    manifest (scripts/gen_engineering_manifest.py) uses it as is."""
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
