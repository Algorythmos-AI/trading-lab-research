"""Publish a sanitized status snapshot to the Vercel dashboard (plan PR 6).

    python -m wt.ops.publish [--dry-run] [--no-collect]

Pipeline:
  1. Run the collector (scripts/status_dashboard.py), which writes seven documents to var/dashboard/docs/.
  2. Build one snapshot from those documents, plus runtime extras: job heartbeats, firing alerts, the kill switch,
     the last deploy, preflight, expected activity windows and R series.
  3. Sanitize it against ALLOW, a declarative allowlist that fails closed:
     * a field that is not listed is dropped;
     * free text (T) is redacted, truncated and leak-checked against the restricted course corpus;
     * a text that shares any 8-word phrase with the corpus is withheld;
     * if the corpus can't be read, *strict* mode drops every free-text field.
  4. Validate against the JSON Schema generated from ALLOW (dashboard/src/lib/snapshot.schema.json). The Vercel
     ingest route enforces the same file, with unknown properties rejected.
  5. Sign with HMAC-SHA256 over "<timestamp>.<body>" and POST it with the deployment-protection bypass header.

Nothing RESTRICTED leaves the machine: spec text, decision and hypothesis prose, setup names, news headlines, review
links, log lines and commit subjects are never published (AGENTS.md "Data classes").
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import requests

from wt.core.clock import ET, et
from wt.core.config import DATA_DIR, FORWARD_LEDGER, ROOT, STATE_DIR
from wt.ops import safeio, thresholds

SCHEMA_ID = "trading-lab/snapshot"
SCHEMA_VERSION = 3                        # v3 only adds optional keys: every v2 snapshot is a valid v3 one
SCHEMA_PATH = ROOT / "dashboard" / "src" / "lib" / "snapshot.schema.json"
OUT = STATE_DIR / "dashboard"
MAX_BODY = 3_000_000                      # Vercel's request limit is 4.5 MB
WINDOW_HORIZON_H = 14 * 24                # the watchdog pages in these windows; after them it assumes weekdays (R8)
BUDGET = 300_000                          # what a snapshot should stay under; over it prints a warning (not a failure)
TEXT_MAX, SHORT_MAX = 300, 200
LIST_MAX = 2000
NGRAM = 8


# ---- the allowlist -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Leaf:
    kind: str                             # S short string · T free text · N number · I integer · B boolean


@dataclass(frozen=True)
class OneOf:
    values: tuple[str, ...]               # a short string from a closed set (anything else publishes as null)


@dataclass(frozen=True)
class Map:
    value: Any                            # a dict with arbitrary short keys, each value following `value`


S, T, N, I, B = Leaf("S"), Leaf("T"), Leaf("N"), Leaf("I"), Leaf("B")
SOURCE = {"ok": B, "stale": B, "as_of": S, "error": T, "ms": I}
LOG = {"file": S, "exists": B, "bytes": I, "modified": S, "errors_count": I, "last_error": T}
LIMIT_STATE = OneOf(("ok", "warn", "at_limit", "n/a"))
SLA_STATUS = OneOf(("ok", "refused", "failed", "partial", "missed", "none", "n/a"))

ALLOW: dict[str, Any] = {
    "schema": S, "schema_version": I, "run_id": S, "as_of": S, "redaction": S, "withheld": I, "truncated": I,
    "collector": {"sha": S, "branch": S, "dirty": B, "exit_code": I, "fresh_sources": I, "total_sources": I,
                  "duration_s": N, "sources": Map(SOURCE)},
    "market": {"phase": S, "et": S, "sydney": S, "trading_day_et": S},
    "dst": [{"zone": S, "at_utc": S, "local_date": S, "from_offset": S, "to_offset": S, "days_away": I}],
    "overview": {
        "headline": T, "subline": T,
        "kpis": [{"id": S, "label": S, "value": S, "unit": S, "state": S, "detail": T}],
        "needs_you": [{"id": S, "rank": I, "title": T, "why": T, "blocks": T, "command": T, "when": T, "severity": S,
                       "manual": B}],
        "gates": [{"id": S, "name": S, "criteria": T, "status": S, "evidence": T, "next": T, "progress": T}]},
    "research": {
        "scoreboard": [{"label": S, "span": S, "verdict": S, "ref": S, "note": T, "n": I, "expectancy_r": N,
                        "ci_low": N, "ci_high": N, "profit_factor": N, "dsr": N, "win_rate": N,
                        "years_profitable": S, "error": T}],
        "cat01": {"accuracy_pct": N, "target_pct": N, "passed": B, "verdicts_done": I, "verdicts_total": I},
        "round3": [{"id": S, "set": S, "hyp_status": S, "run": B}],                 # IDs only, never setup names
        "decisions": [{"id": S, "date": S, "status": S}],                         # never titles
        "hypotheses": [{"id": S, "status": S, "stale": B}],                       # never names or statements
        "active_strategies": [S],
        "trials": {"used": I, "budget_if_round3": I, "in_force": I, "in_force_by": S, "proposed": I, "proposed_by": S,
                   "g1_failed_at": I},
        "dec0010_status": S,
        "lessons_count": I},
    "spec": {"spec_id": S, "version": S, "status": S, "total": I, "by_status": Map(I), "by_level": Map(I),
             "by_area": [{"area": S, "total": I, "implemented": I, "planned": I, "n_a": I, "needs_data": I}],
             "checklist": [{"total": I, "implemented": I, "state": S, "reqs": [S]}]},   # never requirement text
    "platform": {
        "backlog_repo": S, "ci_repo": S,
        "milestones": [{"key": S, "title": T, "state": S, "open": I, "closed": I, "p0_open": I}],
        "items_total": I, "items_done": I,
        "releases": [{"tagName": S, "name": T, "publishedAt": S, "isLatest": B}],
        "runs": [{"workflow": S, "conclusion": S, "created": S, "branch": S}], "required_checks": B,
        "roadmap": [{"rank": I, "priority": S, "title": T, "why": T, "owner": S}]},
    "ops": {
        "deployed": {"head": S, "branch": S, "committed": S, "modified": I, "untracked": I, "main": S, "behind": I,
                     "ahead": I},
        "routine": {"date": S, "stages": [{"stage": S, "as_of_et": S, "feed": S, "stats": Map(N), "counts": Map(I),
                                           "tier1": [{"symbol": S, "score": N}], "tier2": [S], "primary": S,
                                           "scan_failed": B, "error": T}],
                    # names that failed exactly one hard filter in the newest stage: ticker, price, closed code
                    "near": {"total": I, "rows": [{"symbol": S, "price": N, "reason": S}]}, "log": LOG},
        "paper": {"events": Map(I), "bad_lines": I, "armed_sessions": I, "last_armed": S, "trades": I, "total_r": N,
                  "mean_r": N, "virtual": {"equity": N, "start": N, "latched": B, "latch_reason": T},
                  "recent": [{"ts": S, "event": S, "detail": T}],
                  "g2": {"trades": I, "trades_needed": I, "sessions": I, "sessions_needed": I, "armed_sessions": I,
                         "unchecked_sessions": I, "incident_free_streak": I, "incident_free_needed": I, "agreement_level": S,
                         "agreement_days": I, "agreement_agree": I, "agreement_unknown": I, "harness_days": I,
                         "harness_agree": I},
                  # B's pre-registered stop rule (DEC-0037): the record id, each trigger against its line, which fired
                  "stop_rule": {"present": B, "decision": S, "cum_r": N, "cum_r_max_loss": N, "trades": I,
                                "review_at_trades": I, "stop_date": S, "fired": S},
                  "log": LOG},
        "forward": {"exists": B, "sessions": I, "first": S, "last": S, "errors": I, "bad_lines": I,
                    "strategies": [{"strategy": S, "n": I, "mean_r": N, "total_r": N}], "latest_scorecard": S,
                    # one book per registered trial (DEC-0023): ids, counts, R and nominal dollars; never a setup name
                    "books": [{"strategy": S, "hyp": S, "sessions": I, "errors": I, "first": S, "last": S, "trades": I,
                               "total_r": N, "max_dd_r": N, "last_trade": S, "risk_usd": N, "nominal_usd": N,
                               "signals": I, "refused": I, "shadow_resolved": I}],
                    # the newest funnel of record (Set F, after-close pool): counts only
                    "funnel": {"session": S, "pool": Map(I), "counts": Map(I)},
                    "log": LOG},
        "host": {"jobs": [{"label": S, "local_time": S, "name": S, "loaded": B, "running": B, "last_exit": I}],
                 "disk_free_gb": N, "disk_total_gb": N, "disk_floor_gb": N, "disk_target_gb": N, "swap_warn_pct": N,
                 "swap": {"total_gb": N, "used_gb": N, "free_gb": N, "used_pct": N},
                 "wake_coverage": [{"needed": S, "covered": B}],
                 "schedule": [{"job": S, "local": S, "et": S, "et_date": S, "session": B, "ok": B,
                               "must_start_before_et": S}]},
        "account": {"equity": N, "last_equity": N, "cash": N, "buying_power": N, "daytrade_count": I,
                    "pattern_day_trader": B, "status": S, "trading_blocked": B, "market_is_open": B, "next_open": S,
                    "next_close": S, "paper": B,
                    "positions": [{"symbol": S, "qty": N, "market_value": N, "unrealized_pl": N, "in_mandate": B,
                                   "legacy": B}]}},
    "jobs": {"last": Map({"status": S, "exit": I, "started": S, "ended": S, "sha": S, "detail": T}),
             "runs": [{"job": S, "status": S, "exit": I, "started": S, "ended": S, "sha": S}]},
    "alerts": {"firing": [{"key": S, "since": S, "title": T}],
               "history": [{"at": S, "key": S, "event": OneOf(("fired", "resolved")), "title": T, "priority": I}]},
    "kill": {"on": B, "since": S, "reason": T},
    "deploy": {"to": S, "rollback_tag": S, "at": S, "smoke_ok": B},
    "preflight": [{"name": S, "ok": B, "detail": T}],
    "expected_windows": [{"session": S, "start": S, "end": S}],
    "series": {"forward": [{"strategy": S, "session": S, "n": I, "cum_r": N}],
               "paper": [{"date": S, "equity": N, "cum_r": N, "trades": I}]},
    "history": {"timeline": [{"date": S, "event": T}],
                "legacy": {"total": I, "orders_placed": I, "first": S, "last": S, "by_outcome": Map(I)}},
    # ---- v3 (Wave 1a) ----
    "risk": {"limits": [{"id": S, "label": S, "limit": S, "used": S, "used_pct": N, "state": LIMIT_STATE,
                         "source": S, "source_sha": S}],
             "controls": {"kill": B, "latched": B, "latch_reason": S, "latch_resets": I, "last_reset": S,
                          "entries_allowed": B},
             "used_today": {"date": S, "day_pnl_pct": N, "week_pnl_pct": N, "drawdown_pct": N, "entries": I},
             "sources": Map(S)},
    "perf": {"stats": {"n": I, "excluded_estimated": I, "win_rate": N, "avg_win_r": N, "avg_loss_r": N,
                       "expectancy_r": N, "total_r": N, "sample_ok": B, "ci_low": N, "ci_high": N, "profit_factor": N,
                       "pf_no_losses": B, "sharpe": N},
             "sessions": I, "min_trades": I, "min_sessions": I, "max_dd_pct": N, "max_dd_r": N,
             "curve": [{"date": S, "equity_pct": N, "cum_r": N, "dd_pct": N, "dd_r": N}],
             "histogram": [{"bin": S, "count": I}],
             "band": {"available": B, "reason": S}},
    "blotter": [{"date": S, "symbol": S, "qty": N, "entry": N, "exit": N, "stop": N, "r": N, "reason": S, "origin": S,
                 "estimated": B, "booked": B}],
    "sla": {"days": [S], "cells": [{"job": S, "date": S, "status": SLA_STATUS, "runs": I}],
            "summary": [{"job": S, "expected": I, "ok": I, "refused": I, "failed": I, "missed": I, "ok_pct": N}]},
    "digest": {"since": S, "items": [{"key": S, "label": S, "prev": S, "now": S, "changed": B}]},
    "audit": {"chain_ok": B, "chain_bad_seq": I, "rows": I, "bad_lines": I,
              "events": [{"at": S, "kind": S, "source": S, "detail": T}]},
    # ---- Paper B, trade by trade: what it did in its latest session and what it has made or lost ----
    "today": {"session": S, "outcome": S, "ended": B,
              "armed": {"at": S, "kill": B, "entries_off": I},
              "signals": [{"at": S, "trigger": N, "stop": N, "blockers": S, "acted": B}],
              "position": {"symbol": S, "state": S, "qty": N, "entry": N, "entry_at": S, "trigger": N, "stop": N,
                           "target": N},
              "pnl": {"today": N, "week": N, "month": N, "total": N, "today_r": N, "week_r": N, "month_r": N,
                      "total_r": N, "today_trades": I, "week_trades": I, "month_trades": I, "equity": N, "start": N,
                      "return_pct": N, "trades": I, "wins": I, "losses": I, "win_rate": N, "avg_win": N,
                      "avg_loss": N, "profit_factor": N, "best": N, "worst": N, "max_dd": N},
              "trades": [{"session": S, "symbol": S, "qty": N, "entry": N, "entry_at": S, "exit": N, "exit_at": S,
                          "stop": N, "target": N, "pnl": N, "r": N, "reason": S, "held_min": N, "estimated": B,
                          "origin": S}],
              "days": [{"date": S, "pnl": N, "r": N, "trades": I}]},
    # ---- CI: the newest run of each workflow on each branch it runs for (wt.ops.status.CI_LANES) ----
    "ci": {"lanes": [{"file": S, "workflow": S, "branch": S, "status": S, "conclusion": S, "created": S,
                      "error": B}]},
    # ---- Gap Hunter, the stock robot (HYP-0071): counts, dates and R only, never a symbol ----
    "gap_hunter": {"enabled": B, "kill": B, "latched": B, "sessions": I, "last_session": S, "trades": I,
                   "total_r": N, "mean_r": N, "open": I,
                   "funnel": {"session": S, "kept": I, "passed": I, "tier1": I, "tier2": I, "primary": B},
                   # DEC-0078: what it is doing, symbols included (PRIVATE, behind the login); codes, never text
                   "as_of": S,
                   "heartbeat": {"session": S, "armed_at": S, "last_row": S, "rows_today": I, "ended": B},
                   "pick": {"symbol": S, "rank": I, "why": S, "tier2": [S]},
                   "rules": [{"rule": S, "why": S, "trigger": N, "stop": N}],
                   "timeline": [{"t": S, "event": S, "code": S, "why": S, "symbol": S, "r": N}],
                   "position": {"symbol": S, "code": S, "state": S, "origin": S, "shares": I,
                                "sold_at_target": I, "entry": N, "trigger": N, "stop": N, "stop0": N, "target": N},
                   "closed": [{"day": S, "symbol": S, "code": S, "reason": S, "r": N, "booked": B, "h1_r": N,
                               "h2_r": N}],
                   "safety": {"x_latched": [S],
                              "stop_rule": {"decision": S, "trades": I, "sum_r": N, "max_loss_r": N,
                                            "review_at": I, "stop_date": S}},
                   "rotation": {"names": I, "changes": I, "live": B, "done": S},
                   # Gap Hunter v2 (HYP-0076, DEC-0086): the newest minute scan, as counts and codes (no symbol)
                   "v2": {"minute": S, "qualifying": I, "candidates": [{"rank": I, "size": N}], "entries": I,
                          "day_block": S}},
}
REQUIRED = ("schema", "schema_version", "run_id", "as_of")
_KEY = re.compile(r"^[\w.:+\- /|]{1,64}$")


def to_schema(spec: Any = ALLOW, top: bool = True) -> dict[str, Any]:
    """JSON Schema (draft-07) for the sanitized snapshot. Unknown properties are rejected everywhere."""
    if isinstance(spec, Leaf):
        leaves: dict[str, dict[str, Any]] = {"S": {"type": ["string", "null"], "maxLength": SHORT_MAX},
                "T": {"type": ["string", "null"], "maxLength": TEXT_MAX},
                "N": {"type": ["number", "null"]}, "I": {"type": ["integer", "null"]},
                "B": {"type": ["boolean", "null"]}}
        return leaves[spec.kind]
    if isinstance(spec, OneOf):
        return {"enum": [*spec.values, None]}
    if isinstance(spec, Map):
        return {"type": ["object", "null"], "propertyNames": {"pattern": _KEY.pattern},
                "additionalProperties": to_schema(spec.value, False), "maxProperties": 200}
    if isinstance(spec, list):
        return {"type": ["array", "null"], "items": to_schema(spec[0], False), "maxItems": LIST_MAX}
    out: dict[str, Any] = {"type": "object" if top else ["object", "null"], "additionalProperties": False,
                           "properties": {k: to_schema(v, False) for k, v in spec.items()}}
    if top:
        out = {"$schema": "http://json-schema.org/draft-07/schema#", "$id": SCHEMA_ID,
               "title": "Trading Lab published status snapshot (generated from wt.ops.publish.ALLOW)",
               **out, "required": list(REQUIRED)}
    return out


# ---- leak check --------------------------------------------------------------------------------------------------

def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _grams(tokens: list[str], n: int = NGRAM) -> Iterable[str]:
    return (" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1))


def _h(gram: str) -> int:
    return int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big", signed=True)


def corpus_files(root: Path = ROOT) -> list[Path]:
    """The restricted material: course extraction batches, K0 deliverables, the spec sources, and the verbatim
    third-party posts kept under research/external/ (see NOTICE.md)."""
    pats = ["knowledge/_work/batches/*.txt", "knowledge/*.md", "research/specs/**/*.md", "research/specs/**/*.txt",
            "research/external/**/posts/*.jsonl"]
    return sorted({p for pat in pats for p in root.glob(pat) if p.is_file()})


def _corpus_text(p: Path) -> str:
    """A corpus file as plain text. A JSONL post file contributes each post's own words, one post per line, so JSON
    keys and escapes never join or split a phrase."""
    raw = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix != ".jsonl":
        return raw
    out: list[str] = []
    for line in raw.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.extend(str(row[k]) for k in ("text", "quoted_text") if row.get(k))
    return "\n".join(out)


class LeakIndex:
    """Sorted 64-bit hashes of every 8-word phrase in the corpus, cached until a corpus file changes."""

    def __init__(self, files: list[Path], cache: Path | None = None) -> None:
        self.files = files
        self.hashes = np.array([], dtype=np.int64)
        if not files:
            return
        sig = hashlib.sha256("\n".join(f"{p}:{p.stat().st_size}:{p.stat().st_mtime_ns}" for p in files).encode())
        tag = sig.hexdigest()[:16]
        if cache is not None and (cache / f"leak_{tag}.npy").exists():
            self.hashes = np.load(cache / f"leak_{tag}.npy")
            return
        hs: set[int] = set()
        for p in files:
            for chunk in _corpus_text(p).split("\n"):
                hs.update(_h(g) for g in _grams(_tokens(chunk)))
        self.hashes = np.array(sorted(hs), dtype=np.int64)
        if cache is not None:
            cache.mkdir(parents=True, exist_ok=True)
            for old in cache.glob("leak_*.npy"):
                old.unlink(missing_ok=True)
            np.save(cache / f"leak_{tag}.npy", self.hashes)

    @property
    def available(self) -> bool:
        return len(self.hashes) > 0

    def leaks(self, text: str) -> bool:
        grams = [_h(g) for g in _grams(_tokens(text))]
        if not grams or not self.available:
            return False
        q = np.array(grams, dtype=np.int64)
        idx = np.clip(np.searchsorted(self.hashes, q), 0, len(self.hashes) - 1)
        return bool(np.any(self.hashes[idx] == q))


# ---- sanitizing ----------------------------------------------------------------------------------------------------

@dataclass
class Sanitizer:
    redact: Callable[[Any], Any]
    leak: LeakIndex | None
    strict: bool
    withheld: int = 0
    truncated: int = 0                    # list items dropped by the per-list cap (the oldest go first)

    def text(self, v: Any, limit: int) -> str | None:
        if v is None:
            return None
        s = str(self.redact(str(v)))
        s = s if len(s) <= limit else s[: limit - 1] + "…"
        if self.leak is not None and self.leak.leaks(s):
            self.withheld += 1
            return None
        return s

    def apply(self, spec: Any, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(spec, Leaf):
            k = spec.kind
            if k == "B":
                return v if isinstance(v, bool) else None
            if k == "N":
                return float(v) if isinstance(v, int | float) and not isinstance(v, bool) and np.isfinite(v) else None
            if k == "I":
                if isinstance(v, bool):
                    return None
                if isinstance(v, int):
                    return v
                return int(v) if isinstance(v, float) and v.is_integer() else None
            if k == "S":
                return self.text(v, SHORT_MAX) if isinstance(v, str | int | float) else None
            return None if self.strict else self.text(v, TEXT_MAX) if isinstance(v, str) else None
        if isinstance(spec, OneOf):
            return v if isinstance(v, str) and v in spec.values else None
        if isinstance(spec, Map):
            if not isinstance(v, dict):
                return None
            return {str(k): self.apply(spec.value, x) for k, x in list(v.items())[:200] if _KEY.match(str(k))}
        if isinstance(spec, list):
            if not isinstance(v, list):
                return None
            if len(v) > LIST_MAX:                 # builders append in time order: keep the newest
                self.truncated += len(v) - LIST_MAX
                v = v[-LIST_MAX:]
            return [self.apply(spec[0], x) for x in v]
        if not isinstance(v, dict):
            return None
        return {k: self.apply(s, v[k]) for k, s in spec.items() if k in v}


# ---- building the snapshot -----------------------------------------------------------------------------------------

_EXC = re.compile(r"\b([A-Z][A-Za-z0-9]*(?:Error|Exception|Timeout|Exit|Interrupt))\b")


def codeify(text: Any) -> str | None:
    """A short code for free text that must not leave the machine as written: exception messages, log lines,
    runner reasons. The exception class when there is one ("TransportError"), else "error"."""
    if text is None or text == "":
        return None
    m = _EXC.search(str(text))
    return m.group(1) if m else "error"


def blocker_codes(blockers: Any) -> str:
    """Runner blockers carry detail after a colon ("latched:daily loss limit -2%"); publish only the kind."""
    kinds = {str(b).split(":", 1)[0] for b in (blockers or [])}
    return ", ".join(sorted(k for k in kinds if k))


def _log(d: Any) -> dict[str, Any] | None:
    if not isinstance(d, dict):
        return None
    errs = d.get("errors") or []
    return {"file": d.get("file"), "exists": d.get("exists"), "bytes": d.get("bytes"), "modified": d.get("modified"),
            "errors_count": len(errs), "last_error": codeify(errs[-1]) if errs else None}


def _paper(p: dict[str, Any]) -> dict[str, Any]:
    """Paper events: the kind of each blocker and the class of each error, never the raw text."""
    recent = []
    for r in p.get("recent") or []:
        if not isinstance(r, dict):
            continue
        got = r.get("raw")
        raw: dict[str, Any] = got if isinstance(got, dict) else {}
        if raw.get("blockers"):
            detail: str | None = blocker_codes(raw["blockers"])
        elif raw.get("error"):
            detail = codeify(raw["error"])
        elif raw.get("reason"):
            detail = codeify(raw["reason"]) if raw.get("event") != "refuse_to_arm" else "refused"
        else:
            detail = str(raw.get("day") or "") or None
        recent.append({"ts": r.get("ts"), "event": r.get("event"), "detail": detail})
    return {**p, "recent": recent}


def private_action_ids(cfg_path: Path = ROOT / "config" / "dashboard.yaml") -> set[str]:
    """Owner actions marked `private: true` in the dashboard config never leave the machine."""
    import yaml
    try:
        cfg = yaml.safe_load(cfg_path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {"webull-key"}                       # fail closed on the one we know is sensitive
    return {str(a.get("id")) for a in cfg.get("manual_actions") or [] if isinstance(a, dict) and a.get("private")}


def from_docs(docs: dict[str, Any], private_ids: set[str] | None = None) -> dict[str, Any]:
    """Map the collector's seven documents onto the snapshot layout (before the allowlist)."""
    meta, ov, rs, sp = docs.get("meta", {}), docs.get("overview", {}), docs.get("research", {}), docs.get("spec", {})
    hide = private_action_ids() if private_ids is None else private_ids
    ov = {**ov, "needs_you": [a for a in ov.get("needs_you") or [] if isinstance(a, dict) and str(a.get("id")) not in hide]}
    ops, hist = dict(docs.get("ops", {})), docs.get("history", {})
    for part in ("routine", "paper", "forward"):
        if isinstance(ops.get(part), dict):
            ops[part] = {**ops[part], "log": _log(ops[part].get("log"))}
    if isinstance(ops.get("paper"), dict):
        ops["paper"] = _paper(ops["paper"])
    platform = dict(docs.get("platform") or {})
    lanes = platform.pop("ci_lanes", None)          # its own top-level key: `platform` is in the frozen signal types
    sources = meta.get("sources") if isinstance(meta.get("sources"), dict) else {}
    sources = {k: ({**v, "error": codeify(v.get("error"))} if isinstance(v, dict) else v) for k, v in sources.items()}
    return {
        "collector": {**(meta.get("collector") or {}), "exit_code": meta.get("exit_code"),
                      "fresh_sources": meta.get("fresh_sources"), "total_sources": meta.get("total_sources"),
                      "duration_s": meta.get("duration_s"), "sources": sources},
        "market": ov.get("market") or ops.get("market"), "dst": meta.get("dst"),
        "overview": ov, "research": {**rs, "lessons_count": len(rs.get("lessons") or [])}, "spec": sp,
        "platform": platform, "ops": ops, "ci": {"lanes": lanes} if isinstance(lanes, list) else None,
        "history": {"timeline": hist.get("timeline"), "legacy": hist.get("legacy")},
    }


