# DEC-0087: Two shadow arms beside Gap Hunter v2, rank 1 only and no MACD veto, judged against a simulated control

- **Status: WITHDRAWN on 2026-12-03.** The owner withdrew it on 2026-12-03, asked directly (accept, leave it
  proposed, or close it). Nothing below was built or run, and its two trials are never spent: family S stays at its
  count in force (the `DEC-0087` row of `config/trial_registry.yaml` is marked `withdrawn`). The reason is under
  "Withdrawn" at the end.
- **Was:** proposed on 2026-12-02 (#787).
- **What it settles:** two variants of DEC-0086's rule that are recorded in shadow beside HYP-0076, the simulator
  they are recorded with, and how each is judged.
- **What it changes:** nothing that trades. HYP-0076 keeps trading DEC-0086 exactly as frozen. The arms place,
  cancel and change no order.
- **Trials:** 2 new, HYP-0077 and HYP-0078, in family **S** of `config/trial_registry.yaml` (now 7). Forward only.
  The global count stays at 87. The control (below) is a measuring instrument, not a trial.
- **Experiment:** EXP-0060.
- **Depends on:**
  - DEC-0086: the rule every arm starts from, and its EXP-0059 minimums.
  - DEC-0085: the universe and the split-basis baselines.
  - DEC-0066: the US$600 book and its day stop.
  - DEC-0076: the shadow pattern (journal only, in the runner, never costing the desk anything).

## Why

DEC-0086 made two choices that the method's own sessions support only loosely, and that a robot may need differently:

1. **Top 3 candidates (owner reading 7).** The method traded later names of the day profitably, but it chose them by
   reading the tape. The robot takes the highest-ranked candidate that has a trigger, which can be rank 3 while rank 1
   is still building. Rank 1 only is the simpler rule, and the one the method calls "the obvious stock".
2. **The MACD veto (scan veto 1, method rule 18a).** The method states it, but on one-minute bars it turns positive
   late. It may block the first, fastest entries the method takes on ten-second charts.

Neither can be changed in HYP-0076 without restarting it. Shadow arms measure both on the same sessions, at no cost to
the trading rule.

The owner chose these two from a shortlist of three on 2026-12-02 ("Draft the records"). The third, a 20M float cap,
was not chosen. The control was added in drafting, for the reason in "The control".

## The arms (frozen)

Every arm is DEC-0086's "The rule (frozen)" in full: the scan, ranking, entries, vetoes, risk per share, orders,
exits, day limits and size. The only exception is each arm's one change:

| Trial | Name | The one change from DEC-0086 |
|---|---|---|
| HYP-0077 | V2-SHADOW-RANK1 | Candidates are rank 1 only, not the top 3. The unknown-float exception is unchanged (it is rank 1 already). |
| HYP-0078 | V2-SHADOW-NO-MACD | The veto "MACD(12,26,9) on one-minute closes is at or below its signal line" is removed. Every other veto stays. |
| control K | V2-SHADOW-CONTROL | None. DEC-0086 as written. |

Each arm and the control keep their **own virtual US$600 book**: their own position, day limits, settled cash,
half-size states and give-back. With one position at a time, an arm's trades stop matching HYP-0076's after the first
minute they differ, so no state is shared.

## The simulator (frozen)

The arms cannot use the broker's fills, so all three are filled by one fixed model. It is set from the method's own
stated costs (method rule 24) and is meant to err against the arm.

- **Inputs.** The same SIP one-minute bars and quotes that HYP-0076 reads at that minute, and the same minute scan.
  The arms may fetch bars for their own candidates; they read nothing HYP-0076 does not have at that minute.
- **Entry.** At the minute an arm's trigger is armed, with a quote:
  - The order is the limit DEC-0086 would send: the ask plus the lesser of $0.10 and 3%.
  - It fills when, within the next 60 seconds (the next one-minute bar), the bar's high reaches the trigger and the
    bar's low is at or under the limit.
  - **Fill price:** the greater of the trigger and the decision ask, plus $0.02, capped at the limit.
  - Otherwise it is cancelled unfilled, as DEC-0086's 60-second cancel.
- **Exits,** read on each closed one-minute bar in DEC-0086's order:
  - **Stop:** the bar's low at or under the stop. Fill at the lesser of the stop and the bar's open, minus $0.02.
  - **First target:** the bar's high at or over the target. Fill at the target.
  - **Both in one bar:** the stop is taken first.
  - **Quick fail, trail and topping tail:** at the next bar's open, minus $0.02.
  - **10:00 flat:** at the 10:00 bar's open, minus $0.02.
- **Size and cash.** DEC-0086's size, settled-cash cap and halvings, on the arm's own book.
- **Halts and missing data.** A minute with no bar or no quote is a minute with no decision. A position held through
  it is exited at the first bar after it, at its open minus $0.02.

## The control

The arms are filled by a model, and HYP-0076 by the paper broker. Paper pre-market fills can be kinder or harsher than
the model, so comparing an arm with HYP-0076's paper R would mix the variant with the fill source.

Control K is DEC-0086 run through the same simulator. Each arm is judged **against the control on the same
sessions**, so the fill model cancels out of the comparison. The control against HYP-0076's paper R is reported beside
the verdicts, as a measure of how optimistic the simulator is. It gates nothing.

## How each arm is judged (frozen)

- **Primary measure:** the difference in **R per session** (the sum of an arm's closed-trade R in a session), arm
  minus control, paired by session.
  - R per session, not R per trade, because both arms change how often the robot trades. Rank 1 only trades less; no
    MACD veto trades more. R per trade would hide that.
- **Interval:** a 95% bootstrap interval of the mean paired difference. Sessions are resampled, 10,000 resamples,
  seed 20261202.
- **Minimums:** each arm needs at least 30 closed trades and 20 sessions, the same as EXP-0059. The control needs 30
  closed trades. No result is read before all of these hold.
- **Verdict:** read once at the first session where all minimums hold. If undecided, read once more at 60 sessions.
  - **Better:** the interval's lower bound is above 0, after Holm's correction across the two arms.
  - **Worse:** the upper bound is below 0, after the same correction.
  - **Otherwise undecided.**
- **Secondary, reported, gating nothing:** mean R per closed trade per arm; trades per session; entries the arm took
  that the control did not, and the reverse; fills against the quote.

## What a verdict does

Nothing automatically. A "better" arm leads to a new PROPOSED record that would change the traded rule. Because the
arm's fills were simulated, that change gets its own fresh forward test in paper. A "worse" or undecided arm is closed
with a dated note here.

## Running it

- **Code:** a separate pull request, after HYP-0076's code is merged. The arms run in `wt.live.runner_s` beside
  HYP-0076, as DEC-0076's shadow does. Each sits in its own exception guard, so a shadow fault is journaled and the arm
  stops for the session, never touching HYP-0076.
- **No orders, by construction.** The shadow path calls no OMS and no broker order method. The code pull request
  adds a test that fails if a shadow-only replay sends, cancels or replaces any order.
- **Journal:** its own event, `v2_shadow`, carrying the trial id on every row. Shadow R is never added to the paper
  book, its P&L or its day stop.
- **Switched on:** only after this record is ACCEPTED and the code is released and deployed, by the owner listing the
  trial ids in `S.shadow_on` in `config/risk.yaml` and a dated note here. Registering alone runs nothing.
- **First session:** HYP-0076's first session at the earliest. The arms' sessions are counted from their own first
  session.

## The risk it takes

- **The simulator is a model.** It is set to err against the arm (paid fills, a stop before a target in the same bar),
  but pre-market books can be thinner than any bar shows. The control limits the damage to the comparison, not to the
  arms' absolute R.
- **Two more trials in family S** (5 to 7). Holm's correction covers the two arms against each other. Family S is
  read as a family, per DEC-0066.
- **Runner load.** The arms add bar reads for at most 3 more names a minute. If the poll overruns, the arms stop for
  the session first.

## Not included

- The third variant, a 20M float cap.
- Any arm that changes exits, size or day limits.
- Room-to-resistance and regime arms (method rules 10, 18i and 36–37). They were recommended to the owner as the next
  candidates and need their own record.

## Disclosure (what was seen before this record)

- Everything DEC-0086 lists, unchanged.
- The code of #783 (HYP-0076's implementation) and two reviews of it: rule choices and safety, no results.
- **Not seen:** any result of DEC-0086's rule or of either variant, on any data. HYP-0076 has not run a session.

## Dated notes

## Withdrawn (2026-12-03)

Withdrawn before HYP-0076's first session; no result of HYP-0076, of either arm or of the control was seen. The
reasons come from EXP-0061's counts only (no P&L) and from the records:

1. **Nothing measured says the arms can reach their minimums in time.** EXP-0061 records 489 minutes with a
   candidate out of 23,757 scanned (2.1%) over 157 sessions, but not how many sessions had one, and on the source
   trader's own names no name was both ranked and triggered (0 of 242). A candidate minute is not a trade, so the
   replay gives no trade rate to plan on. Each arm and the control need 30 closed trades, and the 60-session second
   read and DEC-0066's 2027-03-31 date stop bound the time. Building a simulator for a comparison with no evidence it
   can be read is the wrong order; HYP-0076's own journal will give that rate.
2. **Both arms change a step after the gate that binds.** Most of the source trader's in-window names fail the scan
   before ranking or the MACD veto act (first-fail codes: the price and change prefilter 131 of 222, news 47 of 222),
   and the leader check is noted on 19,120 of 23,757 minutes. Under DEC-0088 rule b, rank 1 is the leader, so the
   rank-1 arm differs from the control only when the leader has no trigger while rank 2 or 3 does; in the replay no
   session listed more than one name outside the source trader's own (7 such names in all). DEC-0088 rule e (the seeded MACD) already answers part of the no-MACD arm's reason.
3. **Its text no longer matches the rule in force.** DEC-0088 redefined control K only. The arms, HYP-0077,
   HYP-0078 and EXP-0060 still state "DEC-0086 as written", and the frozen simulator predates DEC-0088 rules g and h.
   Building it would also put a three-book fill simulator inside the live sleeve-S runner.

What replaces it is a counts-only reading of HYP-0076's own scan journal after 20 sessions (candidate sessions and
minutes, the leader-failed minutes where another name qualified, triggers and veto codes, and a comparison with
EXP-0061's replay artefacts), registered as its own experiment with no trial. A variant chosen from those counts,
never from P&L, may then be proposed in a new record. The questions this record asked stay open for such a record.

