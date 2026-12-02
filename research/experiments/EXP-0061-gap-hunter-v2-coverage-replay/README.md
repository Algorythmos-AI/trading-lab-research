# EXP-0061: Gap Hunter v2 coverage replay

A counts-only check of Gap Hunter v2's scan and entry triggers, run before v2 trades its first paper session. It asks
whether the v2 code reproduces what it was described from. It uses the method's 2026 traded names, the same sample
behind HYP-0076, DEC-0086 and its amendment DEC-0088 (being written in the pull request "DEC-0088 amends Gap Hunter
v2"). The frozen configuration is `config.yaml`.

## Why

DEC-0086 turned the method's pre-market momentum rules into code, and EXP-0059 will judge that code in paper. Before
the first session, this check asks a narrower question: on the days the trader traded, would v2 have seen his name?
For each name it asks whether v2 would have qualified it, ranked it, and had its trigger live. When the answer is no,
it records the rule that said no. A rule that fails on most of his own names is a bug or a misreading, so it is found
here and not after weeks of paper sessions.

## What it is not

- **Not P&L.** No exit is simulated, and no R or profit is computed for v2. The trader's own win, loss and exit fields
  are dropped when the file is loaded and never joined. AGENTS.md rule 2 holds because this record is registered
  before any run, the smoke day included.
- **Not a tuning run.** Only mechanical bug fixes may follow from it, such as a wrong unit, a wrong basis or a
  misread field. No threshold may change because of it, because this is the sample the thresholds were described from.
- **Not a trial.** It adds nothing to `config/trial_registry.yaml`.

## How

`scripts/replay_check_v2.py` drives v2's own pure functions without changing them:

- the scan's rules and ranking (`wt.scanner.momentum`);
- the minute reader (`wt.live.scan_s.MomScanner` and its helpers);
- the entries and vetoes (`wt.live.setups_live.mom_signal`).

It serves them a session rebuilt from the consolidated tape (SIP), as of a replay clock (`wt.live.replay`). The
approximations are listed in `config.yaml`:

- the candidate set stands in for the whole-market snapshot;
- quotes come in two passes;
- the trigger is read from the bar.

Every v2 call goes through one small adapter block in the script, so the amended functions of DEC-0088 can replace
the current ones with a small change.

## Run

It runs once, on the final integration SHA, after the DEC-0088 and v2 execution pull requests merge. A dated note
here then adds:

- the SHA;
- the date;
- the request count and runtime;
- `results.json`, which holds counts and codes only.

Before that, `--live-check 2026-12-01` runs one session as a plumbing check. Its counts are not part of the result,
and its cache is deleted before the full run.

## Reports

Reports carry counts, reason codes and ids only. They never carry a symbol, a price, a headline, a setup name or any
of the trader's result fields (AGENTS.md, "Data classes").