def _read_jsonl(p: Path) -> list[dict[str, Any]]:
    rows, _ = safeio.read_jsonl(p) if p.exists() else ([], 0)
    return [r for r in rows if isinstance(r, dict)]


def forward_series(ledger: Path = FORWARD_LEDGER) -> list[dict[str, Any]]:
    by: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in _read_jsonl(ledger):
        if r.get("session_marker") or r.get("strategy_marker") or not isinstance(r.get("R"), int | float):
            continue
        by[(str(r.get("strategy")), str(r.get("session")))].append(float(r["R"]))
    out: list[dict[str, Any]] = []
    cum: defaultdict[str, float] = defaultdict(float)
    for (strat, sess), rs in sorted(by.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        cum[strat] += sum(rs)
        out.append({"strategy": strat, "session": sess, "n": len(rs), "cum_r": round(cum[strat], 4)})
    return out


def paper_series(journal: Path = DATA_DIR / "live" / "journal.jsonl") -> list[dict[str, Any]]:
    days: dict[str, dict[str, Any]] = {}
    cum = 0.0
    seen: set[str] = set()
    for r in _read_jsonl(journal):
        day = str(r.get("day") or str(r.get("ts", ""))[:10])
        if r.get("event") == "trade_closed" and r.get("trade_id"):
            if str(r["trade_id"]) in seen:                     # a replayed close counts once
                continue
            seen.add(str(r["trade_id"]))
        if r.get("event") == "trade_closed" and isinstance(r.get("R"), int | float):
            cum += float(r["R"])
            d = days.setdefault(day, {"date": day, "equity": None, "cum_r": cum, "trades": 0})
            d["cum_r"], d["trades"] = round(cum, 4), d["trades"] + 1
        if r.get("event") == "session_end" and isinstance((r.get("virtual") or {}).get("equity"), int | float):
            d = days.setdefault(day, {"date": day, "equity": None, "cum_r": round(cum, 4), "trades": 0})
            d["equity"] = float(r["virtual"]["equity"])
    return [days[k] for k in sorted(days)]


def gap_hunter_view(journal: Path | None = None, state_dir: Path | None = None,
                    risk_yaml: Path | None = None) -> dict[str, Any]:
    """Gap Hunter, the stock robot (wt.live.runner_s, HYP-0071), in counts, dates and R: is it switched on, its
    kill file and latch, its armed sessions, its booked trades, its open positions and the newest morning's
    selection. Never a symbol, a setup or a headline (the page's GapHunterBlock, dashboard/src/lib/gap-hunter.ts)."""
    from wt.live import runner_s
    from wt.risk.virtual_account import VirtualAccount
    GAP_TRIALS = _gap_trials()

    rows = _read_jsonl(journal or runner_s.JOURNAL)
    folder = state_dir or runner_s.DIR
    days = sorted({str(r.get("day")) for r in rows if r.get("event") == "armed" and r.get("trial") in GAP_TRIALS})
    seen: set[str] = set()
    rs: list[float] = []
    for r in rows:
        if r.get("event") != "trade_closed" or r.get("trial") not in GAP_TRIALS or not r.get("booked") \
                or str(r.get("trade_id")) in seen or not isinstance(r.get("R"), int | float):
            continue
        seen.add(str(r.get("trade_id")))
        rs.append(float(r["R"]))
    va = folder / "virtual_account.json"
    latched = VirtualAccount.load(va).latched if va.exists() else None
    held = 0
    for f in sorted((folder / "plans").glob("*.json")) if (folder / "plans").exists() else []:
        try:
            held += json.loads(f.read_text()).get("state") in ("in_position", "exiting")
        except (OSError, json.JSONDecodeError):
            continue
    pick = next((r for r in reversed(rows) if r.get("event") == "gap_primary"), None)
    return {
        "enabled": bool(set(GAP_TRIALS) & runner_s.switched_on(risk_yaml)),   # HYP-0071, HYP-0072 or HYP-0076
        "kill": (folder / "KILL").exists(),
        "latched": latched,
        "sessions": len(days), "last_session": days[-1] if days else None,
        "trades": len(rs), "total_r": round(sum(rs), 4) if rs else 0.0,
        "mean_r": round(sum(rs) / len(rs), 4) if rs else None,
        "open": held,
        "funnel": None if pick is None else {
            "session": pick.get("day"), "kept": pick.get("kept"), "passed": pick.get("passed"),
            "tier1": pick.get("tier1"), "tier2": pick.get("tier2"), "primary": pick.get("symbol") is not None},
        **gap_hunter_live(rows, folder, days[-1] if days else None, latched),
    }


def _gap_trials() -> tuple[str, ...]:
    """Gap Hunter's trials: DEC-0068's two, v2 (HYP-0076, DEC-0086) and v3 (HYP-0079, DEC-0090)."""
    from wt.live.setups_live import GAP_TRIALS, MOM_TRIALS
    return (*GAP_TRIALS, *MOM_TRIALS)


# DEC-0078: the journal events the page's timeline shows, and the plan states that hold or wait on shares
GAP_TIMELINE = ("armed", "refuse_to_arm", "gap_primary", "entry_placed", "entry_not_placed", "entry_cancelled",
                "entry_filled", "partial_filled", "exit_signal", "stop_moved", "stop_move_failed", "trade_closed",
                "signal_blocked", "data_timeout", "loop_error", "protect_failed", "unprotected", "execution_stop",
                "adopted_orphan", "gap_day_done", "kill_state", "END_OF_DAY_NOT_FLAT", "session_end",
                "mom_day_block", "watch_blind")
GAP_LIVE_STATES = ("entry_working", "in_position", "exiting")
_CODE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def _code(x: Any) -> str | None:
    """A code the robot itself defines (a rule code, a reason, a why): lowercase words only, never free text."""
    return x if isinstance(x, str) and _CODE.fullmatch(x) else None


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else None


def gap_hunter_live(rows: list[dict[str, Any]], folder: Path, session: str | None,
                    latched: bool | None) -> dict[str, Any]:
    """DEC-0078: what Gap Hunter is doing, for its page. The day's pick and tier-2 symbols, the live position, each
    rule's state this minute, the session's timeline (a closed set of events, codes only, never a row's free
    text), closed trades with their DEC-0074 haircut R, the safety state and the rotation shadow's counts. PRIVATE
    data behind the owner's login: symbols and prices, never a setup name or a headline."""
    from wt.risk import cost_haircut, stop_rule
    GAP_TRIALS = _gap_trials()

    start = next((i for i, r in enumerate(rows)
                  if r.get("event") == "armed" and r.get("trial") in GAP_TRIALS and str(r.get("day")) == session),
                 len(rows)) if session else len(rows)
    today = rows[start:]
    armed = today[0] if today else None
    pick_row = next((r for r in reversed(today) if r.get("event") == "gap_primary"), None)
    names = next((r.get("names") for r in today if r.get("event") == "gap_names"          # HYP-0072 trading
                  or (r.get("event") == "rotation_shadow" and r.get("kind") == "names")), None)
    tier2 = [str(n[1]) for n in names if isinstance(n, list | tuple) and len(n) == 2] if isinstance(names, list) \
        else []
    rules_row = next((r for r in reversed(today) if r.get("event") == "gap_rules"), None)
    rules = []
    if rules_row and isinstance(rules_row.get("rules"), dict):
        for code, v in sorted(rules_row["rules"].items()):
            if _code(code) and isinstance(v, dict):
                rules.append({"rule": code, "why": _code(v.get("why")), "trigger": _num(v.get("trigger")),
                              "stop": _num(v.get("stop"))})
    # v2 (HYP-0076): the newest minute scan; its rank-1 candidate's m1 and m2 are the rules this minute
    scan_row = next((r for r in reversed(today) if r.get("event") == "mom_scan"), None)
    v2 = None
    if scan_row is not None:
        cands = [c for c in scan_row.get("candidates") or [] if isinstance(c, dict)]
        top = next((c for c in cands if c.get("rank") == min(x.get("rank") or 99 for x in cands)), None)
        if top is not None and not rules:
            for code in ("m1", "m2"):
                v = top.get(code)
                if isinstance(v, dict):
                    rules.append({"rule": code, "why": _code(v.get("why")), "trigger": _num(v.get("trigger")),
                                  "stop": _num(v.get("stop"))})
        block = next((r for r in reversed(today) if r.get("event") == "mom_day_block"), None)
        v2 = {"minute": scan_row.get("minute") if isinstance(scan_row.get("minute"), str) else None,
              "qualifying": scan_row.get("qualifying") if isinstance(scan_row.get("qualifying"), int) else None,
              "candidates": [{"rank": c.get("rank") if isinstance(c.get("rank"), int) else None,
                              "size": _num(c.get("size"))} for c in cands][:3],
              "entries": sum(1 for r in today if r.get("event") == "entry_filled"
                             and r.get("code") in ("m1", "m2")),
              "day_block": _code(block.get("why")) if block else None}
    timeline = []
    for r in today:
        e = r.get("event")
        if e in GAP_TIMELINE:
            timeline.append({"t": r.get("ts"), "event": e, "code": _code(r.get("code")),
                             "why": _code(r.get("why")) or _code(r.get("reason")) or _code(r.get("kind")),
                             "symbol": r.get("symbol") if isinstance(r.get("symbol"), str) else None,
                             "r": _num(r.get("R"))})
    position = None
    plans = folder / "plans"
    for f in sorted(plans.glob("*.json")) if plans.exists() else []:
        try:
            p = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(p, dict) or p.get("state") not in GAP_LIVE_STATES:
            continue
        raw_wt = p.get("wt")
        wt: dict[str, Any] = raw_wt if isinstance(raw_wt, dict) else {}
        position = {"symbol": p.get("symbol"), "code": _code(p.get("code")), "state": p.get("state"),
                    "origin": _code(p.get("origin")), "shares": p.get("filled_qty") or p.get("qty"),
                    "sold_at_target": p.get("partial_qty") or 0, "entry": _num(p.get("avg_entry")),
                    "trigger": _num(p.get("trigger")), "stop": _num(p.get("stop")),
                    "stop0": _num(p.get("stop0")) or _num(wt.get("stop0")) or _num(p.get("stop")),
                    "target": _num(wt.get("t1")) or _num(p.get("target"))}
        if p.get("state") != "entry_working":
            break                                       # a held position wins over a resting entry
    hc = {}
    try:
        hc = {h.trade_id: h for h in cost_haircut.haircuts(rows)[0]}
    except Exception:  # noqa: BLE001 - the haircut is a report; the page lives without it
        pass
    closed, seen = [], set()
    for r in rows:
        tid = str(r.get("trade_id"))
        if r.get("event") != "trade_closed" or r.get("trial") not in GAP_TRIALS or tid in seen:
            continue
        seen.add(tid)
        h = hc.get(tid)
        closed.append({"day": r.get("day"), "symbol": r.get("symbol"), "code": _code(r.get("code")),
                       "reason": _code(r.get("reason")), "r": _num(r.get("R")), "booked": bool(r.get("booked")),
                       "h1_r": round(h.h1_r, 4) if h else None, "h2_r": round(h.h2_r, 4) if h else None})
    rule = None
    try:
        rule = stop_rule.load("S")
    except Exception:  # noqa: BLE001
        pass
    counted = stop_rule.rs_of(rows, rule)          # the rule's own scope (DEC-0066 note of 2026-12-02)
    xs = sorted({str(r.get("code")) for r in rows if r.get("event") == "execution_stop" and r.get("new_latch")
                 and isinstance(r.get("code"), str) and re.fullmatch(r"X[1-9]", str(r.get("code")))}) \
        if latched else []
    # HYP-0072 trading journals `gap_names` and `rotation_live` (and `session_end.rotation`); the shadow its own rows
    rot_live = any(r.get("event") in ("gap_names", "rotation_live") for r in today)
    ev, key = ("rotation_live", "rotation") if rot_live else ("rotation_shadow", "rotation_shadow")
    shadow = next((r.get(key) for r in reversed(today) if r.get("event") == "session_end"), None)
    rot_names = len(tier2)
    rot_changes = sum(1 for r in today if r.get("event") == ev and r.get("kind") == "change")
    return {
        "as_of": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "heartbeat": {"session": session, "armed_at": armed.get("ts") if armed else None,
                      "last_row": rows[-1].get("ts") if rows else None, "rows_today": len(today),
                      "ended": any(r.get("event") == "session_end" for r in today)},
        "pick": None if pick_row is None else {
            "symbol": pick_row.get("symbol") if isinstance(pick_row.get("symbol"), str) else None,
            "rank": pick_row.get("rank"), "why": _code(pick_row.get("why")), "tier2": tier2[:8]},
        "rules": rules,
        "timeline": timeline[-60:],
        "position": position,
        "closed": closed[-30:],
        "safety": {"x_latched": xs,
                   "stop_rule": None if rule is None else {
                       "decision": rule.decision, "trades": len(counted), "sum_r": round(sum(counted), 4),
                       "max_loss_r": rule.cum_r_max_loss, "review_at": rule.review_at_trades,
                       "stop_date": rule.stop_date.isoformat()}},
        "rotation": {"names": rot_names, "changes": rot_changes, "live": rot_live,
                     "done": _code(shadow.get("done")) if isinstance(shadow, dict) else None},
        "v2": v2,
    }


def expected_windows(now: dt.datetime, sessions: dict[dt.date, Any], hours: int = 48) -> list[dict[str, str]]:
    """When the Mac should be publishing: from 07:30 ET (the routine is up) to close + 2 h, next 48 hours."""
    out = []
    for d, s in sorted(sessions.items()):
        start, end = et(d, "07:30"), s.close + dt.timedelta(hours=2)
        if end > now and start < now + dt.timedelta(hours=hours):
            out.append({"session": d.isoformat(), "start": start.astimezone(dt.UTC).isoformat(),
                        "end": end.astimezone(dt.UTC).isoformat()})
    return out


def v3_views(now: dt.datetime, *, runs: list[dict[str, Any]], sessions: dict[dt.date, Any], kill: bool,
             root: Path = ROOT, live: Path = DATA_DIR / "live", alert_dir: Path | None = None,
             deploy_dir: Path | None = None, audit_log: Path | None = None) -> dict[str, Any]:
    """The Wave 1a sections: risk, perf, blotter, sla, audit and the alert history (the digest is added in
    _publish, from the built snapshot). Each is built on its own: one that fails is left out (and named on
    stderr) without taking the others with it."""
    from wt.analytics import g2, ops_view, performance, risk_view, today_view
    from wt.ops import audit
    from wt.ops.alerts import ALERT_DIR
    today = now.astimezone(ET).date()
    journal = _read_jsonl(live / "journal.jsonl")
    out: dict[str, Any] = {}

    def section(name: str, build: Callable[[], Any]) -> None:
        try:
            out[name] = build()
        except Exception as e:  # noqa: BLE001 — one bad view must not take the others (or the publish) down
            print(f"v3 view {name} failed ({e.__class__.__name__}); left out", file=sys.stderr)

    def perf() -> dict[str, Any]:
        trades = g2.trades(journal)                       # once per trade_id; adopted orphans never count
        clean = {d for d, s in g2.sessions(journal).items() if s.clean}
        account = risk_view.load_account(live / "virtual_account.json")
        full = performance.curve(trades, start_equity=float((account or {}).get("start_equity") or 600.0),
                                 max_points=10**9)
        dd_pct, dd_r = performance.max_drawdown(full)      # on every trade, before thinning
        return {"stats": performance.stats(trades, session_days=clean), "sessions": len(clean),
                "min_trades": thresholds.MIN_TRADES_STATS, "min_sessions": thresholds.MIN_SESSIONS_SHARPE,
                "max_dd_pct": dd_pct, "max_dd_r": dd_r, "curve": performance.thin(full),
                "histogram": performance.histogram(trades),
                "band": {"available": False, "reason": "no expectation band until the DEC-0011 re-runs"}}

    def audit_section() -> dict[str, Any]:
        rows = audit.read(audit_log or audit.AUDIT)
        chain_ok, bad = audit.verify(rows)
        return {"chain_ok": chain_ok, "chain_bad_seq": bad, "rows": sum(1 for r in rows if "kind" in r),
                "bad_lines": sum(1 for r in rows if "_bad" in r),
                "events": ops_view.audit_trail(deploys=sorted((deploy_dir or STATE_DIR / "deploy").glob("*.json")),
                                               account=risk_view.load_account(live / "virtual_account.json"),
                                               runs=runs, alert_history=history(), audit_rows=rows)}

    def history() -> list[dict[str, Any]]:
        return _read_jsonl((alert_dir or ALERT_DIR) / "history.jsonl")

    section("risk", lambda: risk_view.view(today, risk_view.load_account(live / "virtual_account.json"), kill,
                                           root=root, va_path=live / "virtual_account.json"))
    section("perf", perf)
    section("blotter", lambda: ops_view.blotter(journal))
    section("today", lambda: today_view.view(journal, today, risk_view.load_account(live / "virtual_account.json")))
    section("sla", lambda: ops_view.sla(runs, today, sessions))
    section("audit", audit_section)
    section("alerts_history", lambda: ops_view.alert_log(history()))
    return out


def add_digest(snap: dict[str, Any], san: Sanitizer, now: dt.datetime, daily_dir: Path = OUT / "daily") -> None:
    from wt.analytics import ops_view
    try:
        d = ops_view.digest(ops_view.digest_metrics(snap), daily_dir, now.astimezone(ET).date())
    except Exception as e:  # noqa: BLE001 — as above: the digest is optional, the publish is not
        print(f"digest failed ({e.__class__.__name__})", file=sys.stderr)
        d = {"since": None, "items": []}
    snap["digest"] = san.apply(ALLOW["digest"], d)


def extras(now: dt.datetime, root: Path = ROOT) -> dict[str, Any]:
    from wt.ops import preflight
    from wt.ops.alerts import Alerts
    from wt.ops.heartbeat import last_runs, recent_runs, thin_runs
    from wt.ops.window import load_sessions
    # ADR 0005: this is the stocks desk's snapshot. Another desk's jobs and alerts belong to its own.
    from wt.core.desk import desk_of_alert
    from wt.ops.jobs import RETIRED_JOBS
    from wt.ops.schedule import JOBS

    def mine(job: object) -> bool:
        # A retired job (DEC-0036) is nobody's: its last heartbeat and runs must not be published as a stocks job's.
        if not isinstance(job, str) or job in RETIRED_JOBS:
            return False
        return (JOBS[job].desk if job in JOBS else "stocks") == "stocks"
    runs = [r for r in recent_runs() if mine(r.get("job"))]
    cutoff = (now - dt.timedelta(days=14)).isoformat()
    kill = root / "KILL"
    deploys = sorted((STATE_DIR / "deploy").glob("*.json"))
    last_deploy: dict[str, Any] = {}
    if deploys:
        try:
            d = json.loads(deploys[-1].read_text())
            last_deploy = {"to": str(d.get("to", ""))[:12], "rollback_tag": d.get("rollback_tag"),
                           "at": deploys[-1].stem, "smoke_ok": d.get("smoke_ok")}
        except (OSError, json.JSONDecodeError):
            pass
    sessions, _ = load_sessions(now, back=20, ahead=16)      # 14 days of SLA behind, 14 days of windows ahead
    try:
        views = v3_views(now, runs=runs, sessions=sessions, kill=kill.exists(), root=root)
    except Exception as e:  # noqa: BLE001 — a new view must never stop the publish the watchdog depends on
        print(f"v3 views failed ({e.__class__.__name__}); publishing without them", file=sys.stderr)
        views = {}
    gap: dict[str, Any] = {}
    try:
        gap = {"gap_hunter": gap_hunter_view()}
    except Exception as e:  # noqa: BLE001 — as the v3 views: a robot's panel never stops the publish
        print(f"gap hunter view failed ({e.__class__.__name__}); publishing without it", file=sys.stderr)
    last = {k: v for k, v in last_runs().items() if mine(k)}
    prev = next((r for r in reversed(runs) if r.get("job") == "dashboard"), None)
    if prev is not None:                # this run is the one collecting: show the previous, completed publish
        last["dashboard"] = {**prev, "detail": "previous publish"}
    else:
        last.pop("dashboard", None)
    return {
        "jobs": {"last": last, "runs": thin_runs([r for r in runs if str(r.get("started", "")) >= cutoff],
                                                 {j.name for j in JOBS.values() if j.interval_s})[-500:]},
        "alerts": {"firing": [{"key": k, "since": v.get("since"), "title": v.get("title")}
                              for k, v in sorted(Alerts().firing().items()) if desk_of_alert(k) == "stocks"],
                   "history": views.pop("alerts_history", None)},
        "kill": {"on": kill.exists(),
                 "since": dt.datetime.fromtimestamp(kill.stat().st_mtime, dt.UTC).isoformat() if kill.exists() else None,
                 "reason": None},              # the KILL file's note is the owner's free text: it stays local
        "deploy": last_deploy,
        "preflight": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in preflight.run_checks(root)],
        "expected_windows": expected_windows(now, sessions, hours=WINDOW_HORIZON_H),
        "series": {"forward": forward_series(), "paper": paper_series()},
        **views,
        **gap,
    }


