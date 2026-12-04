# His options handling, mapped onto our clone

Our options clone (family O, `config/options_clone.yaml`, EXP-0029) buys one call or put on a 2-minute trigger at a
marked level. This page sets his habits beside each part of it. Rule numbers point to [`rules.md`](rules.md).

| Part of a trade | The clone today | What he does | What we test |
|---|---|---|---|
| Where | marked levels: PDH/PDL/PDC, previous week and month, pre-market, averages, supply/demand | the same, plus swing highs and lows, event candles, gaps, prior ATH, overnight (R04, R05) | new level codes, tagged only, not in the frozen strong set; the opening candle's low (R34) is testing under HYP-0081 (proposed) |
| Trigger | retest within 6 bars and 1 ATR; rejection wick at a strong level | same two, plus reclaim after a sweep and trap after a failed push (R08, R09) | ended with no verdict (DEC-0059; fast-reclaim arm HYP-0047 and trap arm HYP-0046, shadow) |
| When | entries 10:00 to 14:30, flat by 15:10 | most entries 09:30 to about 11:00; no late-day trades (R16) | ended with no verdict (DEC-0059; early arm HYP-0042/0043, tag: 10:00 to 11:00 against the rest). Earlier than 10:00 is blocked by ATR warm-up and deferred. |
| Market filter | name and SPY on the right side of VWAP | semis must agree for Nasdaq trades (R15); no trades in the middle of a range (R13); gap rules (R14) | ended with no verdict (DEC-0059; leader arm HYP-0038/0039, NTZ arm HYP-0034/0035 and gap arm HYP-0036/0037, tags) |
| Contract | nearest expiry, spread at most $5, one contract, premium at most $1,500 | expiry fits the hold (R23); shares or futures when the option is poor (R24); avoid high IV (R21) | ended with no verdict (DEC-0059; IV arm HYP-0040/0041, tag); the expiry rule is deferred |
| Stop | -25% of premium; breakeven after +25% | small losses at a level fail (R20); the stop sits beyond the structure (R36) | stop at structure deferred |
| Exit | +50% or the next level; 5-minute time stop | part off at the first target, runner trails the EMA to the next level, technical exits only (R19) | ended with no verdict (DEC-0059; runner arm HYP-0044/0045: a virtual second lot that moved to breakeven at +25% and trailed the 2-minute EMA9 to the next level or 15:10) |
| Per day | 5 entries, 2 per name; pause after 2 losses; stop after 3 | one and done after a winner (R26); re-enters at the same level after a wick-out (R35) | deferred; R35 conflicts with the 20-minute cooldown after a loss |

## Why the exit matters most

His results, as he tells them, come from a few large winners: 100% to 200% on runners, with many small losses.
The clone takes +50% or leaves after five minutes, which cuts off exactly that tail. If the clone's entries have any
edge, a trailing runner is where it would show. The runner arm (HYP-0044/0045) was built to measure this on the
clone's own fills, with the entries and contracts unchanged. It stopped booking under DEC-0059 and ends with no
verdict, so the question is still open.

## Why the tags came first

Tag arms (NTZ, gap, leader, IV, early) placed no orders. Each split the clone's own decisions into two groups and
compared them, so they could not change EXP-0029 and would have shown which of his filters helped before any of them
stopped a trade. They stopped booking under DEC-0059 with too few sessions for a verdict; none of these filters is
adopted or rejected.
