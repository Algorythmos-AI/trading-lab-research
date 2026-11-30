#!/usr/bin/env python3
"""The Engineering page's manifest: what the lab runs, built from the files that define it.

Writes dashboard/src/lib/engineering.gen.json (and its schema, engineering.schema.json, from which `pnpm gen:types`
makes engineering.types.ts). `make schema` runs it and CI fails when the committed file differs, so the page cannot
fall behind the code. Its sources:

    host jobs        wt.ops.schedule.JOBS (and the retired and archived jobs in wt.ops.jobs)
    static units     deploy/oci/systemd/*.service, *.timer
    cloud routines   config/cloud_routines.yaml
    CI               .github/workflows/*.yml, wt.ops.ci.DEFAULT_REQUIRED
    decisions        docs/adr/README.md (the ADR index)
    runbooks         docs/runbooks/README.md (the runbook index)
    desks            dashboard/src/lib/desks.json
    site crons       dashboard/vercel.json
    order guards     src/wt/risk/pretrade.py (the names its checks are added under; read with ast, never imported)

Deterministic: no clock, no commit, sorted where the source has no order, so the same tree gives the same bytes.
It reads nothing under research/ or knowledge/ (restricted; a test holds INPUTS to that) and writes only names,
schedules, ids and statuses.

    python scripts/gen_engineering_manifest.py            # write
    python scripts/gen_engineering_manifest.py --check    # exit 1 when the committed files differ
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "dashboard/src/lib/engineering.gen.json"
SCHEMA_OUT = ROOT / "dashboard/src/lib/engineering.schema.json"
VERSION = 1

# Every file or folder the manifest is read from, relative to the repository root.
INPUTS = (
    "src/wt/ops/schedule.py",
    "src/wt/ops/jobs.py",
    "src/wt/ops/ci.py",
    "src/wt/risk/pretrade.py",
    "deploy/oci/systemd",
    "config/cloud_routines.yaml",
    ".github/workflows",
    "docs/adr/README.md",
    "docs/runbooks/README.md",
    "dashboard/src/lib/desks.json",
    "dashboard/vercel.json",
)
FORBIDDEN = ("research/", "knowledge/")

ROUTINE_KEYS = {"id", "name", "source", "zone", "days", "times", "writes", "kind", "feed", "reads", "status", "verified"}
ROUTINE_REQUIRED = ROUTINE_KEYS - {"kind", "feed"}
ROUTINE_SOURCES = {"routine", "sender"}
ROUTINE_STATUS = {"active", "unknown", "paused", "retired"}
ROUTINE_ZONES = {"America/New_York", "UTC"}
DAYS_RE = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)(\.\.(Mon|Tue|Wed|Thu|Fri|Sat|Sun))?(,(Mon|Tue|Wed|Thu|Fri|Sat|Sun))*$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def _path(rel: str) -> Path:
    if rel.startswith(FORBIDDEN):
        raise ValueError(f"the manifest never reads restricted paths: {rel}")
    return ROOT / rel


def _plain(cell: str) -> str:
    """A markdown table cell as plain text: links to their text, code spans unquoted, spaces squeezed."""
    return re.sub(r"\s+", " ", LINK_RE.sub(r"\1", cell).replace("`", "")).strip()


def _is_rule(line: str) -> bool:
    return line.startswith("|") and set(line.replace("|", "").strip()) <= set("-: ")


def _body_row(lines: list[str], i: int) -> list[str] | None:
    """The cells of line ``i`` when it is a body row of a markdown table; None for prose, a header or the |---| rule."""
    line = lines[i]
    if not line.startswith("|") or _is_rule(line):
        return None
    if i + 1 < len(lines) and _is_rule(lines[i + 1]):
        return None                                    # a header row: the rule follows it
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _rows(lines: list[str]) -> list[list[str]]:
    """The body rows of the markdown tables in ``lines``."""
    return [cells for i in range(len(lines)) if (cells := _body_row(lines, i)) is not None]


# ---- the sources ----------------------------------------------------------------------------------------------------

def host_jobs() -> list[dict[str, Any]]:
    from wt.ops.cadence_words import cadence
    from wt.ops.jobs import ARCHIVED_JOBS, GONE_JOBS, RETIRED_JOBS
    from wt.ops.schedule import JOBS

    rows: list[dict[str, Any]] = []
    for j in JOBS.values():                            # the table's own order
        rows.append({
            "name": j.name,
            "unit": f"wt-{j.name}",
            "desk": j.desk,
            "trading": j.trading,
            "what": j.what,
            "cadence": cadence(j),
            "et": j.et,
            "calendars": list(j.calendars) or ([j.calendar] if j.calendar else []),
            "deadline_min": j.deadline_min,
            "status": "active",
            "record": None,
        })
    for name in sorted(RETIRED_JOBS | ARCHIVED_JOBS):
        rows.append({
            "name": name, "unit": f"wt-{name}", "desk": "crypto" if name in RETIRED_JOBS else "stocks",
            "trading": False, "what": "", "cadence": "never: the unit exits 0 and runs nothing", "et": None,
            "calendars": [], "deadline_min": None,
            "status": "archived" if name in ARCHIVED_JOBS else "retired", "record": GONE_JOBS[name],
        })
    return rows


def _unit_fields(text: str) -> dict[str, list[str]]:
    """Key=value lines of a systemd unit, keeping repeats (two OnCalendar= lines are two schedules)."""
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out.setdefault(k.strip(), []).append(v.strip())
    return out


def static_units() -> list[dict[str, Any]]:
    folder = _path("deploy/oci/systemd")
    services = sorted(p for p in folder.glob("*.service"))
    rows: list[dict[str, Any]] = []
    for svc in services:
        f = _unit_fields(svc.read_text())
        timer = folder / (svc.stem + ".timer")
        t = _unit_fields(timer.read_text()) if timer.exists() else {}
        rows.append({
            "unit": svc.stem,
            "description": f.get("Description", [""])[0].removeprefix("Trading Lab: "),
            "user": f.get("User", [None])[0],
            "on_calendar": t.get("OnCalendar", []),
            "on_boot": "OnBootSec" in t or svc.stem == "wt-boot-reconcile",
            "on_success": f.get("OnSuccess", [None])[0],
            "timer": timer.exists(),
        })
    return rows


def load_routines(path: Path | None = None) -> list[dict[str, Any]]:
    """config/cloud_routines.yaml, checked strictly: any unknown key, bad zone, day, time or duplicate id is an error."""
    p = path or _path("config/cloud_routines.yaml")
    doc = yaml.safe_load(p.read_text())
    if not isinstance(doc, dict) or set(doc) != {"routines"} or not isinstance(doc["routines"], list):
        raise ValueError(f"{p.name}: the file holds exactly one key, routines: a list")
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for i, r in enumerate(doc["routines"]):
        where = f"{p.name} row {i + 1}"
        if not isinstance(r, dict):
            raise ValueError(f"{where}: not a mapping")
        if extra := set(r) - ROUTINE_KEYS:
            raise ValueError(f"{where}: unknown keys {sorted(extra)}")
        if missing := ROUTINE_REQUIRED - set(r):
            raise ValueError(f"{where}: missing keys {sorted(missing)}")
        if not isinstance(r["id"], str) or not ID_RE.match(r["id"]) or r["id"] in seen:
            raise ValueError(f"{where}: id must be unique kebab case")
        seen.add(r["id"])
        if r["source"] not in ROUTINE_SOURCES:
            raise ValueError(f"{where}: source must be one of {sorted(ROUTINE_SOURCES)}")
        if r["status"] not in ROUTINE_STATUS:
            raise ValueError(f"{where}: status must be one of {sorted(ROUTINE_STATUS)}")
        if r["zone"] not in ROUTINE_ZONES:
            raise ValueError(f"{where}: zone must be one of {sorted(ROUTINE_ZONES)}")
        ZoneInfo(r["zone"])
        if not isinstance(r["days"], str) or not DAYS_RE.match(r["days"]):
            raise ValueError(f"{where}: days must be like Mon..Fri or Sat")
        if not isinstance(r["times"], list) or not all(isinstance(t, str) and HHMM_RE.match(t) for t in r["times"]):
            raise ValueError(f"{where}: times must be a list of HH:MM")
        if r["times"] != sorted(set(r["times"])):
            raise ValueError(f"{where}: times must be sorted and unique")
        if not isinstance(r["reads"], list) or not all(isinstance(x, str) and x for x in r["reads"]):
            raise ValueError(f"{where}: reads must be a list of words")
        if not isinstance(r["verified"], bool):
            raise ValueError(f"{where}: verified must be true or false")
        for k in ("name", "writes"):
            if not isinstance(r[k], str) or not r[k].strip():
                raise ValueError(f"{where}: {k} must be text")
        for k in ("kind", "feed"):
            if k in r and (not isinstance(r[k], str) or not r[k]):
                raise ValueError(f"{where}: {k} must be text when given")
        rows.append({k: r.get(k) for k in sorted(ROUTINE_KEYS)})
    return rows


def workflows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for p in sorted(_path(".github/workflows").glob("*.yml")):
        doc = yaml.safe_load(p.read_text()) or {}
        on = doc.get("on", doc.get(True, {}))          # PyYAML reads the bare key `on` as True
        triggers = sorted(on) if isinstance(on, dict) else ([on] if isinstance(on, str) else sorted(on or []))
        rows.append({
            "file": p.name,
            "name": str(doc.get("name") or p.stem),
            "jobs": sorted((doc.get("jobs") or {}).keys()),
            "triggers": [str(t) for t in triggers],
        })
    return rows


def required_checks() -> list[str]:
    from wt.ops.ci import DEFAULT_REQUIRED
    return list(DEFAULT_REQUIRED)


def adrs() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for cells in _rows(_path("docs/adr/README.md").read_text().splitlines()):
        if len(cells) != 4:
            continue
        num, decision, status, now = cells
        m = LINK_RE.search(num)
        rows.append({
            "id": _plain(num),
            "file": m.group(2) if m else None,
            "title": _plain(decision),
            "status": _plain(status),
            "now": _plain(now),
        })
    if not rows:
        raise ValueError("docs/adr/README.md: no ADR rows found")
    return rows


def runbooks() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    group = ""
    lines = _path("docs/runbooks/README.md").read_text().splitlines()
    for i, line in enumerate(lines):
        if line.startswith("## "):
            group = line[3:].strip()
            continue
        cells = _body_row(lines, i) if group else None
        m = LINK_RE.search(cells[0]) if cells else None
        if cells is None or m is None or len(cells) < 2:
            continue
        rows.append({"group": group, "title": m.group(1), "file": m.group(2), "when": _plain(cells[1])})
    if not rows:
        raise ValueError("docs/runbooks/README.md: no runbook rows found")
    files = [r["file"] for r in rows]
    if len(files) != len(set(files)):
        raise ValueError("docs/runbooks/README.md: a runbook is listed twice")
    return rows


def desks() -> dict[str, Any]:
    doc = json.loads(_path("dashboard/src/lib/desks.json").read_text())
    return {k: doc[k] for k in sorted(doc)}


def site_crons() -> list[dict[str, str]]:
    doc = json.loads(_path("dashboard/vercel.json").read_text())
    return [{"path": c["path"], "schedule": c["schedule"]} for c in doc.get("crons", [])]


def order_guards() -> list[dict[str, Any]]:
    """The pre-trade checks, by the names src/wt/risk/pretrade.py adds them under, in the order it adds them. Read
    with ast: the trading code is never imported or changed here. ``blocking`` is the third argument of add(...);
    ``entry_only`` says the call sits under ``if not protective:`` (a protective order skips it)."""
    tree = ast.parse(_path("src/wt/risk/pretrade.py").read_text())
    found: dict[str, dict[str, Any]] = {}

    def is_not_protective(test: ast.expr) -> bool:
        return (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Name)
                and test.operand.id == "protective")

    def visit(node: ast.AST, entry_only: bool) -> None:
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "add"
                and len(node.args) >= 3 and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str) and isinstance(node.args[2], ast.Constant)):
            found.setdefault(node.args[0].value, {"name": node.args[0].value, "blocking": bool(node.args[2].value),
                                                  "entry_only": entry_only, "line": node.lineno})
        if isinstance(node, ast.If) and is_not_protective(node.test):
            for child in node.body:
                visit(child, True)
            for child in node.orelse:
                visit(child, entry_only)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, entry_only)

    visit(tree, False)
    if not found:
        raise ValueError("src/wt/risk/pretrade.py: no add(...) checks found")
    return [{k: g[k] for k in ("name", "blocking", "entry_only")} for g in sorted(found.values(), key=lambda g: g["line"])]


def build() -> dict[str, Any]:
    return {
        "version": VERSION,
        "jobs": host_jobs(),
        "units": static_units(),
        "routines": load_routines(),
        "workflows": workflows(),
        "required_checks": required_checks(),
        "adrs": adrs(),
        "runbooks": runbooks(),
        "desks": desks(),
        "site_crons": site_crons(),
        "guards": order_guards(),
    }


# ---- the schema (for the generated TS types) ------------------------------------------------------------------------

_S = {"type": "string"}
_SN = {"type": ["string", "null"]}
_B = {"type": "boolean"}
_SA = {"type": "array", "items": _S}


def _obj(props: dict[str, Any], title: str | None = None) -> dict[str, Any]:
    o: dict[str, Any] = {"type": "object", "additionalProperties": False, "required": sorted(props),
                         "properties": props}
    if title:
        o["title"] = title
    return o


def to_schema() -> dict[str, Any]:
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "$comment": "Generated by scripts/gen_engineering_manifest.py; do not edit.",
        **_obj({
            "version": {"type": "integer", "const": VERSION},
            "jobs": {"type": "array", "items": _obj({
                "name": _S, "unit": _S, "desk": _S, "trading": _B, "what": _S, "cadence": _S, "et": _SN,
                "calendars": _SA, "deadline_min": {"type": ["integer", "null"]},
                "status": {"type": "string", "enum": ["active", "retired", "archived"]}, "record": _SN,
            }, "EngineeringJob")},
            "units": {"type": "array", "items": _obj({
                "unit": _S, "description": _S, "user": _SN, "on_calendar": _SA, "on_boot": _B, "on_success": _SN,
                "timer": _B,
            }, "EngineeringUnit")},
            "routines": {"type": "array", "items": _obj({
                "id": _S, "name": _S, "source": {"type": "string", "enum": sorted(ROUTINE_SOURCES)},
                "zone": {"type": "string", "enum": sorted(ROUTINE_ZONES)}, "days": _S, "times": _SA, "writes": _S,
                "kind": _SN, "feed": _SN, "reads": _SA, "status": {"type": "string", "enum": sorted(ROUTINE_STATUS)},
                "verified": _B,
            }, "EngineeringRoutine")},
            "workflows": {"type": "array", "items": _obj({"file": _S, "name": _S, "jobs": _SA, "triggers": _SA},
                                                          "EngineeringWorkflow")},
            "required_checks": _SA,
            "adrs": {"type": "array", "items": _obj({"id": _S, "file": _SN, "title": _S, "status": _S, "now": _S},
                                                     "EngineeringAdr")},
            "runbooks": {"type": "array", "items": _obj({"group": _S, "title": _S, "file": _S, "when": _S},
                                                         "EngineeringRunbook")},
            "desks": {"type": "object", "additionalProperties": _obj({"state": _S, "since": _S, "record": _S},
                                                                      "EngineeringDesk")},
            "site_crons": {"type": "array", "items": _obj({"path": _S, "schedule": _S}, "EngineeringCron")},
            "guards": {"type": "array", "items": _obj({"name": _S, "blocking": _B, "entry_only": _B},
                                                       "EngineeringGuard")},
        }, "EngineeringManifest"),
    }


def render(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when the committed files differ from a fresh build")
    args = ap.parse_args(argv)
    want = {OUT: render(build()), SCHEMA_OUT: render(to_schema())}
    if args.check:
        stale = [p for p, text in want.items() if not p.exists() or p.read_text() != text]
        for p in stale:
            print(f"{p.relative_to(ROOT)} is out of date: run make schema", file=sys.stderr)
        return 1 if stale else 0
    for p, text in want.items():
        p.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
