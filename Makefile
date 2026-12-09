# Trading Lab Research tasks. `make` (or `make help`) lists them.
# The live checkout (~/trading) changes only through `make deploy` (added with the runtime safety net);
# develop in a worktree under ~/trading-wt/ with its own .venv.

SHELL := /bin/bash
PY ?= .venv/bin/python
export PYTHONPATH := src
export PYTHONDONTWRITEBYTECODE := 1

# Modules held to `mypy --strict`. New safety and ops modules join this list in the PR that adds them.
TYPED_MODULES := src/wt/scanner/momentum.py src/wt/research/b_audit.py src/wt/research/b_exec_audit.py src/wt/lab/__init__.py src/wt/lab/focus.py src/wt/lab/tiers.py src/wt/lab/probe.py src/wt/lab/tape.py src/wt/lab/manifest.py src/wt/lab/recorder.py src/wt/lab/archive.py src/wt/lab/afterclose.py src/wt/lab/read.py src/wt/webull/__init__.py src/wt/webull/client.py src/wt/webull/pull.py src/wt/webull/journal.py src/wt/webull/publish.py src/wt/webull/treehash.py \
                 src/wt/ops/alerts.py src/wt/ops/private_text.py src/wt/ops/schedule.py src/wt/ops/locks.py src/wt/ops/window.py \
                 src/wt/ops/heartbeat.py src/wt/ops/preflight.py src/wt/ops/jobs.py src/wt/ops/migrate.py \
                 src/wt/ops/agents.py src/wt/ops/deploy.py src/wt/ops/ci.py src/wt/risk/stop_rule.py src/wt/risk/execution_stops.py src/wt/risk/cost_haircut.py src/wt/core/safety.py src/wt/core/ids.py \
                 src/wt/brokers/base.py src/wt/brokers/sim.py src/wt/brokers/alpaca_paper.py src/wt/risk/pretrade.py \
                 src/wt/oms/manager.py src/wt/oms/multi.py src/wt/oms/watched.py src/wt/risk/virtual_account.py src/wt/ops/publish.py src/wt/brokers/alpaca_read.py src/wt/ops/evidence.py src/wt/ops/visibility.py \
                 src/wt/research/manifest.py src/wt/research/method.py src/wt/research/trials.py src/wt/research/registry.py \
                 src/wt/research/signal_record.py src/wt/research/exp0034_outcome.py src/wt/research/exp0034_read.py \
                 src/wt/ops/thresholds.py src/wt/analytics/g2.py src/wt/analytics/b_replay.py src/wt/analytics/funnel_reasons.py src/wt/analytics/s_agreement.py src/wt/risk/mandate.py src/wt/scanner/explain.py \
                 src/wt/ops/dashguard.py src/wt/ops/drill.py src/wt/brokers/cancel_only.py src/wt/ops/host.py \
                 src/wt/ops/units.py src/wt/ops/hc.py src/wt/ops/econ_calendar.py src/wt/core/ledger.py src/wt/ops/r2.py src/wt/ops/lease.py \
                 src/wt/options/bs.py src/wt/options/longopt.py src/wt/options/live.py src/wt/options/levels.py src/wt/options/rules.py src/wt/options/edition.py src/wt/options/intraday.py \
                 src/wt/options/regime.py src/wt/options/setups.py src/wt/options/chain.py src/wt/options/session.py \
                 src/wt/live/scan_s.py src/wt/live/setups_live.py src/wt/ops/backup.py src/wt/brokers/shadow.py src/wt/analytics/performance.py src/wt/analytics/forward_book.py src/wt/analytics/funnel_agreement.py src/wt/scanner/gap_hunter.py src/wt/scanner/quality.py \
                 src/wt/analytics/risk_view.py src/wt/analytics/ops_view.py src/wt/ops/audit.py src/wt/ops/control.py \
                 src/wt/core/desk.py src/wt/data/news_archive.py src/wt/scanner/edgar_catalyst.py src/wt/data/edgar_roles.py src/wt/research/exp0057.py src/wt/research/exp0058.py \
                 src/wt/brokers/alpaca_options_paper.py src/wt/oms/options.py src/wt/risk/options_guard.py \
                 src/wt/live/runner_o.py src/wt/live/runner_s.py src/wt/options/review.py \
                 src/wt/options/clone_site.py \
                 src/wt/options/dryrun.py src/wt/options/variants.py src/wt/options/exp0037.py \
                 src/wt/options/pipeline_check.py src/wt/research/external_posts.py \
                 src/wt/options/shadow.py src/wt/options/arms_verdict.py src/wt/options/shadow2.py src/wt/options/time_mid_verdict.py \
                 src/wt/options/trail_next.py src/wt/options/opening_range.py src/wt/options/trail_next_verdict.py \
                 src/wt/options/or_reclaim_verdict.py \
                 src/wt/owner/positions.py src/wt/data/feeds.py src/wt/ops/keys_check.py \
                 src/wt/options/select.py src/wt/options/select_stage2.py src/wt/options/select_fetch.py \
                 src/wt/options/radar_candidates.py src/wt/options/universe.py src/wt/options/radar_select.py \
                 src/wt/options/select_status.py src/wt/options/clone_names.py
