# DEC-0090: Gap Hunter v3, v2's rule loosened

- **Status: ACCEPTED on 2026-12-04.** The owner accepted it by merging the pull request that changed this line from
  PROPOSED (2026-12-04, #808). EXP-0063 part 1 passed its go rule at step 1 (dated note below). It takes effect on the
  host with the release that carries the switch-on.
- **What it settles:** the rule Gap Hunter trades from its switch-on. It loosens v2's scan, entries and window, and
  makes fresh news a size factor instead of a gate.
- **What it changes:**
  - It replaces HYP-0076's rule (DEC-0086 as amended by DEC-0088) with the v3 rule below, on the Gap Hunter account
    (…JU0).
  - **HYP-0076 closes: superseded, no verdict.** It ran about 2 sessions and made 0 trades. Its journal rows stay as
    they are. A dated note in DEC-0086 records this.
  - EXP-0059 ends with HYP-0076 (a note in its README). EXP-0063 is the forward experiment from the switch-on.
  - DEC-0086 and DEC-0088 stay on record as v2's rule. Every part of them not changed below stays in force for v3.
- **Trial:** 1 new, HYP-0079, in family **S** of `config/trial_registry.yaml` (5 to 6). Forward only. The global
  count stays at 87. HYP-0079 is a new trial, not an amendment of HYP-0076.
- **Experiment:** EXP-0063 (part 1 a counts-only replay before the switch-on, part 2 the forward paper trial).
- **Depends on:** DEC-0085 (universe and split basis), DEC-0086 and DEC-0088 (v2's rule), DEC-0081 (the news
  store), DEC-0089 (the SEC filings reader), DEC-0066 (the book, the day stop and the stop rule), DEC-0064 (SIP only).

## Why

v2 made no entry in about 2 sessions. The counts say why. They are counts only; no R or P&L of v2 exists.

- **EXP-0061** (the coverage replay, 157 sessions). The scan listed a candidate in 489 of 23,757 scanned minutes
  (2.1%). The leader check sat the scan out on 19,120 of them. On the source trader's in-window names the first
  failing rule was the price and change prefilter 131 times (53 of them under +30%), fresh news 47, unknown relative
  volume 24 and float 9.
- **2026-12-03, live.** The leader failed on 180 of 180 scanned minutes, so no candidate could be entered all morning.
- The scan ANDs twelve rules and then the leader sit-out. The news rule reads a feed that can run hours late, so a
  fresh item often arrives after the move it explains.

### This departs from EXP-0061 on purpose

EXP-0061 registered that no threshold may change on its result, because it uses the sample v2's thresholds were
described from. This record changes thresholds anyway, by the owner's decision of 2026-12-04, and does it the way
the process allows: as a **new trial** (HYP-0079) with its own pre-registration, never as an amendment of HYP-0076.
The thresholds below come from SPEC-0001's stated ranges and from counts, never from P&L (see "Disclosure").

## The owner's decisions (2026-12-04)

The owner approved the v3 plan in chat on 2026-12-04:

1. **Replace v2 live now.** This waives the note at the end of DEC-0087 ("Withdrawn") that a variant would be
   proposed only after 20 sessions of HYP-0076's own journal. v2 traded nothing in its sessions, so those 20 sessions
   would add counts and no trade.
2. **News becomes a size factor.** This pre-empts the question EXP-0062 was measuring (DEC-0089). EXP-0062 keeps
   counting: its span becomes the sessions HYP-0079 is armed (dated note in DEC-0089).
3. **v2's rules keep running each minute as counts-only notes** (`v2_*` codes in the scan journal, including
   `v2_sole_<code>`), so v2's coverage can still be read beside v3's. They place no order.

## The rule (frozen)

DEC-0086 "The rule (frozen)" as amended by DEC-0088, with these changes. The same values are HYP-0079's `frozen:`
block (`config_a`).

