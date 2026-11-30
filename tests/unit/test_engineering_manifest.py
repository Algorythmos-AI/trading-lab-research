"""The Engineering page's manifest (scripts/gen_engineering_manifest.py): current, deterministic, complete, and kept
away from restricted paths."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("gen_engineering_manifest", ROOT / "scripts/gen_engineering_manifest.py")
assert _spec and _spec.loader
gen = importlib.util.module_from_spec(_spec)
sys.modules["gen_engineering_manifest"] = gen
_spec.loader.exec_module(gen)


def test_the_committed_manifest_is_current() -> None:
    assert gen.main(["--check"]) == 0, "run `make schema` and commit dashboard/src/lib/engineering.*"


def test_the_build_is_deterministic() -> None:
    assert gen.render(gen.build()) == gen.render(gen.build())
    assert gen.render(gen.to_schema()) == gen.render(gen.to_schema())


def test_it_reads_nothing_restricted() -> None:
    assert not [p for p in gen.INPUTS if p.startswith(gen.FORBIDDEN)]
    with pytest.raises(ValueError, match="restricted"):
        gen._path("research/specs/anything.md")
    with pytest.raises(ValueError, match="restricted"):
        gen._path("knowledge/anything.md")


def test_every_active_job_and_every_unit_is_in_it() -> None:
    from wt.ops.schedule import JOBS

    m = gen.build()
    active = [j["name"] for j in m["jobs"] if j["status"] == "active"]
    assert active == list(JOBS)
    gone = {j["name"]: j["record"] for j in m["jobs"] if j["status"] != "active"}
    assert gone["paper-b"] == "DEC-0069"
    services = sorted(p.stem for p in (ROOT / "deploy/oci/systemd").glob("*.service"))
    assert [u["unit"] for u in m["units"]] == services
    pull = next(u for u in m["units"] if u["unit"] == "wt-webull-pull")
    assert len(pull["on_calendar"]) == 2 and pull["on_success"] == "wt-webull-publish.service"


def test_job_cadence_is_words_with_no_clock() -> None:
    by = {j["name"]: j for j in gen.build()["jobs"]}
    assert by["routine"]["cadence"] == "Mon-Fri 07:30 New York"
    assert by["dashboard"]["cadence"] == "every 5 min in the US session, 15 otherwise"
    assert by["deploy-auto"]["cadence"] == "hourly"


def test_ci_decisions_runbooks_and_guards() -> None:
    m = gen.build()
    files = {w["file"] for w in m["workflows"]}
    assert files == {p.name for p in (ROOT / ".github/workflows").glob("*.yml")}
    ci = next(w for w in m["workflows"] if w["name"] == "ci")
    assert set(m["required_checks"]) <= set(ci["jobs"])
    assert {a["id"] for a in m["adrs"]} == {p.name[:4] for p in (ROOT / "docs/adr").glob("0*.md")}
    runbook_files = {r["file"] for r in m["runbooks"]}
    assert runbook_files == {p.name for p in (ROOT / "docs/runbooks").glob("*.md")} - {"README.md"}
    guards = {g["name"]: g["blocking"] for g in m["guards"]}
    assert guards["paper lock"] and guards["kill switch off"] and guards["loss latch clear"]
    assert guards["spread"] is False
    entry = {g["name"]: g["entry_only"] for g in m["guards"]}
    assert not entry["paper lock"] and not entry["sell within long position"] and not entry["positive quantity"]
    assert entry["kill switch off"] and entry["hard quantity cap"] and entry["flat before entry"] and entry["spread"]


def test_it_names_no_other_project() -> None:
    text = gen.render(gen.build()).lower()
    assert "quantdesk" not in text


def _write(tmp_path: Path, rows: object) -> Path:
    p = tmp_path / "cloud_routines.yaml"
    p.write_text(json.dumps({"routines": rows}))           # JSON is YAML
    return p


GOOD = {"id": "a-b", "name": "A", "source": "routine", "zone": "UTC", "days": "Mon..Fri", "times": ["01:00"],
        "writes": "x", "reads": ["y"], "status": "active", "verified": True}


@pytest.mark.parametrize("change, message", [
    ({"extra": 1}, "unknown keys"),
    ({"zone": "Europe/Paris"}, "zone"),
    ({"times": ["25:00"]}, "HH:MM"),
    ({"times": ["02:00", "01:00"]}, "sorted"),
    ({"days": "Weekdays"}, "days"),
    ({"status": "on"}, "status"),
    ({"source": "cron"}, "source"),
    ({"verified": "yes"}, "verified"),
    ({"id": "Not Kebab"}, "id"),
])
def test_a_bad_routine_row_is_refused(tmp_path: Path, change: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        gen.load_routines(_write(tmp_path, [{**GOOD, **change}]))


def test_a_missing_key_or_a_duplicate_id_is_refused(tmp_path: Path) -> None:
    row = dict(GOOD)
    del row["writes"]
    with pytest.raises(ValueError, match="missing"):
        gen.load_routines(_write(tmp_path, [row]))
    with pytest.raises(ValueError, match="unique"):
        gen.load_routines(_write(tmp_path, [GOOD, GOOD]))


def test_a_good_row_loads_with_every_key(tmp_path: Path) -> None:
    rows = gen.load_routines(_write(tmp_path, [GOOD]))
    assert rows[0]["kind"] is None and rows[0]["feed"] is None and rows[0]["name"] == "A"


def test_the_manifest_reads_no_helper_from_an_owner_path() -> None:
    """The cadence words once lived in wt/ops/schedule.py, an owner path of the deploy gate: a release that only moved
    a helper there stopped the automatic deploy (2026-11-30). Helpers the manifest needs live outside OWNER_PATHS."""
    import wt.ops.cadence_words as cw
    from wt.ops.deploy import OWNER_PATHS

    rel = Path(cw.__file__).resolve().relative_to(ROOT).as_posix()
    assert not any(rel == p or rel.startswith(p.rstrip("/") + "/") for p in OWNER_PATHS), rel
    import wt.ops.schedule as schedule
    assert not hasattr(schedule, "cadence"), "keep the cadence words out of wt.ops.schedule (an owner path)"