def build(docs: dict[str, Any], extra: dict[str, Any], san: Sanitizer, run_id: str, now: dt.datetime) -> dict[str, Any]:
    raw = {**from_docs(docs), **extra}
    clean: dict[str, Any] = san.apply(ALLOW, raw)
    clean.update(schema=SCHEMA_ID, schema_version=SCHEMA_VERSION, run_id=run_id,
                 as_of=now.isoformat(timespec="seconds"), redaction="strict" if san.strict else "standard",
                 withheld=san.withheld, truncated=san.truncated)
    return clean


def validate(snapshot: dict[str, Any], schema_path: Path = SCHEMA_PATH) -> list[str]:
    import jsonschema
    schema = json.loads(schema_path.read_text()) if schema_path.exists() else to_schema()
    v = jsonschema.Draft7Validator(schema)
    return [f"{'/'.join(map(str, e.absolute_path))}: {e.message[:160]}" for e in v.iter_errors(snapshot)][:20]


# ---- signing and sending -------------------------------------------------------------------------------------------

def sign(body: bytes, secret: str, ts: int) -> str:
    return "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def send(body: bytes, url: str, secret: str, bypass: str | None, tries: int = 3,
         deadline: float | None = None, key_id: str | None = None) -> tuple[bool, str]:
    """POST the snapshot, retrying transient failures with backoff (2, 4, 8 ... s). `deadline` (time.monotonic()):
    never start a wait that would end after it, so a network drop can't run the job past its own limit."""
    last = ""
    for i in range(tries):
        ts = int(time.time())
        headers = {"content-type": "application/json", "x-wt-timestamp": str(ts),
                   "x-wt-signature": sign(body, secret, ts)}
        if kid := key_id or os.environ.get("DASHBOARD_KEY_ID"):
            headers["x-wt-key-id"] = kid             # this host's own key (ADR 0004), or the caller's; absent = "default"
        if bypass:
            headers["x-vercel-protection-bypass"] = bypass
        try:
            r = requests.post(url, data=body, headers=headers, timeout=SEND_TIMEOUT_S)
            if 200 <= r.status_code < 300:
                return True, f"HTTP {r.status_code}"
            last = f"HTTP {r.status_code}: {r.text[:160]}"
            if r.status_code in (400, 401, 403, 409, 413, 422):
                return r.status_code == 409, last          # 409: a newer snapshot is already stored; not an error
        except requests.RequestException as e:
            last = e.__class__.__name__
        wait = 2 ** (i + 1)
        if i == tries - 1 or (deadline is not None and time.monotonic() + wait + SEND_TIMEOUT_S > deadline):
            break
        time.sleep(wait)
    return False, last