| | v2 (DEC-0086, DEC-0088) | v3 |
|---|---|---|
| Leader sit-out (DEC-0088 b) | the scan sits out when the leader fails | **removed**; the candidates are the top 3 qualifying names |
| Fresh news (DEC-0088 d) | before 09:30 a gate; unknown fails | **a size factor** (below) |
| Change | at least +30% | at least **+20%** |
| Price | $2–20 | **$1–20** |
| Float | at most 10M | at most **20M**; unknown float as before: rank 1 only, at 50× relative volume or more, half size |
| Relative volume | at least 5× | at least 5×; **unknown relative volume passes when volume so far is at least 2M, at half size** |
| Volume so far | at least 1M | at least **300k before 09:30**, at least 1M from 09:30 |
| Entry window | 07:00–09:30; to 10:00 only while the day is green | **07:00–10:00, whatever the day's P&L** |
| Flat by | 10:00 | **10:30** |
| MACD veto | in force | **dropped**; the other vetoes stay |
| Room to daily resistance (DEC-0088 a) | 2R; unknown refused | **1.5R**; unknown **passes, journaled** (`room_unknown`) |
| m1 leg | 3 higher-high bars, or +10% off the swing low | also a **2-bar leg of at least +10%** |
| m1 pullback volume | below the leg's mean | **at most** the leg's mean |
| m2 touches | at least 2 in the last 10 bars | at least **1** in the last 10 bars |

### The news size factor

- Before 09:30 a name is **fresh** when it has an item in the 24 hours before the minute in DEC-0081's store, **or**
  an SEC filing in those 24 hours through DEC-0089's reader. Fresh: size 1.0. Not fresh, or unknown: size 0.5,
  journaled (`news_size`).
- The 0.5 **joins** the existing single half-size state (first trade, after a loss, unknown float, unknown relative
  volume). It is not compounded with them: any number of them together is one halving.
- The foreign halving (DEC-0088 c) still multiplies on top, so the least size stays 0.25.
- News never fails a name and never makes the scan wait.
- From 09:30 there is no news condition, as in v2.

### Readings at face value

The plan did not say these. Each one is the reading that changes the least.

- **Give-back.** DEC-0086's give-back limit stays. Only the green-day condition on entries after 09:30 goes.
- **Unknown float with unknown relative volume** fails. The unknown-float exception needs a measured 50× or more.
- **The 10:00 execution notes** of DEC-0086 (market sale of an open position, the news re-read, the halted-name page)
  move to 10:30 with the flat time.

### Unchanged

Paper only. The US$600 book and 1% risk a trade. The day stop (3 losers or −2R). 4 entries a day and 2 in one name.
The exits, apart from the time. The quote and spread guards. The `risk.yaml` caps. KILL. One position at a time.
Spread, buyout, offering, back side and VWAP rules. The size from the worst fill (DEC-0088 g). The execution notes
of DEC-0086 and DEC-0088, apart from the 10:30 move above.

## The switch-on gate (EXP-0063 part 1)

v3 is switched on only after a counts-only replay over the last 40 sessions passes its go rule. Details are in
EXP-0063.

- **Go rule:** at least 8 triggered entries in the 40 sessions, and at most 4 on any one day.
- **Ladder.** Step 1 is the rule above (`config_a`). If it fails, step 2 (`config_b`: change at least +15%, relative
  volume at least 3×, room 1R, all else as step 1) is run once. The first step that passes is the one switched on.
  If neither passes, nothing is switched on and the owner decides.
- **More than 60** triggered entries: the count is reported to the owner before the switch-on.
- The chosen step is recorded in a dated note here before the switch-on. Only one configuration is ever traded, and
  the choice reads counts, not R, so HYP-0079 stays one trial.

## The stop rule

As DEC-0066 section 4: cumulative R at or under −6R; or, at 30 trades, the 95% bootstrap upper bound of mean R below
zero; or 2027-03-31. It is counted on **HYP-0079's trades only, from the switch-on date**.

