# DEC-0086: Gap Hunter v2, the pre-market momentum rule

- **Status: ACCEPTED on 2026-12-02.** The owner accepted it by merging the pull request that changed this line
  from PROPOSED (2026-12-02) with the owner readings as revised in "Owner readings: checked against the evidence". His words in chat: "Those 5 written are good", then "merge all of them".
- **What it settles:** how Gap Hunter finds its name, when it may enter, its two entries, its exits and its day limits.
- **What it changes:**
  - It replaces DEC-0068's selection and entries, and DEC-0076's rotation, as the rule Gap Hunter trades.
  - HYP-0072 closes (dated note in DEC-0076).
  - The book, its limits, the day stop and the stop rule of DEC-0066 stay as they are, except where this record adds
    a limit.
- **Trial:** 1 new, HYP-0076, in family **S** of `config/trial_registry.yaml` (now 5). Forward only. The global count
  stays at 87.
- **Experiment:** EXP-0059.
- **Depends on:**
  - DEC-0085: the corrected universe and the split-basis baselines. HYP-0076 does not start before DEC-0085's switch
    date.
  - DEC-0066: the US$600 book.
  - DEC-0064: SIP only.
  - DEC-0081: the news store.
- **Arm:** paper, on the Gap Hunter account. No shadow: the owner chose to switch on directly (2026-12-02).

## Why

In its six sessions from 2026-11-23 to 12-01, Gap Hunter placed two orders and filled none.
- On four of those days, every one of its entry rules was blocked all morning by its own first-minute volume floor.
- Its picks were stale former runners whose 09:30 minute traded under 100,000 shares.

On 2026-12-02 the owner asked for the robot to follow the method it was built from more closely. A study of about 340
of the method's published 2026 sessions (the owner's notes, kept privately) found that the robot differed in almost
every respect:

| | The method's sessions, 2026 | DEC-0068 |
|---|---|---|
| Entries | 184 of 213 timed entries were between 07:00 and 09:30 ET | from 09:30 only |
| Name | the leading % gainer right now, found live; most first alerts 07:00–09:00 | one pick fixed at 09:25 |
| Float | median 1.25M; 247 of 268 under 10M | up to 50M |
| Relative volume | median about 380×; 115 of 119 at 5× or more | 2× or more |
| Change | median +100%; 170 of 183 at +30% or more | gap of 4% or more |
| Price | 323 of 363 between $2 and $20 | $1–20 |
| Stops | 10–25 cents under a pullback low | structural, with 2:1 room required |

DEC-0068's rule stays on record. This rule replaces it as what Gap Hunter trades.

## The rule (frozen)

All times are New York. Bars are SIP one-minute bars from 04:00, with extended hours included. VWAP is the session
VWAP from 04:00.

### The scan

Each minute from 07:00 to 09:30, the whole-market snapshot is read, over the DEC-0085 stock universe. A name
**qualifies** at that minute when all of these hold:
1. **Price.** The last price is between $2.00 and $20.00.
2. **Change.** It is up at least +30% on the prior regular-session close.
3. **Relative volume, by time of day.**
   - Today's volume from 04:00 to this minute is at least 5× the average volume over the same window in the prior
     20 sessions, on the session's split basis (DEC-0085).
   - A whole-day average would read low before the open, so it is not used. The method's own scanner reads
     relative volume as a rate.
4. **Volume.** Today's volume so far is at least 1,000,000 shares.
5. **Float.** Shares outstanding, on the split basis, are at most 10M.
   - A name with an unknown count may be a candidate only at rank 1, with relative volume of at least 50×, and it trades at
     half size.
