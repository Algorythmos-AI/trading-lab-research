# EXP-0065: Gap Hunter v3's entries, from signal to fill

A counts-only measurement under DEC-0090. For v3's first 10 armed sessions it follows each trigger to an order and a
fill, and measures the entry's cost against the risk it takes. The frozen configuration is `config.yaml`.

## Why

EXP-0063 part 1 counted 86 triggered entries in 40 sessions, but it reads triggers from one-minute bars and
approximates quotes. Gap Hunter's live record so far is 0 fills: two orders on 2026-11-27 expired unfilled and one
signal on 2026-12-02 was blocked on spread and quote age. At least 63 of the 86 replay entries fall before 09:30, when spreads
are widest, and 72 are at half size, so a spread of a few cents is a large part of the risk. This record says in
advance how the gap between triggers and fills is measured and what counts as a problem, before any v3 session runs.

## What it is not

- **Not a change of v3.** No rule, size, limit, exit or stop changes because of it. A flag is a reason to write a new
  record, decided by the owner.
- **Not P&L.** It reads the entry leg only: no exit, no trade R and no result of any trade. The entry's shortfall in
  R (`slip_r`) is the same execution fact EXP-0063 part 2 lists; it is part of a trade's cost, not its outcome.
- **Not a trial.** It adds nothing to `config/trial_registry.yaml`.

## Disclosure (what was seen before this record)

- Gap Hunter's live journal counts for every session to 2026-12-04 (events and order counts; no fills exist).
- EXP-0063 part 1's counts (`results.json`).
- DEC-0090's disclosure: the source trader's per-name results for 2026-12-02 and 2026-12-03.
- Not seen: any result of v3, live or replayed. No v3 session has run.
