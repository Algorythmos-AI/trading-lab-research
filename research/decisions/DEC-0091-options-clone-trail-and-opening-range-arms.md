# DEC-0091: two shadow arms on the options clone: a trailed runner past the clone's exit, and the opening-range reclaim

- **Status: ACCEPTED on 2026-12-04 (Sydney).** Proposed the same day, after the owner approved the plan that asks
  for this record in chat ("shadow trials only"); accepted by the owner's merge of the pull request that changed this
  line.
- **NOT blind.** It was written after the author had read results of the control it is measured beside. What was
  seen is listed in "Disclosure". No session up to and including the one of the acceptance counts.
- **Amends nothing.** DEC-0030, DEC-0041, DEC-0059, DEC-0064 and DEC-0079 stand as written. The control (the clone's
  trials in force under `config/options_clone.yaml`, EXP-0050) places exactly the orders it would place without this
  record. The control's config hash does not change: the arms' switches live in the `research_arms` block, which the
  hash leaves out (`wt.live.runner_o.control_config_hash`).
- **Depends on:** DEC-0005 (every configuration tried counts as a trial), DEC-0028 (family O), DEC-0030, DEC-0041 (the
  shadow evaluator and its paired test), DEC-0059 (the DEC-0041 arms stopped booking), DEC-0079 (the second shadow
  book and its rules for following the control, "How the arm follows the control").
- **Trials:** 2 new, HYP-0080 (OC-TRAIL-NEXT) and HYP-0081 (OC-OR-RECLAIM), in family **O** of
  `config/trial_registry.yaml`: **54** once this record is accepted (52 in force after DEC-0079). The global count
  stays at 87.
- **Experiment:** EXP-0064.
- **Source of the ideas:** the @Desi_Trade study (`research/external/desi-trade/`, RESTRICTED), rules R19 (hold to
  the next level, trail the rest) and R08 with R34 (the reclaim of the opening candle's low). Only the
  mechanics are taken; his results are claims and set no number here.

## Why

1. **The clone has no right tail.** It leaves every trade at +50% or at the next mark, whichever comes first, and has
   no trailing exit. The study's method makes its money from a few trades held past the first target. DEC-0041's
   runner arm (HYP-0044/0045) was to measure this and ended with no verdict (DEC-0059 point 4). `trail_next` asks the
   question again, forward, with a different rule: it trails only from the point where the control takes its profit.
2. **The opening range is a level the clone does not have.** The study has two posts that name an opening-candle
   level, both in its newest month and both the low (R34); none uses the high. Our level set has no opening-range
   mark. `or_reclaim` measures that trigger, on the low side only, on the clone's own gates, contracts and exits. A
   put mirror at the range high would test a rule with no support in the study, so it is left out.

## Decision

### Common to both arms

1. **A second shadow book.** Both arms are virtual trades only, booked by a second `wt.options.shadow.Shadow` (the
   runner's `book2`, built for DEC-0079's `time_mid`), never by the DEC-0041 book. `research_arms.enabled` stays
   `false`; the DEC-0041 arms, their tags and their verdicts stay closed (DEC-0059). **(set here)**
2. **Switches.** Each arm has its own key under `research_arms.shadow2` in `config/options_clone.yaml`, off by
   default, added by its code pull request; the owner turns it on by a config pull request and a release.
3. **No effect on the control.** The code pull request carries a test that the control's decision lines, orders,
   journal rows, plans and config hash are byte-identical with each arm on and off, compared raw (no field
   stripped), and that no decision line gains an `arms` key.
4. **Quotes and prices.** The runner's own quotes at each poll (about every 10 seconds), as the control's exits read
   them. An exit is priced at the bid of the quote read at the poll it fires on, unless the arm closes with the
   control (below). Return on premium after $0.03 a contract each way, as `OptionPlan.return_on_premium`.
5. **Forward only, never backfilled.** Each shadow row carries the release, the control's config hash and the hashes
   named in the windows below. Rows go to the runner's shadow file `var/options/shadow/<session>.jsonl`.
6. **Reported once**, each by its own verdict script added by the code pull request, when the trial reaches its count
   or its close date. Until then only counts are shown (sessions booked, trades or units, unfilled entries, closes
   with the control). No difference, P&L or return of either arm is read or shown before its report.
7. **A pass changes nothing by itself.** Trading either rule is a change to the control: its own record and new
   trials.

### `trail_next` (HYP-0080)

8. **The contract.** On each real fill of the control, of either setup, a virtual second contract: the same
   contract, fill and time. One pooled trial for both setups. **(set here)**
9. **Before the split** it makes no exit of its own. Every close of the control closes it with the control, at the
   control's exit price, recorded as `with-control:<reason>`, as DEC-0079's dated note rules 1, 4 and 5 (missing
   control price, restarts) say. Up to here the two contracts are one trade.
10. **The split** is the control's first exit decision for the trade whose reason is the target (`target`, or its
    broker fill) or the next level (`next-level`). From that poll on the trail is armed and the trade is a **unit**.
    Every other control trade gives a difference of zero by construction and is counted, not tested. **(set here)**