# ---- main --------------------------------------------------------------------------------------------------------

def collect(root: Path = ROOT, out: Path = OUT) -> int:
    """Run the collector as a child process. Exit 0/1 both leave usable documents. A collector that overruns is
    killed and reported as COLLECT_TIMEOUT_CODE: the publish goes on with the last good documents instead of dying
    (a hung source once cost a 57-minute gap)."""
    try:
        r = subprocess.run([sys.executable, "scripts/status_dashboard.py", "--with-account", "--out", str(out)],
                           cwd=root, env={**os.environ, "PYTHONPATH": "src"}, capture_output=True, text=True,
                           timeout=COLLECT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return COLLECT_TIMEOUT_CODE
    return r.returncode


def load_docs(out: Path = OUT) -> dict[str, Any]:
    docs = {}
    for p in sorted((out / "docs").glob("*.json")):
        docs[p.stem] = safeio.read_json(p)
    return docs


PUBLISH_STATE = OUT / "publish_state.json"
COLLECT_TIMEOUT_S = 240.0         # the collector's own sources stop at 120 s; this is for a hung one
COLLECT_TIMEOUT_CODE = 124        # the exit code `timeout` uses
SEND_TIMEOUT_S = 20.0
SEND_TRIES = 7                    # backoff 2..64 s, bounded by PUBLISH_BUDGET_S
PUBLISH_BUDGET_S = 330.0          # under the dashboard job's 6-minute deadline (wt.ops.schedule)
ALERT_AFTER_FAILURES = 2          # one failed publish is noise; the second in a row fails the job (and alerts)
LOCK_WAIT_S = 60.0                # `make publish` while the 15-minute job runs: wait a little, then give way


def error_code(detail: str) -> str:
    """A fixed code for a send failure ("http_503", "network_ConnectTimeout"): never the response text."""
    m = re.match(r"HTTP (\d{3})", detail)
    if m:
        return f"http_{m.group(1)}"
    return "network_" + re.sub(r"[^A-Za-z0-9]", "", detail)[:40] if detail else "unknown"


def record_outcome(ok: bool, detail: str, now: dt.datetime, path: Path | None = None) -> dict[str, Any]:
    """Keep {last_attempt, last_ok, consecutive_failures, last_error_code} across runs. Never raises."""
    path = path or PUBLISH_STATE
    try:
        st: dict[str, Any] = json.loads(path.read_text())
    except (OSError, ValueError):
        st = {}
    st["last_attempt"] = now.isoformat()
    if ok:
        st.update(last_ok=now.isoformat(), consecutive_failures=0, last_error_code=None)
    else:
        st.update(consecutive_failures=int(st.get("consecutive_failures") or 0) + 1, last_error_code=error_code(detail))
    try:
        safeio.atomic_write(path, json.dumps(st, indent=1), path.parent)
    except OSError:
        pass
    return st


def health_url(ingest_url: str) -> str:
    return re.sub(r"/api/ingest/?$", "/api/health", ingest_url)


def read_health(url: str, bypass: str | None) -> tuple[dict[str, Any] | None, str]:
    """(/api/health's body, "") or (None, why)."""
    headers = {"x-vercel-protection-bypass": bypass} if bypass else {}
    try:
        h = requests.get(health_url(url), headers=headers, timeout=20).json()
    except (requests.RequestException, ValueError) as e:
        return None, f"health unreadable ({e.__class__.__name__})"
    return (h, "") if isinstance(h, dict) else (None, "health unreadable (not an object)")


def verify_stored(snap: dict[str, Any], url: str, bypass: str | None) -> tuple[bool, str]:
    """Read /api/health back and check it now serves this snapshot (run_id and as_of)."""
    h, why = read_health(url, bypass)
    if h is None:
        return False, why
    got = (h.get("snapshot_run_id"), h.get("snapshot_as_of"))
    want = (snap["run_id"], snap["as_of"])
    if got[0] != want[0]:
        return False, f"health serves run {got[0]} as of {got[1]}, expected {want[0]}"
    return True, f"health serves run {got[0]} as of {got[1]}"


def _nonempty_readable(p: Path) -> bool:
    try:
        return bool(p.read_text(encoding="utf-8", errors="replace").strip())
    except OSError:
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wt.ops.publish")
    ap.add_argument("--dry-run", action="store_true", help="build and validate, write the outbox, don't send")
    ap.add_argument("--no-collect", action="store_true", help="reuse the last collector documents")
    ap.add_argument("--verify", action="store_true", help="after sending, read /api/health back and check it")
    a = ap.parse_args(argv)
    from wt.ops.locks import job_lock
    with job_lock("publish", wait_s=LOCK_WAIT_S) as got:
        if not got:
            print("another publish is still running; not starting a second one")
            return 0
        rc = _publish(a)
    if not a.dry_run:
        webull_watch()
        gap_hunter_watch()
    return rc


def gap_hunter_watch() -> None:
    """Gap Hunter's watch from outside its process (wt.ops.gap_watch): not started, ended early, process gone, or
    up but not armed, in the session. Here because this job runs every 5 minutes in the trading window whatever the
    runner does. Never fails this job."""
    try:
        from wt.ops.gap_watch import run
        if fired := run():
            print(f"gap hunter watch: {', '.join(fired)}")
    except Exception as e:  # noqa: BLE001 - the dashboard must never fail over the Gap Hunter watch
        print(f"gap hunter watch: could not run ({e.__class__.__name__})")


def webull_watch() -> None:
    """The Webull pull's own watch (ADR 0011): no good read for too long pages once. Here because this job runs
    every 5 to 15 minutes whatever the pull does. Never fails this job."""
    try:
        from wt.webull.publish import watch
        if event := watch():
            print(f"webull watch: {event}")
    except Exception as e:  # noqa: BLE001 - the dashboard must never fail over the Webull watch
        print(f"webull watch: could not run ({e.__class__.__name__})")


def shadow_key_problem(env: dict[str, str] | None = None) -> str | None:
    """A shadow host must sign with its own key id: under the default key the dashboard takes its snapshots as the
    primary's and overwrites them (ADR 0004, PRIMARY_HOST). None when it is fine to send."""
    e = os.environ if env is None else env
    if e.get("WT_ROLE", "primary") == "shadow" and e.get("DASHBOARD_KEY_ID", "").strip() in ("", "default"):
        return ("shadow host without its own DASHBOARD_KEY_ID: not publishing (it would overwrite the primary's "
                "snapshot). Add DASHBOARD_KEY_ID to the vault and its key to the dashboard's DASHBOARD_INGEST_KEYS.")
    return None


def _publish(a: argparse.Namespace) -> int:
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    deadline = time.monotonic() + PUBLISH_BUDGET_S
    code = None
    if not a.no_collect:
        code = collect()
        if code not in (0, 1):
            print(f"collector failed with exit {code}; publishing the last good documents", file=sys.stderr)
    docs = load_docs()
    if not docs:
        print("no collector documents to publish", file=sys.stderr)
        return 2
    if code not in (None, 0, 1) and isinstance(docs.get("meta"), dict):
        docs["meta"] = {**docs["meta"], "exit_code": code}   # say so: the documents are from an earlier run
    env_file = os.environ.get("WT_ENV_FILE")
    if env_file and not _nonempty_readable(Path(env_file)):
        # Fail closed: without the secrets file the redactor would know no secret values to scrub.
        print(f"WT_ENV_FILE is set but {env_file} is missing, unreadable or empty: not publishing", file=sys.stderr)
        return 2
    secrets = safeio.env_secret_values([Path(env_file)] if env_file else [ROOT / ".env"])
    redact = safeio.Redactor(secrets | safeio.secret_env_values())
    leak = LeakIndex(corpus_files(), cache=OUT / "cache")
    san = Sanitizer(redact, leak if leak.available else None, strict=not leak.available)
    run_id = now.strftime("%Y%m%dT%H%M%SZ") + "-" + hashlib.sha1(os.urandom(8)).hexdigest()[:6]
    snap = build(docs, extras(now), san, run_id, now)
    add_digest(snap, san, now)
    problems = validate(snap)
    if problems:
        print("snapshot failed schema validation:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    body = json.dumps(snap, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(body) > MAX_BODY:
        print(f"snapshot is {len(body)} bytes, over the {MAX_BODY} cap", file=sys.stderr)
        return 2
    if len(body) > BUDGET:
        print(f"warning: snapshot is {len(body)} bytes, over the {BUDGET} budget (the page gets slow)", file=sys.stderr)
    (OUT / "outbox").mkdir(parents=True, exist_ok=True)
    safeio.atomic_write(OUT / "outbox" / "snapshot.json", body.decode(), OUT)
    print(f"snapshot {run_id}: {len(body)} bytes, redaction={snap['redaction']}, withheld={snap['withheld']}")
    if a.dry_run:
        return 0
    url, secret = os.environ.get("DASHBOARD_INGEST_URL"), os.environ.get("DASHBOARD_INGEST_SECRET")
    if (why := shadow_key_problem()) is not None:
        print(why, file=sys.stderr)
        return 2
    if not url or not secret:
        print("DASHBOARD_INGEST_URL / DASHBOARD_INGEST_SECRET not set: not sending (run provision_secrets.sh)")
        return 0
    bypass = os.environ.get("VERCEL_AUTOMATION_BYPASS_SECRET")
    ok, detail = send(body, url, secret, bypass, tries=SEND_TRIES, deadline=deadline)
    st = record_outcome(ok, detail, now)
    if ok:
        from wt.ops import hc
        hc.heartbeat(f"published run {run_id}")      # this host is up and its snapshots arrive (wt.ops.hc)
    print(f"sent: {ok} ({error_code(detail) if not ok else detail}); consecutive failures {st['consecutive_failures']}")
    if ok and a.verify:
        good, why = verify_stored(snap, url, bypass)
        print(f"verify: {'ok' if good else 'FAILED'}: {why}")
        return 0 if good else 1
    if not ok and st["consecutive_failures"] < ALERT_AFTER_FAILURES:
        print("first failure in a row: not failing the job yet (the next one alerts)")
        return 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
