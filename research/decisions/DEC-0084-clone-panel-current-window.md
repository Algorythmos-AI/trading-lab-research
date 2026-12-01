# DEC-0084: the clone's published review counts the current trial window only, as counts

- **Status: PROPOSED on 2026-12-01.** The owner chose this option ("current window only") on 2026-12-01. It becomes
  ACCEPTED when the owner merges its pull request, and takes effect with the release that carries it.
- **Evidence:** the 2026-12-01 audit (code reading and record counts). No P&L, R-multiple, exit price or exit reason
  was read for this record.
- **Kind:** a reporting fix in what the options clone publishes to the dashboard (`src/wt/options/clone_site.py`).
  It changes no rule: no setup, gate, contract choice, size, stop, target, latch or frozen config, and no trial's
  thresholds (30 trades and 20 sessions, DEC-0030). The nightly review (`scripts/options_clone_review.py`) is not
  changed.
- **Desks:** the options clone only.

## What happened

The clone publishes, every few minutes, a `setups` block that the Research page's programme panel reads
("Toward the verdict: N of 30 trades · M of 20 sessions"). It was computed with `review.review(done)` over every
closed clone trade since the first session, with no rule window. The nightly review counts each record's window
separately (`review.in_window`: old, cap15, spread5, no_oi, qqq), because each later record asks for a fresh 30 trades
and 20 sessions inside its own window (DEC-0039; DEC-0058 for the current window, EXP-0040).

So on 2026-11-30 the panel showed 31 trades over 18 sessions: the host's alert history lists 31 clone entries on 18
distinct dates since 2026-10-21, every window together. Two consequences:

- The block also carried outcome figures for that pooled set (win rate, mean return on premium, totals, drawdown,
  exit mix), and the pool includes the trades of the window now running. See DEC-0058 for what that window may
  publish before its report.
- When the pooled count reached 20 sessions, the panel would have turned to "Falsified" or "Passes its test" for a
  set of trades no record registered.

## What changes

- `review.CURRENT = "qqq"` names the window now running, next to `review.WINDOWS`. A later record that opens a new
  window changes this one constant.
- The clone publishes `setups` only for trades inside `review.CURRENT`, and only as counts: `hyp`, `trades`,
  `sessions`, `unresolved`, and `verdict` fixed at `none`. Every outcome figure is left out (the schema already
  makes them optional; the dashboard shows a dash, and the Paper page's cross-check reports "not comparable").
- The programme panel says "Current trial window" instead of "Toward the verdict".
- The verdict for a window is read from its report, written by the nightly review once its bars are met; the
  dashboard never derives one.

## What does not change

- The trades, plans, journal and nightly review files; the daily clone document's list of the day's trades.
- Any trading behaviour of the clone.

## Reversal

Revert the pull request. Nothing stored is migrated.