JOB_PATH := /opt/homebrew/bin:$(HOME)/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin

.DEFAULT_GOAL := help
.PHONY: seed-vm help bootstrap research-index lint typecheck restricted test ci hooks status gate deploy rollback migrate-state sync-ml preflight publish-verify \
        uninstall-agents lease-break \
        watchdog-drill feed-watch-drill feed-agreement feed-agreement-recheck feed-agreement-summary feed-agreement-edition dashboard-deploy vm-deploy \
        agents-diff install-trading-agents install-dashboard-agent publish schema kill unkill reset-latch reset-latch-s evidence visibility keys-check

help: ## List the tasks
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | sort

bootstrap: ## Create .venv from the lockfile (Python 3.12)
	uv venv --python 3.12 .venv
	uv pip install --require-hashes --python $(PY) -r requirements.lock.txt
	@if [ -f requirements-dev.lock.txt ]; then uv pip install --require-hashes --python $(PY) -r requirements-dev.lock.txt; fi

lint: ## Ruff, bug-class rules (see pyproject.toml)
	$(PY) -m ruff check .

typecheck: ## mypy --strict on the typed modules
	@if [ -z "$(strip $(TYPED_MODULES))" ]; then echo "typecheck: no typed modules yet"; \
	else $(PY) -m mypy --strict $(TYPED_MODULES); fi

test: ## Unit tests
	$(PY) -m pytest

restricted: ## No restricted or runtime path is tracked (the pre-commit hook's pattern; CI runs it on every commit of a PR)
	$(PY) scripts/check_restricted_paths.py

ci: lint typecheck restricted test ## Everything CI runs

hooks: ## Install the pre-commit hooks (gitleaks, restricted paths, ruff)
	pre-commit install

# ---- operations on the live checkout (~/trading). Every command that changes it goes through the deploy gate. ----

status: ## What's going on: kill switch, last job runs, firing alerts, preflight, repository visibility
	$(PY) -m wt.ops.jobs status
	@$(PY) -m wt.ops.visibility status

visibility: ## Ask GitHub now whether the repository is private, record it, and page if that changed (needs gh)
	$(PY) -m wt.ops.visibility check

gate: ## Is it safe to change the live checkout right now? (no job running, outside the trading night)
	$(PY) -m wt.ops.deploy gate

deploy: ## Gate; main's tip (or SHA=...) if green; fast-forward, migrate, sync venv, smoke (rolls back on failure). STAGE=1: full tests first
	$(PY) -m wt.ops.deploy deploy $(if $(SHA),--sha $(SHA),) $(if $(STAGE),--stage,)

research-index: ## Every experiment with its decision, span, data hash, result hash and the commit that added it
	@$(PY) scripts/research_index.py

rollback: ## Back to a runtime-* tag: make rollback TAG=runtime-YYYYMMDD-N
	@test -n "$(TAG)" || (echo "usage: make rollback TAG=runtime-YYYYMMDD-N" && exit 2)
	$(PY) -m wt.ops.deploy rollback $(TAG)

migrate-state: ## Move runtime files from tracked paths into var/ (gated, lossless)
	$(PY) -m wt.ops.deploy migrate

sync-ml: ## Finish an ML environment the deploy built but could not swap in (the deploy's pages name this)
	$(PY) -m wt.ops.deploy sync-ml

preflight: ## Run every job's preflight as its scheduler would (launchd's minimal environment; the unit's on Linux)
	@if [ "$$(uname)" = Linux ]; then for j in routine paper-s forward weekly; do echo "== $$j"; \
	  WT_HOST=systemd PYTHONPATH=src $(PY) -m wt.ops.jobs run $$j --preflight-only || status=1; done; \
	  echo "== host"; WT_HOST=systemd PYTHONPATH=src $(PY) -m wt.ops.preflight || status=1; exit $${status:-0}; \
	else for j in routine paper-s forward weekly; do echo "== $$j"; \
	  env -i HOME="$(HOME)" PATH="$(JOB_PATH)" /bin/zsh deploy/run_job.sh $$j --preflight-only || status=1; done; \
	  exit $${status:-0}; fi