## The risk it takes

- **More names, thinner names.** A $1 floor, +20% and 20M float admit names the method trades less often and wins
  less on. The halvings and the 1% budget bound each trade; the day stop bounds the day.
- **No leader check.** Without the sit-out, v3 may enter a lower-ranked name while the top gainer fails.
- **Stale news costs size, not entries.** A fresh story that arrives late leaves a good name at half size.
- **Room unknown passes.** A name with no daily read can be entered. It is journaled.
- **10:00 to 10:30.** v3 holds positions 30 minutes past where v2 was flat.
- **Not blind** (below).

## Not included

- Any change to the exits apart from the time, the day limits, the book or the risk budget.
- Any change to EXP-0062's measures.
- Trading after 10:00 or holding after 10:30.

## Tests (owed by the code pull request)

One unit test or more per changed rule: the news size factor (fresh from either source, stale, unknown, not
compounded, the 0.25 least size with foreign); unknown relative volume at 2M; the 300k and 1M volume floors around
09:30; no leader sit-out; the 1.5R room and room unknown passing; the m1 2-bar leg and the at-most pullback volume;
m2 with one touch; entries to 10:00 on a red day; flat by 10:30; the `v2_*` notes placing no order; and the replay
harness's `--rules v3` and `--rules v3b`.

## Disclosure (what was seen before this record)

- **The source trader's per-name results for 2026-12-02 and 2026-12-03** were seen. A replay of his names on those
  days found 0 of 6 qualified under v2. No v3 count on those days was made.
- **EXP-0061** is the sample v2's thresholds came from. Its counts are cited above.
- **v3's thresholds** come from SPEC-0001's stated ranges and from the counts above, never from P&L. Price $1–20,
  float 20M, change +20%, relative volume 5× and volume 1M sit within SPEC-0001's stated ranges (cited by id only).
  The 300k pre-09:30 volume, the 2M unknown-relative-volume floor, room 1.5R, one m2 touch, the m1 2-bar leg, the
  10:00–10:30 window, the MACD drop and the ladder's step 2 values are the owner's choices from the counts.
- **Not seen:** any result of v2 or v3 on any data. v2 made no trade, so no v2 P&L exists.

## Dated notes

### 2026-12-04: EXP-0063 part 1 passed at step 1; HYP-0079 switched on with `config_a`

- **Counts** (EXP-0063 `results.json`): 86 triggered entries in the 40 sessions 2026-10-08 to 2026-12-03, at most 4
  on any one day; 36 of the 40 sessions had at least one. The go rule (at least 8, at most 4 a day) is met at step 1,
  so step 2 (`config_b`) is not run and `momentum.V3_STEP` stays `"a"`.
- **Over 60.** 86 is above the 60 that EXP-0063 reports to the owner before the switch-on. It was reported in chat on
  2026-12-04 and the owner gave the go-ahead before this change was merged.
- **Switch-on.** `S.switched_on: [HYP-0079]` in `config/risk.yaml`, from 2026-12-04. The stop rule counts HYP-0079's
  closed trades from that date (`S.stop_rule.counts`). DEC-0066 has the matching note.
- No R, exit or P&L was computed or read. The counts are entries before any exit.

### 2026-12-05: EXP-0065 measures v3's entries from signal to fill

- Registered before the first v3 session. EXP-0065 follows each HYP-0079 trigger to an order and a fill over the
  first 10 armed sessions: the fill rate, the spread against the risk per share at the decision, the fill's shortfall
  against the ask, and live entries against EXP-0063's replay on the same sessions. Counts and ratios only; no exit,
  trade R or P&L.
- Its flags (fill rate under 0.50, a median cost of 0.25R or more, live entries under half the replay's) are fixed in
  its `config.yaml`. A flag changes nothing in v3; it is a reason for a new record, decided by the owner.
- No trial: `config/trial_registry.yaml` is unchanged.