6. **Spread.** The quoted spread is at most 1.5% of the price, and at most $0.10 when the price is under $10.
7. **Not a buyout** (DEC-0081's buyout reading).
8. **No recent offering while weak.** It is not true that the name filed an offering prospectus in the last 30
   sessions and is up less than +50%.
9. **Not on the back side of an early move.** It is not true that the day's high was made before 07:00 and the price
   is more than 25% below it.
10. **Price is at or above VWAP.**

The qualifying names are ranked by % change, with dollar volume as the tie-break. The **top 3** are candidates.

At each minute, the highest-ranked candidate with a live trigger and no day-limit lockout takes the entry. One
position is held at a time. When no name qualifies at a minute, nothing is entered that minute.

### The entries (on a candidate; one-minute bars)

- **m1, first pullback.**
  - A leg of at least 3 bars making higher highs, or at least +10% off its swing low.
  - Then 1 to 3 bars whose highs stay under the leg's high. Their average volume must be below the leg bars'
    average.
  - **Trigger:** a trade above the prior bar's high, by $0.01.
  - **Stop:** the pullback's low, minus $0.01.
- **m2, level break and hold.** The level is the next whole or half dollar above the price, or the day's high if
  that is nearer.
  - Setup: at least 2 bars in the last 10 touched the level without closing over it.
  - **Trigger:** a trade at the level plus $0.01, while the current bar's volume is above its 20-bar average.
  - **Stop:** the level minus the larger of $0.05 and half the 14-bar one-minute ATR.
- **Vetoes.** No entry while any of these hold:
  - MACD(12,26,9) on one-minute closes is at or below its signal line.
  - Price is under VWAP.
  - The pullback has given back more than half of the leg.
  - Any of the last 3 bars is a topping tail: upper wick at least 2× the body and at least half the range, on volume
    above the 20-bar average.
  - The session's highest-volume bar is red and is within the last 15 bars.
  - Price is more than 2 ATR(14) above the 9-bar EMA.
  - The clock reads 09:30:00–09:30:59.
- **Risk per share.** The stop distance must be between $0.03 and 5% of the entry price. Otherwise no entry.

### Orders

- **Entry:** a limit buy at the ask plus the lesser of $0.10 and 3% of the price, `extended_hours`, time in force
  day. It is cancelled if not filled within 60 seconds.
- **Exits:** sent as limit sells at the bid minus the lesser of $0.10 and 3% of the price. No stop orders rest at the
  broker: pre-market accepts limit orders only, so the runner watches the stop.

### Exits (the first that applies)

1. **Stop:** the bid is at or under the stop.
2. **Quick fail:** no new high within 3 minutes of the fill.
3. **First target.** Half the position is sold at the first target: the next whole or half dollar at least 1R above
   the entry, or entry + 2R if none is nearer. The stop then moves to the entry.
4. **The rest goes out on any of:**
   - the first bar to trade under the prior bar's low;
   - a one-minute close under the 9-bar EMA;
   - a topping-tail bar (as in the vetoes).
5. **Time:** everything is flat by 10:00.

### Day limits (added to DEC-0066's)

- **Entries:** at most 4 a day, at most 2 in one name, and none in a name after a losing trade in it that day.
- **First trade:** at half size.
- **After any losing trade:** the next one is at half size.
- **Give-back:** once the day's realised P&L has reached +1R, no new entry after it falls to half its peak.
- **After 09:30:** entries only while the day's realised P&L is above zero.
- **Last entry:** 09:30, or 10:00 under the previous rule.

### Size

- **Risk budget:** 1.0% of book equity per trade, the book's own limit (EXP-0051 `risk_pct_per_trade`). The halvings
  above apply.
- **Shares:** risk budget ÷ (stop distance + $0.02), capped by settled cash ÷ the limit price. Same-day sale proceeds
  are unsettled (T+1), so later entries size from what is left.
- **Zero shares** means no entry, journaled.

### What is journaled

Every minute:
- the number of qualifying names;
- each candidate's rule state for m1 and m2, with its rank, as reason codes like DEC-0068's.

For every order and exit, as DEC-0068 journals them. Pages stay symbol-free.

## Owner readings: checked against the evidence (2026-12-02)

The owner asked for each reading to be challenged, not taken as written. Each one was checked against the method's
2026 traded names (counts from the private notes), the data the robot will actually have, and the book's own limits.
No result of this rule was used.

1. **The +30% change gate: kept.**
   - Below +30%, the method won 4 of 10 trades with a known change.
   - At +30% or more it won 116 of 145.
   - Its median entry came 5 minutes after the first alert, so the gate costs little time.
2. **The 10M float cap: kept.**
   - Under 5M: 151 of 204 won. From 5M to 10M: 13 of 17. From 10M to 20M: 8 of 13.
   - The stated 20M cap admits the weakest band.
3. **The 09:30–10:00 extension: changed.** The fresh-news condition is dropped; the green-day condition stays.
   - After 09:30, trades with fresh news won 7 of 13 and those without won 8 of 14, so news made no difference.
   - The cushion is the method's own stated rule.
4. **Risk per trade: changed from 1.5% to 1.0%.** The book (EXP-0051) caps every trade at 1.0%, and this record
   does not loosen the book.
5. **Unknown float: kept** (rank 1, 50× relative volume, half size).
   - Of the method's 261 distinct traded symbols, 214 have a share count in the EDGAR tables, and 65 of its 81
     foreign names do.
   - About 1 name in 5 would read as unknown. Excluding them would drop a real part of the method; admitting them
     freely would trade names with no supply check.

Two further changes came out of the same check:

6. **Relative volume is read by time of day,** not against the whole-day average (scan rule 3).
   - The whole-day ratio is small before the open: 1M shares by 07:30 on a name averaging 0.5M a day reads 2×.
   - That would hold back early entries, and the method made 50 of its timed entries before 07:30.
7. **Top 3 candidates, not rank 1 only.**
   - The method traded two or more names on 111 of its 202 recap days.
   - Its later names of the day won 40 of 58, against 104 of 135 for the first.
   - Rank 1 alone would also flip between names from minute to minute.

## The risk it takes

- **Pre-market books are thin.** Paper fills can be kinder than real ones. EXP-0059 reports the fill against the
  quote, and DEC-0074's cost haircuts, beside the paper R.
- **The method's edge relies on things a robot does not see:** level 2, the tape, the "obvious" stock. The proxies
  above are coarse, and some of the method's filters (spoofed offers, insider selling) have no proxy.
- **Its statistics are self-reported,** from sessions the author chose to publish. They set the thresholds here only
  as a description of what it trades, never as an expected result.

## Not included

- The method's dip buys, curls and VWAP reclaims. Their win rates in its own sessions sit near 50%.
- Halt-band (LULD) management.
- Hot and cold market regimes, and size scaling by regime.
- Adds to a winner.
- Short sales.
- Any trading after 10:00.

## Tests (for the code pull request)

- Unit tests per qualification rule, per entry, per veto and per exit.
- A replay on synthetic days for each of these:
  - a first pullback;
  - a level break;
  - a stop;
  - a half-off then trail;
  - the 10:00 flat;
  - the give-back stop;
  - a spread refusal;
  - a settled-cash cap;
  - an unknown-float half size.

## Disclosure (what was seen before this record)

- **Gap Hunter's journal, 2026-11-23 to 12-01:** counts, reason codes, orders placed and cancelled, and the 09:30
  one-minute volumes of its picks. No R and no P&L.
- **The method's published 2026 sessions (about 340 videos):**
  - the names it traded;
  - its times, prices, floats, relative volumes and changes;
  - its patterns;
  - whether each trade was a win or a loss, by its author's account.

  Its statistics are quoted in "Why". The thresholds above were set from its stated rules and from the description of
  what it trades.
- **Not seen:** any result of this rule on any data. No backtest of it has been run.

## Dated notes

### 2026-12-02: execution choices the record left open, applied before the switch date

The owner approved these in chat on 2026-12-02 after an audit of the code (#783). They decide what this record does
not say. They change no rule, threshold or score above, and they apply from the first session the v2 code runs, before
DEC-0085's switch date. No result of this rule was seen.

- **Day-trade guard.** The account's equity, day-trade count and pattern-day-trader flag are read at most once a
  minute. With equity under US$25,000 and 3 or more day trades counted, no new entry is taken (`pdt_guard`): the
  broker could refuse a 4th day trade in 5 sessions, a closing sale included. An exit is never held back by it.
- **Exits that do not fill.** Before 09:30 each missed limit sale widens the pad below the bid (1x, 2x, then 3x the
  lesser of $0.10 and 3%), and the owner is paged after the third miss. From 09:30, two missed limits are followed by a
  market sale; at 10:00 an open position is sold at the market at once. Each step is journaled.
- **A position with no runner.** A v2 position held while no runner process is alive pages "v2 position unprotected"
  (priority 5), from the outside watch, every minute in the live-document job's window.
- **A stale last trade.** No entry is decided on a last trade older than 30 s before 09:30, or 10 s from 09:30.
- **Journal fields for EXP-0059.** Whether the settled cash capped the size; the half sale's fill price and quantity;
  the broker's fill times on the entry and every exit; the slippage of each leg in cents and in R, the entry against the
  ask it was decided on and each sale against its decision bid.

### 2026-12-02: amended by DEC-0088 before the first session

DEC-0088 (proposed 2026-12-02; the owner accepts it by merging) amends "The rule (frozen)" before v2's first session.
It adds four of the method's own rules: room to daily resistance, the leader check, half size for foreign listings, and fresh
news before 09:30. It also records five execution choices. HYP-0076 keeps its id, and family S its total. No result of
this rule was seen. Once DEC-0088 is accepted, "the rule" here means this record as amended by DEC-0088.

### 2026-12-02: execution fixes after the code audit (#793), applied before the switch date

An audit of the v2 code before its first session found ways a position could be left unwatched or sold blind. #793
fixes them. Three of the fixes change when the stop and the entry fire, so they are recorded here. They change no rule,
threshold or score, and no result of this rule was seen.

- **A stub bid is not a stop.** A bid at or under the stop counts when a last trade at or under the stop confirms it
  (at any age), or when the quoted spread is at most 3x the spread at entry. A bid that stays at or under the stop for
  20 s without that confirmation is honoured anyway, and the owner is paged the first time a trade's stop goes
  unconfirmed.
- **An exit's quote is fresh** when the quote or the last trade is within the quote-age limit, because a thin
  pre-market book can hold one quote for longer than that. The entry rule is unchanged.
- **A minute with no print is not a stale bar** when the name has traded since that minute.
- The others are execution only. The stop is decided every 2 s while v2 holds shares. A part-filled entry is watched
  and its remainder cancelled before the shares are sold. No sale, market sale included, is sent without a fresh bid,
  and a halted name at 10:00 pages. The 09:30 vetoes use the time the entry is decided. The scan runs on its own thread
  inside a deadline. The day's limits are rebuilt after the startup booking, at real fill prices. The arming checks
  page when an input is missing. News that cannot be read makes new entries wait (every name would fail its buyout
  and fresh-news rules as unknown), pages, and is read again once a minute until 10:00; entries resume when it answers.


### 2026-12-04: superseded by DEC-0090 (proposed)

DEC-0090 proposes Gap Hunter v3, a new trial (HYP-0079), in place of this rule. When DEC-0090 is accepted, HYP-0076
closes: superseded, no verdict. It ran about 2 sessions and made no closed trade. Its journal rows stay as they are.
EXP-0059 ends with it. This record, as amended by DEC-0088, stays on record as v2's rule, and every part of it that
DEC-0090 does not change stays in force for v3. v2's rules keep running each minute as counts-only `v2_*` notes. No
result of this rule was seen.