11. **After the split** the virtual contract has only these exits, checked each poll in this order **(set here)**:
    1. the flatten at 15:10 (12:10 on a half day);
    2. the kill file, or a quote older than 120 seconds (priced at the last bid, suffix `:last-bid`), or the stock
       feed stalled: the same tests the control uses for its own safety exits;
    3. a finished 2-minute stock bar closing through the 2-minute 9-period EMA (`Tape.ema_fast`), against the trade;
    4. the stock reaching the **following mark**: the next mark beyond the control's next mark in the trade's
       direction, taken from the same name's marks at the fill (`wt.options.setups.next_level`, called with the
       control's next mark as the reference). If there is none, this exit does not apply;
    5. if the split came from the target before the stock reached the control's next mark, that next mark first.
    The premium stop, the breakeven stop, the time stop and the chart close do not apply after the split.
12. **The test.** On units only, the mean paired difference per unit (variant minus control, return on premium after
    fees), a 95% bootstrap range resampled by session, 10,000 resamples, seed **20261291**. At least 30 units and 20
    sessions with a unit. Falsified if the lower end of the range is at or below 0, or the mean difference is at or
    below 0 in either half of the units taken in order.
13. **Window.** It counts while the control's `exits` and `order` sections are as they are at the acceptance (the
    `exits_order` hash in each row); a change to either ends the trial with whatever it has. Close without a verdict
    on **2027-09-30** if it has fewer than 30 units.

### When `trail_next` splits (dated note, 2026-12-04, written before acceptance)

Reading the order path (`wt.oms.options`) showed two cases point 10 leaves open. This note settles them; no test,
threshold, seed, window or close date changes.

1. **The split is judged once, on the control's first close event for the trade:** its first exit decision
   (`Runner.exit`), or, if the control closes with no exit decision before it, the close itself. A resting target
   that fills before any exit decision is such a close, recorded `target`: it is a split, at the poll the fill is
   booked. If the first event has any other reason (a time stop, a premium stop, a safety exit), the trade is not a
   unit, even if a resting target later fills while that exit is being worked.
2. **After the split the unit is on its own.** Later decisions of the control (a retry, a safety exit while its own
   exit order is still being worked) do not touch it; only point 11's exits close it. Before the split the arm closes
   with the control on every close, as point 9 says.

### `or_reclaim` (HYP-0081)

14. **The range.** For each of the session's names, the high and low of the finished 2-minute SIP bars whose end is at
    or before 09:36 New York (09:30 to 09:36; the stand-in, on the clone's 2-minute bars, for the first five-minute
    candle). Missing bars are allowed; a name with no such bar has no range that session. The range is fixed at
    09:36. **(set here)**
15. **The trigger.** After 09:36, bar A trades below the range low (its low below the range low); within the 6 bars
    after A, the first bar that closes back above the range low is the entry bar. Calls only: the range high is
    not a trigger. The sweep (bar A) may end before 10:00; the entry bar must end at or after 10:00 and at or before
    14:30, the clone's entry window, so the control's ATR and averages are ready. The invalidation is the lowest low of the sweep from A to the entry bar. **(set here)**
16. **Gates.** `wt.options.setups.gate`, called unchanged, with the range low as the level; the event blocks; the
    contract filters of `wt.options.chain`; the contract the control's rule picks. The control's name cooldown, loss
    pause, latches and position count do not apply: nothing reaches the account.
17. **Entry and exits.** As the DEC-0041 shadow arms: filled at the ask of the first quote after the signal if within
    the clone's entry limit (the signal-time ask plus 2%, never above `max_ask`) before the end of the next 2-minute
    bar, otherwise counted unfilled. The chain is read only on a signal. Exits are the control's (25% premium stop,
    breakeven after +25%, 5-minute time stop, 50% target, next mark, invalidation close, 15:10), priced at the bid.
