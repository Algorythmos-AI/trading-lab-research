# EXP-0066: a pre-open gap veto on the options clone, measured first as two tags

- Decision: DEC-0092 (ACCEPTED 2026-12-07, Sydney; proposed 2026-12-07). Trials: HYP-0082 OC-GAP-VETO-CARD and HYP-0083
  OC-GAP-VETO-ATR, family O (55 and 56).
- **Design only.** Nothing here is a result. No tag has been computed on any session, no verdict script exists, and
  no clone trade's return has been read by gap state. Not blind in the sense of DEC-0091: what the author had seen
  before writing is in DEC-0092's "Disclosure"; no session up to and including the acceptance counts.
- Control: the clone's trials in force (EXP-0050, DEC-0064), job `paper-o` on the host, `config/options_clone.yaml`
  unchanged in every key. The tags place no order, write nothing at runtime and change none of the control's decisions.
- Start: the first session after DEC-0092 is accepted. Never backfilled. A trial stops, with whatever it has, if the
  control's `setups`, `gates`, `levels`, `names`, `day`, `exits`, `order` or `contract` section changes.
- Close without a verdict: **2027-09-30**, for a trial that has not reached 30 trades in each group and 20 sessions.

## The two tags

| Trial | Hypothesis | Tagged when, at 09:30 | Undetermined when |
|---|---|---|---|
| OC-GAP-VETO-CARD | HYP-0082 | the open is above the card's ceiling or below its floor | no focus item for the name that session; no 09:30 bar |
| OC-GAP-VETO-ATR | HYP-0083 | the open is at least 1.0 ATR14 from the prior close, either way | no 09:30 bar; prior close or ATR14 unreadable; a split or cash dividend with its ex-date on the session |

Both setups are pooled in each trial (DEC-0092 point 5). The exact rule and every number are in each hypothesis
record (`statement:` and `frozen:`).

## Data

- Trades: every control `trade_closed` row inside the window. Trades booked `unresolved` are left out and counted.
- Open: the open of the 09:30 regular-hours 1-minute SIP bar of the stock, from the vendor's history, adjustment
  none, fetched at the read. The bar is dated by its New York start.
- Card: the options edition's focus item for the name and session, read from the dashboard's per-session copies of
  every options edition it received (its private Blob store under `options/editions/`, owner-only; the quantdesk-research
  replay extraction reads the same copies): the latest copy received at or before the clone's `names` row. No stored
  copy for the session leaves the card undetermined. `breakout_above` when present, else
  `resistance.price`, is the ceiling; `hold_above` when present, else `support.price`, is the floor. This is how
  `dashboard/src/lib/focus-plan.ts` reads the card. A name without a focus item that session has no card.
- Prior close and ATR14: the edition ticker's `last.close` and `atr14` when the clone's `names` row says the name's
  `level_source` was `edition`; otherwise `wt.options.levels.levels_for` on the daily bars the clone read, which gives
  `PDC` and `atr14`. The source used is recorded per trade.
- Unit: return on premium after $0.03 a contract each way, as the control books it.

## Verdict

- Each tag: the test of DEC-0041's tag arms. The difference in mean return on premium after fees, the rest minus the
  tagged trades, with a 95% bootstrap range resampled by session (10,000 resamples; seeds 20261293 and 20261294).
  At least 30 trades in each group and 20 sessions. Falsified if the lower end of the range is at or below 0, or
  the difference is at or below 0 in either half of the trades taken in order.
- One read per trial, by a frozen verdict script added to the repository before the read, writing its report into this
  folder. Until then only counts are shown (the `counted_not_tested` list in `config.yaml`).
- A pass changes no rule. A veto built on either tag, here or in another desk, needs its own record and new trials.

## Power, said once

The clone enters about one trade a session and sits out a third of sessions (DEC-0084's counts). A tagged group of 30
trades needs 30 clone entries on gap days; it may never come by 2027-09-30, and then the trial closes with no
verdict. The per-session name counts are kept regardless, as status frequencies, and are the input DEC-0046's
threshold amendment needs.
