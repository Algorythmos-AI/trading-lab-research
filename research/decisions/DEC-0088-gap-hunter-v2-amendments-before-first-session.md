# DEC-0088: Gap Hunter v2 amended before its first session: room to resistance, the leader, foreign listings, fresh news

- **Status: ACCEPTED on 2026-12-02.** The owner accepted it by merging the pull request that carried it (#792, merged
  at the owner's instruction in chat: "merge on my behalf", then "merge them up"). It takes effect on the host with the
  release that carries the code, and only together with that code.
- **What it settles:** four rules of the method that DEC-0086 left out, added to Gap Hunter v2's frozen rule, and five
  execution choices the record and its code left open.
- **What it changes:**
  - It amends DEC-0086 "The rule (frozen)" and HYP-0076's frozen rule. v2 has never run: no session of it has been
    traded, and no result of it has been seen. The amendment is made before its first session.
  - Every other part of DEC-0086 stays as written, with its dated note of 2026-12-02.
- **Trial:** none new. HYP-0076 keeps its id and stays the one trial of this rule. Family **S** of
  `config/trial_registry.yaml` stays at 5 and the global count at 87. No registry row is added: rows are added only by
  records that change a count, as DEC-0075, DEC-0077 and DEC-0083 did when they changed accepted rules without a new
  trial.
- **Experiment:** EXP-0059, unchanged in id. Its configuration notes the amendment.
- **Depends on:** DEC-0086 (the rule it amends), DEC-0085 (the universe and the asset list), DEC-0081 (the news
  store), DEC-0066 (the book).
- **DEC-0087 (proposed, #787):** its control K is "DEC-0086 as written". Once this record is accepted, control K means
  DEC-0086 as amended by DEC-0088, so the arms are still judged against the rule the paper trial trades.

## Why

On 2026-12-02, after DEC-0086 was accepted and before v2's first session, the owner decided in chat to add four of the
method's own rules and to record some execution choices. The counts below come from the same study of the method's
published 2026 sessions that DEC-0086 used (the owner's notes, kept privately). Only counts are cited here.

- **Room to resistance** is a rule the method states again and again. Its rulebook (the owner's private notes,
  section 13, rule 10) reads it on the **daily** chart: the 200-day SMA and prior daily highs over the price, with
  2× the planned risk to the first of them, or blue sky. For a first pullback the method's target is a retest of the
  day's high and then the next half or whole dollar, so the intraday high is a target there, not resistance. DEC-0068
  required 2:1 room to intraday levels. DEC-0086 listed that as a way DEC-0068 differed from the method and dropped it.
  This record puts room back in the method's own daily form.
- **The leader.** The method rejected 28 names in its sessions because they were not the leading gainer.
- **Foreign listings.** US-listed names won 119 of 169 trades. Chinese names won 34 of 56.
- **Fresh news.** Trades with news won 136 of 210 and trades without it won 98 of 179.
  - The categories were not recorded the same way across sessions, so these rates are not comparable to each other.
    They show only that the method trades both, and treats news as a requirement before the open.
  - After 09:30, news made no difference (DEC-0086 owner reading 3: 7 of 13 against 8 of 14). It stays dropped there.

## The amendments (frozen, added to DEC-0086 "The rule (frozen)")

### a. Room to daily resistance (an entry rule)

- The level is the nearer, above the entry, of:
  1. the 200-day SMA of the split-adjusted daily closes, prior sessions only, when 200 or more prior sessions exist
     (otherwise it is left out);
  2. the nearest prior daily high above the entry over the last 252 sessions, or over whatever history exists (split
     basis, today excluded).
- No entry unless (level − entry) ≥ 2 × (entry − stop). If neither is above the entry, it is blue sky and passes.
- The intraday high and the next half or whole dollar are not resistance under this rule.
- The daily bars are the ones the scanner already reads for each name's day context (about 400 days, split-adjusted).
  A recent listing with no prior high above the entry is blue sky and passes. Only a missing or unreadable daily read
  (no prior bar at all) leaves the room unknown: the entry is refused as `room_unknown`, never passed silently.
- Room is an **entry** check, not a scan rule. It never fails a name in the scan, so a leader with no room, or with
  room unknown, is still the qualified leader: the minute does not sit out, the leader just cannot be entered.
- It is checked on the trigger when the signal is read (`no_room`), and again on the ask the entry pays when the order
  is decided (`no_room` blocker), as DEC-0086's code does for the risk bounds.
- **Revision, 2026-12-02 (before merge).** The first draft of this record read room on the intraday chart (the day's
  high and the next half dollar). That reading refused most first pullbacks, the method's main entry, and does not
  match its rulebook. It was replaced by the daily reading above before the record was merged.

### b. The leader check (a scan rule)

- The leader is the name ranked 1 by % change among **all** names in the snapshot universe priced $2–$20 and up at
  least +30%, before any other rule.
- If the leader fails any qualification rule this minute, no entry is taken at all this minute: the scan sits out.
  - An unknown float that rule 5 does not admit (under 50× relative volume) counts as a failure.
  - The sit-out is journaled as counts and codes (`leader_failed`, and `leader_<code>` for each of its failures).
    No symbol is journaled.
- Otherwise the candidates are the top 3 qualifying names, as before.
- The % change is on the session's split basis. A name that leads on its raw previous close and has no day context yet
  has its context read, so a reverse split cannot make it the leader. The snapshot prefilter puts the previous close
  on today's basis with the session's split factors (raw over split-adjusted previous close, read once a session for
  the universe), so a forward split cannot hide a leader whose raw change reads under +30%. If that read fails, the
  scan fails that minute and reads it again the next.
- A name with no closed bar today still takes part in the ranking. It fails the volume rule, so if it leads, the scan
  sits out.

### c. Foreign listings trade at half size (a size rule)

- A foreign listing trades at half size.
- This halving multiplies with the existing ones. DEC-0086's halvings (first trade, after a loss, unknown float) stay
  one state, as its code reads them, and the foreign halving applies on top: the least size is a quarter.
- **Definition.** The asset list (`data/daily/assets.parquet`) has no country field. A name is foreign when its asset
  name reads as an ordinary share or a depositary share or receipt: the words "Ordinary Shares", "Depositary", "ADS"
  or "ADR" (`wt.data.universe.FOREIGN_RX`). These are the words foreign private issuers list under, and the words
  DEC-0085 stopped reading as a fund.
- **What the proxy misses.** A foreign company listed as "Common Stock" or "Common Shares" is not caught (many
  Canadian, Israeli and Bermudan issuers). A US business domiciled in Ireland or the UK and listed as "Ordinary
  Shares" is.
- The classification comes from the same read of the asset list as the universe. If it is unavailable, every name is
  sized as foreign: unknown is never treated as domestic.
- The method's count is for Chinese names. The rule applies to every foreign listing, because the robot has no
  reliable country of operations.

### d. Fresh news before 09:30 (a scan rule)

- Before 09:30 a name qualifies only with at least one item in the 24 hours before the minute, in DEC-0081's store
  (the same read the scanner already makes for the buyout rule).
- If the news cannot be read, the name fails with `news_unknown`. It never passes silently. That code is counted in the
  scan's failures, and the runner pages on it (a separate change).
- From 09:30 there is no news condition (DEC-0086 owner reading 3).
- Only names that today's bars have not already failed have their news read. The others carry no news code.

## Dated notes

### 2026-12-02: execution choices

The owner approved these in chat on 2026-12-02. They decide what the record and its code left open. They change no
rule, threshold or score above. No result of v2 was seen.

- **e. MACD seed.** The 12/26/9 EMAs are run over the previous session's one-minute closes (04:00 to 20:00, split
  adjusted to today's basis, the last 390), then today's. This read is made with the name's day context.
  - If the seed is not available and there are fewer than 35 closes, the MACD is undefined. An undefined MACD is not a
    veto.
  - DEC-0086's code vetoed it as `macd_warmup`, which blocked a fresh name for about its first 35 printed minutes.
- **f. Bid over the stop.** No entry unless the bid at the decision is at least $0.01 above the stop (`bid_at_stop`).
  DEC-0086's code measured the signal and the risk from the trigger and the ask only.
- **g. Size from the worst fill.**
  - Risk per share = (ask + the entry pad) − (stop − the exit pad), each pad the lesser of $0.10 and 3% of its price.
  - This replaces the stop distance + $0.02.
  - The risk budget, the halvings and the settled-cash cap are unchanged.
- **h. m2 reads live.**
  - **Volume.** m2's volume check reads the forming minute's volume, over the mean of the 20 closed bars before it.
    The forming volume is the snapshot's minute bar when it is the current minute's. Otherwise it is today's
    daily-bar volume less today's closed bars. If neither can be read, the newest closed bar is used, as DEC-0086's
    code did, and the journal row says so (`vol: closed`, against `vol: live`).
  - **The level.** The level is read on the live price: the next whole or half dollar above it, or the day's high if
    that is nearer.
  - **A level broken this minute.** A level the price has broken in the forming minute is the level being broken. It
    must be over the newest close and at or under the price less $0.01, and the price must be no more than the entry
    pad over its trigger. So a trigger is live once a trade prints over it, and a jump far past a level waits for the
    next one.
- **i. The opening auction bar.** The 09:30 bar is excluded from the red-volume veto (the highest-volume red bar within
  15 bars).

### 2026-12-03: DEC-0087 withdrawn

DEC-0087 was withdrawn on 2026-12-03, before any session. The line above on its control K, and its listing under
"Not included", have nothing left to apply to. Nothing in this record changes.

## The risk it takes

- **Recent listings are read on less history.** Under 200 prior sessions there is no 200-day SMA, and the highs are
  those the listing has. Many small-cap movers are recent listings, and most read as blue sky.
- **A name with no daily read at all cannot be entered** (`room_unknown`, journaled as a blocker). It can still lead
  and qualify.
- **Room on the daily chart is coarse.** A gapper up +30% or more is often above every prior daily high in the last
  year, so it reads as blue sky. The rule mostly bites on names still under a recent daily high or the 200-day SMA.
- **Split adjustment.** The levels are only as good as the feed's split adjustment (DEC-0085).
- **The leader check sits out whole minutes,** and a thin name up sharply on a few prints can hold the scan out until
  it fades or qualifies. The journal counts these minutes (`leader_failed`).
- **The foreign test is a name proxy** (above).
- **Fresh news depends on DEC-0081's store.** An outage fails every name before 09:30 as `news_unknown`. The runner
  pages, and no entry is taken.

## Not included

- Any change to the exits, the day limits, the risk budget or the window.
- Any change to DEC-0087's arms beyond what its control K means.

## Tests

One unit test or more per rule and choice:
- `tests/unit/test_mom_setups.py`: daily room (a prior daily high, the 200-day SMA, blue sky, unknown, and the
  intraday high not counted, a 50-session listing as blue sky), bid over the stop, worst-fill size, foreign halving, MACD seed and undefined
  MACD, m2 level and live volume, red volume and the auction bar.
- `tests/unit/test_momentum_scan.py`: news before and after 09:30, news unknown, the leader.
- `tests/unit/test_scan_s_mom.py`: the forming volume, the news read, the seed, foreign names, the leader on the split
  basis, the daily levels from prior sessions (a 50-session listing included), and a leader without room that keeps
  the minute live.
- `tests/unit/test_runner_s_mom.py`: a replayed day under a prior daily high takes no entry.

## Disclosure (what was seen before this record)

- **The owner's decisions in chat on 2026-12-02:** the four rules and the execution choices above.
- **The method's counts used:** those in "Why", from the same private study DEC-0086 used:
  - US-listed against Chinese names, 119 of 169 against 34 of 56;
  - with news against without, 136 of 210 against 98 of 179, which are not comparable rates;
  - news after 09:30 making no difference;
  - 28 rejections for not leading;
  - room to resistance as a repeated stated rule, read on the daily chart (the rulebook, section 13, rule 10; cited by
    number only).
- **Not seen:** any result of v2 on any data. It has never run, and no backtest of it has been run.