uninstall-agents: ## OWNER: stop and remove every com.wt.* launchd agent (the Mac stops running jobs; cutover, plan v7)
	$(PY) -m wt.ops.agents uninstall

lease-break: ## OWNER: expire a primary lease now (after a host that held it is gone for good): make lease-break LEASE=paper-s or LEASE=paper-o (no LEASE: the retired QQQ rule's, DEC-0069)
	$(PY) -m wt.ops.lease break $(LEASE)

agents-diff: ## Which installed launchd agents differ from the code
	$(PY) -m wt.ops.agents diff

install-trading-agents: ## OWNER: (re)install the com.wt.* trading agents (gated; outside the trading window)
	$(PY) -m wt.ops.agents install --trading

install-dashboard-agent: ## Install the 15-minute dashboard publisher (com.wt.dashboard; not a trading job)
	$(PY) -m wt.ops.agents install --dashboard

publish: ## Collect, sanitize and publish the dashboard snapshot now (DRY_RUN=1 to only build it)
	$(PY) -m wt.ops.publish $(if $(DRY_RUN),--dry-run,)

publish-verify: ## Publish now, then read /api/health back and check it serves this snapshot
	$(PY) -m wt.ops.publish --verify

seed-vm: ## From the Mac: copy runtime state to the GCP host and verify it (APPLY=1 also swaps it in; cutover v2)
	APPLY=$(APPLY) SRC=$(or $(SRC),$(HOME)/trading) deploy/gcp/bin/wt-seed-vm

watchdog-drill: ## Two real DRILL pages through the production watchdog path (late, then recovered); no state touched
	$(PY) -m wt.ops.drill

feed-watch-drill: ## Offline: the feed watch's real tick on in-memory state, late then recovered; prints both pages, sends nothing
	cd dashboard && pnpm exec vitest run test/feed-watch-drill.test.ts

# The feed agreement (docs/runbooks/feed-agreement.md): IEX against SIP for the Options board, one finished session at a
# time. Read-only GETs; reports go to the git-ignored var/feed-agreement/. Nothing is sent anywhere. DAY, EDITION and
# BUDGET_S reach the recipes as environment variables (make exports command-line variables) and are always quoted; DAY
# is checked against YYYY-MM-DD first. The env file is read by Node's --env-file parser, never sourced as shell.
export ENV_FILE ?= .env
FA_DAY_OK = [[ "$$DAY" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$$ ]] || { echo "usage: DAY=YYYY-MM-DD"; exit 2; }
feed-agreement: ## (Paused, DEC-0064) After a session: replay the board on IEX and on SIP bars and compare: make feed-agreement DAY=YYYY-MM-DD EDITION=<file> [BUDGET_S=120] [ENV_FILE=.env]
	@echo "paused: IEX is paused (DEC-0064 point 10), so the feed agreement asks nothing. See docs/runbooks/feed-agreement.md." >&2; exit 3

feed-agreement-recheck: ## (Paused, DEC-0064) Once, the day after the first session: fetch a reported day again and count the units whose word changed: make feed-agreement-recheck DAY=YYYY-MM-DD EDITION=<file>
	@echo "paused: IEX is paused (DEC-0064 point 10), so the feed agreement asks nothing. See docs/runbooks/feed-agreement.md." >&2; exit 3

feed-agreement-summary: ## The feed agreement's reading over the sessions run so far (5 of one engine label needed)
	node dashboard/scripts/feed-agreement.mjs --summary

feed-agreement-edition: ## On the console Mac, between the close and 21:52 UTC: save that session's options edition: make feed-agreement-edition DAY=YYYY-MM-DD [ENV_FILE=.env]
	@$(FA_DAY_OK); node --env-file-if-exists="$$ENV_FILE" dashboard/scripts/feed-agreement.mjs --save-edition --day "$$DAY"

keys-check: ## Offline: which Alpaca key names the shell and .env set, and which pair Python tools use (names only, never a value)
	@$(PY) -m wt.ops.keys_check $${KEYS_ENV_FILE:+--env-file "$$KEYS_ENV_FILE"}

dashboard-deploy: ## OWNER: deploy origin/main's dashboard to production from a clean worktree, stamped with its commit
	@set -e; git fetch --quiet origin main; sha=$$(git rev-parse origin/main); tmp=$$(mktemp -d); \
	git worktree add --quiet --detach "$$tmp/wt" "$$sha"; \
	trap 'git worktree remove --force "$$tmp/wt" >/dev/null 2>&1 || true; rm -rf "$$tmp"' EXIT; \
	mkdir -p "$$tmp/wt/dashboard/.vercel" && cp dashboard/.vercel/project.json "$$tmp/wt/dashboard/.vercel/"; \
	cd "$$tmp/wt/dashboard" && vercel deploy --prod --yes --build-env BUILD_SHA="$$sha" && \
	short=$$(printf %.12s "$$sha"); echo "deployed $$short; /api/health should now report version $$short"

