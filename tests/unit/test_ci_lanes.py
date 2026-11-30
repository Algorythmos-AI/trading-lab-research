"""The CI lanes the Engineering page shows (wt.ops.status.CI_LANES, ci_lanes): one newest run per workflow and
branch, a failed read kept to its own lane, running kept apart from a result, and published under its own top-level
`ci` key so the frozen `platform` types never move."""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import yaml

from wt.ops import publish, status
from wt.ops.safeio import SourceError

ROOT = Path(__file__).resolve().parents[2]
CFG = yaml.safe_load((ROOT / "config/dashboard.yaml").read_text())


def _ctx(tmp_path: Path) -> status.Ctx:
    return status.Ctx(cfg=CFG, root=ROOT, deployed=tmp_path / "deployed", org=tmp_path / "org", old=tmp_path / "old",
                      out=tmp_path / "out", now=dt.datetime.now(dt.UTC), deadline=time.monotonic() + 60)


def test_every_workflow_has_a_lane() -> None:
    files = {p.name for p in (ROOT / ".github/workflows").glob("*.yml")}
    assert {wf for wf, _ in status.CI_LANES} == files, "add the new workflow to wt.ops.status.CI_LANES"
    for _, branches in status.CI_LANES:
        assert branches and set(branches) <= {"main", "integration"}


def test_one_query_per_lane_and_a_failure_stays_in_its_lane(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    def gh_json(self, args, want=25.0):
        wf, branch = args[args.index("--workflow") + 1], args[args.index("--branch") + 1]
        calls.append((wf, branch))
        assert args[args.index("--limit") + 1] == "1"
        if (wf, branch) == ("registry.yml", "main"):
            raise SourceError("gh: HTTP 502")
        if (wf, branch) == ("ci.yml", "integration"):
            return [{"workflowName": "ci", "status": "in_progress", "conclusion": "", "createdAt": "t2"}]
        if (wf, branch) == ("infra.yml", "main"):
            return []
        return [{"workflowName": wf[:-4], "status": "completed", "conclusion": "success", "createdAt": "t1"}]

    monkeypatch.setattr(status.Ctx, "gh_json", gh_json)
    lanes = status.ci_lanes(_ctx(tmp_path), "o/r")
    want = [(wf, b) for wf, bs in status.CI_LANES for b in bs]
    assert sorted(calls) == sorted(want) and [(r["file"], r["branch"]) for r in lanes] == want
    by = {(r["file"], r["branch"]): r for r in lanes}
    assert by[("registry.yml", "main")]["error"] is True and by[("registry.yml", "main")]["conclusion"] is None
    running = by[("ci.yml", "integration")]
    assert running["status"] == "in_progress" and running["conclusion"] is None and not running["error"]
    assert by[("ci.yml", "main")]["conclusion"] == "success" and by[("ci.yml", "main")]["status"] == "completed"
    assert by[("infra.yml", "main")]["created"] is None and not by[("infra.yml", "main")]["error"]


def test_lanes_go_to_their_own_key_and_pass_the_allowlist() -> None:
    lane = {"file": "ci.yml", "workflow": "ci", "branch": "main", "status": "completed", "conclusion": "success",
            "created": "2026-11-30T03:00:00Z", "error": False}
    snap = publish.from_docs({"platform": {"ci_repo": "o/r", "runs": [], "ci_lanes": [lane]}}, private_ids=set())
    assert "ci_lanes" not in snap["platform"]
    assert snap["ci"] == {"lanes": [lane]}
    assert "ci" in publish.ALLOW and "ci_lanes" not in publish.ALLOW["platform"]
    old = publish.from_docs({"platform": {"ci_repo": "o/r", "runs": []}}, private_ids=set())
    assert old["ci"] is None                       # a collector without lanes publishes no ci block


def test_the_snapshot_schema_takes_the_ci_block() -> None:
    schema = publish.to_schema()
    lanes = schema["properties"]["ci"]["properties"]["lanes"]
    assert set(lanes["items"]["properties"]) == {"file", "workflow", "branch", "status", "conclusion", "created", "error"}
    assert "ci" not in schema["required"]
