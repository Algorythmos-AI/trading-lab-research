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