schema: ## Regenerate the dashboard contract: snapshot.schema.json (from ALLOW), thresholds.gen.ts, market-calendar.json, the Engineering manifest, and the TS types
	$(PY) -c "import json; from wt.ops.publish import to_schema, SCHEMA_PATH; SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True); SCHEMA_PATH.write_text(json.dumps(to_schema(), indent=2) + '\\n')"
	$(PY) -c "import json; from wt.ops.gap_live import to_schema, SCHEMA_PATH; SCHEMA_PATH.write_text(json.dumps(to_schema(), indent=2) + '\\n')"
	$(PY) scripts/gen_thresholds_ts.py
	$(PY) scripts/build_market_calendar.py
	$(PY) scripts/gen_engineering_manifest.py
	@if [ -d dashboard/node_modules ]; then cd dashboard && pnpm -s gen:types; else echo "dashboard/node_modules missing: run pnpm install, then make schema again for the TS types"; fi

# The Mac's cloudflared client pin: 2026.6.0+ ignores Access service tokens (cloudflare/cloudflared#1673).
VM_CLOUDFLARED_VERSION := 2026.5.1

vm-deploy: ## OCI host only, through its Access tunnel (the GCP host is deployed from an IAP session with wt-deploy: docs/runbooks/gcp-host.md): make vm-deploy [VERB=gate|status|preflight|deploy|units-diff]
	@v=$$($${CLOUDFLARED:-cloudflared} --version 2>/dev/null | awk '{print $$3}'); \
	if [ "$$v" != "$(VM_CLOUDFLARED_VERSION)" ]; then \
	  echo "cloudflared $$v on this Mac; vm-deploy needs $(VM_CLOUDFLARED_VERSION) (set CLOUDFLARED=/path/to/it; see docs/runbooks/oci-host.md)"; exit 2; fi; \
	set -a; . ./.env; set +a; \
	: "$${VM_SSH_HOST:?VM_SSH_HOST missing from .env}" "$${CF_ACCESS_CLIENT_ID:?}" "$${CF_ACCESS_CLIENT_SECRET:?}"; \
	ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 -i "$${VM_DEPLOY_KEY:-$$HOME/.ssh/wt-deploy}" \
	  -o ProxyCommand="$${CLOUDFLARED:-cloudflared} access ssh --hostname %h --id $$CF_ACCESS_CLIENT_ID --secret $$CF_ACCESS_CLIENT_SECRET" \
	  "wt@$$VM_SSH_HOST" "$${VERB:-status}"

kill: ## Stop new entries (exits keep being managed): make kill [DESK=s|options] REASON="..." (no DESK: the root file, every desk)
	@case "$(DESK)" in \
	  ""|stocks) f=KILL; d=root;; \
	  s|S) f="$${WT_STATE:-var}/smallcap/KILL"; d=s;; \
	  options) f="$${WT_STATE:-var}/options/KILL"; d=options;; \
	  *) echo "unknown DESK=$(DESK): use DESK=s (Gap Hunter), DESK=options, or no DESK for the root KILL file" >&2; exit 2;; \
	esac; mkdir -p "$$(dirname "$$f")"; \
	printf '%s\n' "$${REASON:-paused by make kill} ($$(date '+%Y-%m-%d %H:%M %Z'))" > "$$f" && echo "$$d KILL switch ON ($$f)" && cat "$$f" || exit 1; \
	$(PY) -m wt.ops.audit kill_on "$$d" || echo "audit log not written" >&2

unkill: ## Allow entries again: make unkill [DESK=s|options] (no DESK: the root file, which every desk reads)
	@$(PY) -m wt.ops.control unkill $(DESK)

reset-options-latch: ## OWNER: clear an options clone latch: make reset-options-latch KIND=day|week|drawdown REASON="..."
	@PYTHONPATH=src $(PY) -m wt.live.runner_o reset-latch "$(KIND)" "$(REASON)"

reset-latch: ## OWNER: clear the retired QQQ rule's virtual-account latch (DEC-0069: nothing trades it now): make reset-latch REASON="why"
	@$(PY) -m wt.ops.control reset-latch "$(REASON)"

reset-latch-s: ## OWNER: clear Gap Hunter's latch (stop rule or execution stop: name the new record): make reset-latch-s REASON="DEC-NNNN: why"
	@$(PY) -m wt.ops.control reset-latch-s "$(REASON)"

evidence: ## Show what the weekly evidence PR would commit (DRY_RUN is the default here)
	$(PY) -m wt.ops.evidence --dry-run
