# EXP-0062: SEC filings as Gap Hunter v2's fresh news, in shadow

A counts-only experiment under DEC-0089 (ACCEPTED on 2026-12-04). For 20 armed sessions, each scan before 09:30 that has no candidate also
asks SEC's submissions data whether a news filing landed in rule d's 24 hours, and journals how its answer compares
with the answer of DEC-0081's store. The frozen configuration is `config.yaml`.

## What it is not

- **Not a change of rule d.** v2 keeps trading on the store's answer for the whole span.
- **Not P&L.** No price after the scan, no exit and no result of any name is read.
- **Not a trial.** It adds nothing to `config/trial_registry.yaml`.

## Why

DEC-0089 "Why": the store lags the wires by hours and publishes in batches, so before 09:30 it mostly sees the previous
day's news. This experiment measures how much an SEC reading would change that, before any record proposes to use it.

## 2026-12-04: span under Gap Hunter v3 (DEC-0090, proposed)

From v3's switch-on, the span counts the sessions HYP-0079 is armed, and `news_sole` is read from v2's counts-only
`v2_*` notes. The 20-session count carries on across the switch. `config.yaml` is unchanged (DEC-0089, dated note of
2026-12-04).
