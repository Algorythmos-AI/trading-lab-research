# DEC-0092: a pre-open gap veto on the options clone, measured first as two tags on the control's own trades

- **Status: ACCEPTED on 2026-12-07 (Sydney).** approved_by: owner. Proposed on 2026-12-07 (Sydney; #823), after the
  owner asked for the draft in chat following a review of the pre-open flow (the four focus names are picked after the
  prior close and nothing re-decides them before the open); accepted by the owner's merge of the pull request that
  changed this line and flipped the registry row to `accepted`. Acceptance registers the experiment and starts the
  window at the next session; it starts no job and switches nothing on.
- **NOT blind.** It was written after the author had read figures about gaps on the owner's discretionary cards and
  counts of the control it is measured beside. What was seen is listed in "Disclosure". No session up to and
  including the one of the acceptance counts.
- **Amends nothing.** DEC-0030, DEC-0035, DEC-0041, DEC-0046, DEC-0059, DEC-0064, DEC-0079 and DEC-0091 stand as
  written. The control (the clone's trials in force under `config/options_clone.yaml`, EXP-0050) places exactly the
  orders it would place without this record, and no key of that file changes: its config hash is unchanged.
- **Depends on:** DEC-0005 (every configuration tried counts as a trial), DEC-0028 (family O), DEC-0030 (the clone),
  DEC-0041 (the tag arms and their test), DEC-0046 (the two-stage selection; Stage 2's unset gap limits), DEC-0059
  (the DEC-0041 arms closed), DEC-0064 (SIP only), DEC-0035 (the card plan is a display).
- **Trials:** 2 new, HYP-0082 (OC-GAP-VETO-CARD) and HYP-0083 (OC-GAP-VETO-ATR), in family **O** of
  `config/trial_registry.yaml`: **56** once this record is accepted (54 in force after DEC-0091). The global count
  stays at 87.
- **Experiment:** EXP-0066.

## Why

1. **The pick is the only thing a gap makes stale, and nothing re-decides it.** The four focus names are picked by
   the cloud skill at about 16:50 New York on the prior session, from the fixed twelve. The clone's levels come from
   finished daily bars either way: the edition's when one exists for the session, its own build of the same bars
   otherwise, cross-checked and journaled, with the pre-market high and low added after the open. The level prices do
   not go stale; the name chosen for them does. The 08:50 pre-open routine writes each name's gap and where price
   sits, as an annotation nobody trades on. Stage 2 (DEC-0046) holds exactly this rule, a gap at or above a fail limit
   and a price past the card's ceiling or floor, but its four thresholds are unset and no job runs its passes (the
   Radar selection job uses the module's clock helpers only). The clone's gap codes (`GAPH`, `GAPL`, `GAP ABOVE`,
   `GAP BELOW`) are tagging only. HYP-0036 and HYP-0037 asked a neighbouring question (a trade against an unfilled
   gap); their arms ended with every DEC-0041 arm when the control's hash changed on 2026-11-18 (DEC-0056 point 6),
   and they close with no verdict (DEC-0059).
2. **A veto can be measured on the control's own trades.** Whether a name that opened past its card, or gapped a
   full daily range, is a worse name for the clone that day is a split of the trades the control takes anyway. No
   virtual book, no fill model, no runtime code: the cheapest trial the lab can run, and the first evidence a veto
   needs before it may act anywhere.
3. **Not a re-pick.** A re-pick from the twelve at 09:20 would rest on pre-market prints. The 2026-11-18 TSLA audit
   found one 40-share print setting a level. The twelve are liquid, so the large gaps are earnings, and Stage 2
   already flags earnings today and drops a name that reported. This record asks only whether dropping a name is
   worth doing; it does not ask what should replace it.

## Decision

### Common to both tags

1. **Tags, computed at the read, not at runtime.** No code in the runner, no key in any decision line, no row written
   during the session. A verdict script, added to the repository by a later pull request before the read, computes
   each trade's tag from the stored inputs of point 2. The test of point 6 is run by that script, once. **(set here)**
2. **Inputs (set here).** For each control `trade_closed` row in the window:
   - *the open*: the open of the 09:30 regular-hours 1-minute SIP bar of the stock, from the vendor's history,
     adjustment none, fetched at the read and dated by its New York start;
   - *the card*: the options edition's focus item for the name and session, from the dashboard's per-session copies
     of every options edition it received (its private Blob store under `options/editions/`, owner-only, read out as
     the quantdesk-research replay extraction reads them): the latest copy received at or before the clone's `names`
     row, which is what the arm read. A session with no stored copy leaves the card undetermined. The ceiling is `breakout_above` when
     present, else `resistance.price`; the floor is `hold_above` when present, else `support.price`; this is how
     `dashboard/src/lib/focus-plan.ts` reads the card;
   - *the prior close and ATR14*: the edition ticker's `last.close` and `atr14` when the clone's `names` row says the
     name's `level_source` was `edition`; otherwise `wt.options.levels.levels_for` on the daily bars the clone read,
     which gives `PDC` and `atr14`. The source used is recorded per trade.
   Trades booked `unresolved` are left out and counted.
3. **HYP-0082, the card tag.** A trade is tagged when the open is above the card's ceiling or below its floor. A
   trade in a name with no focus item that session (a standing, top-up or fallback name) or with no 09:30 bar is
   undetermined: counted apart, in neither group. **(set here)**
4. **HYP-0083, the ATR tag.** A trade is tagged when the open is at least **1.0 ATR14** from the prior session's close,
   in either direction. A trade with no 09:30 bar, or whose prior close or ATR14 cannot be read, is undetermined; so
   is a trade in a name with a forward or reverse split, or a cash dividend, whose ex-date is the session (the
   vendor's corporate-actions announcements), since the open is unadjusted and the prior close is not comparable.
   The 1.0 is this trial's own number, chosen before any session was read, and it sets nothing in
   `config/options_select_stage2.yaml`: DEC-0046's `gap_fail_atr` and `gap_caution_atr` stay unset until the dated
   amendment that freezes them from status frequencies. **(set here)**
5. **Both setups pooled.** Each tag is one trial over the retest and rejection trades together. HYP-0036 and
   HYP-0037 split by setup; with about one clone entry a session and a third of sessions at zero (DEC-0084's counts),
   a split would leave each group short of 30 trades for the life of the trial. **(set here)**
6. **The test.** The test of DEC-0041's tag arms: the difference in mean return on premium after $0.03 a contract
   each way, the rest minus the tagged trades, with a 95% bootstrap range resampled by session, 10,000 resamples,
   seed **20261293** for HYP-0082 and **20261294** for HYP-0083. At least 30 trades in each group and 20 sessions.
   Falsified if the lower end of the range is at or below 0, or the difference is at or below 0 in either half of
   the trades taken in order. **(set here)**
7. **Window.** Each trial counts from the first session after acceptance while the control's `setups`, `gates`,
   `levels`, `names`, `day`, `exits`, `order` and `contract` sections are as they are at the acceptance (every row of the
   control's journal already carries its release and config hash); a change to any ends the trial with whatever it has. Close
   without a verdict on **2027-09-30** if either group has fewer than 30 trades. **(set here)**
8. **Before the report, counts only:** sessions in the window, control trades, trades tagged by each tag, trades
   undetermined and why, and per session the number of focus names whose open was past the card and whose gap was
   at or above 1.0 ATR14. No return, P&L or difference of either group is read or shown before the read.
9. **A pass changes nothing by itself.** Dropping a name at 09:20, here or in any other desk, is a change to the
   control: its own record and new trials. A pass of the card tag is evidence for a veto on the card; a pass of the
   ATR tag for a veto on the gap; neither sets the threshold a veto would use.

### What a veto needs before it may act anywhere (named, not decided here)

10. **Stage 2 run as a job.** DEC-0046's passes A (08:50) and B (09:20) are built and have never run on real data,
    (no job runs them), so no status frequencies exist and its thresholds cannot be frozen. Running them as a host job that records
    status facts, counts only, for at least 10 sessions is the step DEC-0046 section 5 already asks for and this
    record does not start: the owner installs units (AGENTS.md rule 4). Its output is the input of the DEC-0046
    threshold amendment and of the per-session name counts in point 8.
11. **The live desk.** QuantDesk has no shadow mode and runs no trial. It may adopt a veto only after a verdict here
    and a record of its own in `quantdesk-research`; the mechanics there would be a 09:20 job and the runner reading
    a veto list from the api. Nothing in this record changes any quantdesk repository.

## Disclosure

Before writing this record the author read, by kind (no value is repeated here, and none is derived from):

- the 2026-11-11 audit note of the focus-pick pipeline, which records figures from the focus-card ledger for the
  owner's **discretionary** cards (DEC-0035's display, not the clone): the counts of published setups and of fills,
  the target-before-stop rate, the average R under the ledger's exit policies, the split of average R between cards
  that opened over the ceiling and cards that opened inside it (a handful of fills on the first side), the rank-to-R
  and score-to-R correlations, and the bias hit rate. That split is the owner's observation this record sets out to
  measure on the clone; no number of this record is taken from it;
- a one-line profit-factor summary of the owner's own trading record, in the 2026-11-18 research-lab plan note;
- DEC-0084's counts (clone entries and dates since 2026-10-21) and the plan note of 2026-12-04 (entries, sessions,
  sessions at zero; refusal counts by gate);
- DEC-0091's disclosure, which records that earlier working notes hold the clone's closed-trade count and summed P&L
  as of 2026-11-18, and the author's own memory index, which records that EXP-0029's running P&L was seen on
  2026-11-16 (neither figure was read for this record);
- DEC-0079's, DEC-0091's and DEC-0084's disclosures;
- the 2026-11-18 TSLA put audit note (the IEX pre-market level, one trade's path).

Not read: any clone trade's return split by gap state or by its open against the card; any gap or open-to-card
statistic for the twelve names; any Stage 2 status on real data (none exists); any replay of either tag. No code was
run on any journal, tape, edition copy or ledger for this record.

## Not changed

- `config/options_clone.yaml`: every key, `research_arms` included. `config/options_select_stage2.yaml`: every key.
- The control's orders, latches, pauses and position count; the DEC-0041 arms and their verdicts; DEC-0079's and
  DEC-0091's arms and their switches.
- The EXP-0037 pinned files (`scripts/exp0037_replay.py`), the cloud skill that picks the four names, the 08:50
  pre-open routine, and every quantdesk repository.
