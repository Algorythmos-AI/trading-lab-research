# Him and the lab, side by side

What we already do, what we lack, and what happens to each gap. Status follows [`rules.md`](rules.md).

| Area | His practice | The lab today | Gap | Action |
|---|---|---|---|---|
| Instruments | /NQ, /ES and QQQ/SPY/SPX options off the same levels; liquid single names. From mid-November 2026 his day trades are futures only (/NQ /ES /GC /YM) on prop accounts | US stocks, ETFs and their options; no futures | futures | rejected: the same levels on QQQ and SPY carry the same signal |
| Level source | daily, weekly and 4-hour charts, drawn as zones | `src/wt/options/levels.py`: day, week, month, pre-market, averages, supply/demand zones | swing highs and lows, event candles, gaps, prior ATH, overnight | new codes ONH/ONL, SWH/SWL, EVH/EVL, GAPH/GAPL, ATH (tag only) |
| Triggers | B&R, retest rejection, Reclaim Ripper, trap | OC-RETEST, OC-REJECT on 2-minute bars; O-RECLAIM-PDL on hourly closes | fast reclaim, trap | ended with no verdict (DEC-0059; fast-reclaim arm HYP-0047 and trap arm HYP-0046, shadow) |
| Opening candle | the first candle's low as a level, traded on a break and retest or a reclaim (R34) | `src/wt/options/levels.py` marks no opening-candle level | opening-candle low | testing (HYP-0081, proposed) |
| Time of day | 09:30 to about 11:00 | clone 10:00 to 14:30; B checked from 10:00 | afternoon trades he would skip | ended with no verdict (DEC-0059; early arm HYP-0042/0043, tag) |
| Ranges | no options trades in the middle of a range | `Tape.word` marks "range" but does not block | stand-aside rule | ended with no verdict (DEC-0059; NTZ arm HYP-0034/0035, tag) |
| Gaps | fill first; no gap-up longs; no early gap-down shorts | `levels.state` marks gaps; no rule uses it | gap rule | ended with no verdict (DEC-0059; gap arm HYP-0036/0037, tag) |
| Leaders | semis confirm Nasdaq trades | SPY versus VWAP gate | SMH gate for QQQ | ended with no verdict (DEC-0059; leader arm HYP-0038/0039, tag) |
| Events | trade before FOMC; trim before earnings; event candle as a level | FOMC and macro blackouts; earnings blackout | event candle level | new EVH/EVL codes |
| IV | avoids buying high IV | quotes carry IV; no rule uses it | IV cap | ended with no verdict (DEC-0059; IV arm HYP-0040/0041, tag) |
| Exits | scale out; trail a runner; technical exits | -25% stop, breakeven at +25%, +50% target, 5-minute time stop | the right tail | ended with no verdict (DEC-0059; runner arm HYP-0044/0045, shadow); the right tail is still untested |
| Stops | beyond the structure, so a wick does not take out a right idea (R36) | -25% of premium | stop at structure | deferred |
| Re-entry | re-enters at the same level after a wick-out once the hold shows (R35) | 20-minute cooldown on a name after a loss (`name_cooldown_after_loss_min`) | re-entry rule | deferred: conflicts with the cooldown |
| Size | one and done; scale down after losses | 1 contract; 5 entries a day; loss latches | one-and-done rule | deferred |
| Expiry | matched to the expected hold | 0DTE or nearest | expiry rule | deferred |
| Swings | daily and weekly B&R, 1 to 3-month options, LEAPS | none | a swing family | deferred: needs its own spec |
| Discretion | sizes up on clean structure; reads order flow | none, by design | | rejected |

The arms were pre-registered in DEC-0041 (pull request #342) before any result was viewed. Tag arms placed no orders;
shadow arms logged virtual trades only; neither changed EXP-0029. They stopped booking on 2026-11-18 (DEC-0059) and
close with no verdict, so none of their rules is adopted or rejected.