18. **Caps (set here).** One virtual position for the arm at a time; at most 2 entries a session, at most one per
    name.
19. **The test.** The own-trade test, as HYP-0046: with at least 30 filled trades and 20 sessions, falsified if the
    lower end of the 95% bootstrap range of the mean return on premium after fees, resampled by session (10,000
    resamples, seed **20261292**), is at or below 0, or the mean is at or below 0 in either half of the trades taken
    in order.
20. **Window.** It counts while the control's `exits`, `order`, `gates`, `contract`, `bars` and `levels` sections
    are as they are at the acceptance (a hash of those in each row); a change ends the trial with whatever it has.
    Close without a verdict on **2027-09-30** if it has fewer than 30 trades.

### How the arms run in the code (added 2026-12-04, after acceptance, before either arm was switched on)

Writing the arms' code settled cases the points above leave open. No test, threshold, seed, window or close date
changes, and both arms were off, with no row written, when this was added.

1. **Where the arms are booked.** Point 1's "second `wt.options.shadow.Shadow`" is, in the code, the second book
   `wt.options.shadow2.Book2` (`trail_next`, beside DEC-0079's `time_mid`) and `wt.options.opening_range.OrBook`
   (`or_reclaim`'s own trades). Both write to the same shadow file under the runner's second-book guard, one name's
   rows at a time.
2. **A restart.** A poll that reads a bid writes no row, so after a restart an open `trail_next` unit's 120-second
   quote clock (point 11.2) starts again at the restart.
3. **`or_reclaim`'s bar A** (point 15) is the first bar of the excursion below the range low: the first bar trading
   below it since the last 2-minute close above it. A bar that trades below and closes back above is such a bar A;
   as point 15 says, the entry bar is the first close back above in the bars after A, so it is never A itself.
4. **When `or_reclaim` judges a bar.** Each name's newest finished bar is judged once, only once the pre-market
   levels are final, as the control judges its own setups. A bar is seen only after it ends, so a bar ending at the
   close of the clone's entry window (14:30; 11:30 on a half day) is judged at the first poll after it, within one
   bar; a later bar is not judged.
5. **`or_reclaim`'s caps** (point 18) count entries taken, pending or filled; an entry that lapses unfilled does not
   count. The caps are checked before the chain is read.

## Disclosure

Before writing this record the author read:

- DEC-0079's disclosure (the time stop was the clone's most frequent exit; most of those trades had a bid above the
  fill at some point) and DEC-0084's counts (31 clone entries on 18 dates since 2026-10-21, every window together);
- the author's working notes from earlier sessions, which record the clone's closed-trade count and summed P&L as of
  2026-11-18 (20 trades), and that EXP-0029's running P&L was seen on 2026-11-16;
- the @Desi_Trade record and his 128 original posts from 2026-11-05 to 2026-12-04, and the review note on #812 that
  limits R34 to the opening candle's low (two posts, both the low; none the high).

Not read: any exit reason, P&L, return, quote, bar or tape of any clone trade for this record; any opening-range
statistic; any replay of either rule.

**Seen after acceptance (added 2026-12-05, Sydney).** During a read-only host check on 2026-12-05 (Sydney), with
every arm off and no arm row written, the author saw: the clone's end-of-session line for 2026-12-03 (its trade
count and the day's result), that session's two trade lines up to the setup name, and the event times of the
2026-12-04 session (entries, fills, a breakeven, closes), with no exit reason or price. A later record on the clone
discloses this too.

**Seen after acceptance (added 2026-12-09, Sydney).** A counts-only read of the clone's decision lines from
2026-10-20 to 2026-12-08, made on 2026-12-09 (Sydney) with every arm still off and no arm row written: per
session, the bars judged, the signals, the entries, the refusals by the first gate that refused them, and the
entries by half-hour. Among the gate names were `loss-pause` refusals on 2026-11-24 and 2026-12-03, each of which
implies a losing trade earlier that session (DEC-0079's disclosure covers 2026-11-24's trades; 2026-12-03 is
disclosed above). No P&L, return, exit reason, price, quote or tape was read. A later record on the clone
discloses this too.

## Not changed

- `config/options_clone.yaml`: every key outside `research_arms`; `research_arms.enabled` stays `false`.
- The control's orders, latches, pauses and position count; the DEC-0041 arms and their verdicts; DEC-0079's arm.
- The EXP-0037 pinned files (`scripts/exp0037_replay.py`): the arms' code lives in new modules and only calls them.
