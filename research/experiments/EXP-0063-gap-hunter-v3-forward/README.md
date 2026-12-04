# EXP-0063: Gap Hunter v3, a switch-on count and the forward paper trial

The experiment for HYP-0079 (DEC-0090). It has two parts. The frozen configuration is `config.yaml`.

## Why

v2 (HYP-0076) made no entry in about 2 sessions: its scan listed a candidate in about 2% of minutes in EXP-0061, and
its leader check failed every minute of 2026-12-03. DEC-0090 loosens the rule as a new trial. Before v3 trades, part 1
asks whether the looser rule triggers at all, and not too often. Part 2 is the trial itself.

## Part 1: a counts-only replay, before the switch-on

- `scripts/replay_check_v2.py --rules v3` over the whole market for the last 40 sessions, with EXP-0061's
  approximations.
- It counts candidate minutes, m1 and m2 triggers, vetoes, and **triggered entries**: triggers that pass every veto
  and the size check, under the 4-a-day and 2-per-name caps (the exact definition is in `config.yaml`).
- It computes no exit, R or P&L, and keeps no symbol.
- **Go rule:** at least 8 triggered entries in the 40 sessions, and at most 4 on any one day.
- **Ladder, fixed in advance.** If step 1 (HYP-0079 `config_a`) fails, step 2 (`config_b`: change at least +15%,
  relative volume at least 3×, room 1R) is run once (`--rules v3b`). The first step that passes is switched on. If
  neither passes, nothing is switched on. More than 60 triggered entries is reported to the owner before the
  switch-on.
- A dated note here then adds the SHA, the 40 sessions' dates, the counts (`results.json`, counts and codes only)
  and the step chosen. DEC-0090 gets a matching dated note.

## Part 2: the forward paper trial

- From the first session the v3 code runs on the host after DEC-0090 is accepted and part 1 has passed.
- Every session reports counts only: candidate minutes, triggers, entries, fills, size factors, and the per-name
  sole-blocker notes `sole_<code>` (v3) and `v2_sole_<code>` (v2's rules, kept as counts-only notes).
- **No R is read before 30 closed trades and 20 sessions.** Then the measure is HYP-0079's: mean R per closed trade
  with a session bootstrap.
- The stop rule is DEC-0066 section 4, counted on HYP-0079's trades only, from the switch-on date.

## What it is not

- **Not a tuning run.** Part 1 picks between two configurations registered here, by counts, once. No other value may
  change on its result.
- **Not blind.** See DEC-0090 "Disclosure".

## Reports

Counts, reason codes and ids only. Never a symbol, a price, a headline or a setup name (AGENTS.md, "Data classes").

## Dated notes

### 2026-12-04: part 1 ran once; step 1 passes the go rule

- **Code.** `integration` at 51ce435e (the v3 code, #809), with `scripts/replay_fire.py` brought into line with
  `config.yaml`'s `triggered_entry` in the switch-on pull request (below). The driver is `scripts/replay_fire.py
  run --rules v3`, which reuses `scripts/replay_check_v2.py`'s replay plumbing; `config.yaml` names the latter.
- **Sessions.** The 40 market sessions 2026-10-08 to 2026-12-03, the last full session before the run.
- **Counts** (`results.json`, counts and codes only):
  - 86 triggered entries; at most 4 on any one day; 36 of 40 sessions with one or more
    (sessions by entries: 0: 4, 1: 8, 2: 15, 3: 4, 4: 9);
  - by trigger: m1 19, m2 67; by rank: 78 rank 1, 8 rank 2;
  - by size factor: 1.0 14, 0.5 72;
  - candidate minutes 4,210 of 7,200 scanned; the 4-a-day cap stopped 589 candidate minutes.
- **Go rule met at step 1** (`config_a`). Step 2 is not run. 86 is above `report_over` (60), so the counts were
  reported to the owner before the switch-on (DEC-0090 note of 2026-12-04).
- **How the run went, in full.** A first run was started with a one-position hold of 10 minutes, which
  `triggered_entry` does not register. It was stopped before any session's output was read, the script was
  corrected (repeat triggers in a name within 5 minutes count once; no one-position limit), and the run was made
  again from the start. In that run, 2026-12-02 and 2026-12-03 failed in the parallel run with a RuntimeError (no
  output written) and were run again alone with the same code; the other 38 sessions were not run again.
- No exit, R or P&L was computed or read.
