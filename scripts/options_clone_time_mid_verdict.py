"""EXP-0055's report, written once (DEC-0079 point 9; wt.options.time_mid_verdict).

    python scripts/options_clone_time_mid_verdict.py --state <var/options> \
        [--out research/experiments/EXP-0055-options-clone-time-stop-mid] [--today YYYY-MM-DD]

When the trial has reached its count (30 units and 20 sessions with a unit) or its close date (2027-06-30), writes
`<out>/report.md` and `result.json`, and never writes over a report that exists. Before then it prints counts only,
never a mean, a difference or a return.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wt.options import time_mid_verdict as tv  # noqa: E402

OUT = ROOT / "research" / "experiments" / "EXP-0055-options-clone-time-stop-mid"


def jsonl(paths: list[Path]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in paths:
        try:
            lines = p.read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", type=Path, required=True, help="the clone's state folder (shadow/)")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--today", default=dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat(),
                    help="the New York date the close date is measured against")
    a = ap.parse_args(argv)
    report = a.out / "report.md"
    if report.exists():
        print(f"{tv.TRIAL}: report exists, not written again")
        return 0
    res = tv.decide(jsonl(sorted((a.state / "shadow").glob("*.jsonl"))), a.today)
    if res["status"] == "pending":
        shown = {k: v for k, v in res.items() if k in tv.counts([])}
        print(f"{tv.TRIAL}: pending, counts only: {shown}")
        return 0
    report.parent.mkdir(parents=True, exist_ok=True)
    (report.parent / "result.json").write_text(json.dumps(res, indent=1))
    report.write_text(tv.render(res))
    print(f"{tv.TRIAL}: wrote {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
