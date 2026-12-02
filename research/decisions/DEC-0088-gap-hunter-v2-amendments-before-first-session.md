# DEC-0088: Gap Hunter v2 amended before its first session: room to resistance, the leader, foreign listings, fresh news

- **Status: PROPOSED (2026-12-02).** The owner accepts it by merging the pull request that carries it. It takes
  effect on the host with the release that carries the code, and only together with that code.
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

- **Room to resistance** is a rule the method states again and again. DEC-0068 required 2:1 room. DEC-0086 listed
  that as a way DEC-0068 differed from the method and dropped it. This record puts it back, in the method's own form.
- **The leader.** The method rejected 28 names in its sessions because they were not the leading gainer.
- **Foreign listings.** US-listed names won 119 of 169 trades. Chinese names won 34 of 56.
- **Fresh news.** Trades with news won 136 of 210 and trades without it won 98 of 179.
  - The categories were not recorded the same way across sessions, so these rates are not comparable to each other.
    They show only that the method trades both, and treats news as a requirement before the open.
  - After 09:30, news made no difference (DEC-0086 owner reading 3: 7 of 13 against 8 of 14). It stays dropped there.

## The amendments (frozen, added to DEC-0086 "The rule (frozen)")

### a. Room to resistance (an entry rule)

- No entry unless (target level − entry) ≥ 2 × (entry − stop).
- The target level is the nearer of:
  - the day's high, if it is above the entry;
  - the next whole or half dollar above the entry.
- If the entry is at a new high of day, the next whole or half dollar is the level.
- The day's high is the highest high of the closed one-minute bars from 04:00. A live price over it is the move
  itself, so an entry at or over it is at a new high.
- It is checked on the trigger when the signal is read (`no_room`), and again on the ask the entry pays when the order
  is decided (`no_room` blocker), as DEC-0086's code does for the risk bounds.

### b. The leader check (a scan rule)

- The leader is the name ranked 1 by % change among **all** names in the snapshot universe priced $2–$20 and up at
  least +30%, before any other rule.
- If the leader fails any qualification rule this minute, no entry is taken at all this minute: the scan sits out.
  - An unknown float that rule 5 does not admit (under 50× relative volume) counts as a failure.
  - The sit-out is journaled as counts and codes (`leader_failed`, and `leader_<code>` for each of its failures).
    No symbol is journaled.
- Otherwise the candidates are the top 3 qualifying names, as before.
- The % change is on the session's split basis. A name that leads on its raw previous close and has no day context yet
  has its context read, so a reverse split cannot make it the leader.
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

## The risk it takes

- **Room to resistance will refuse most first pullbacks.** An m1 trigger sits under the leg's high, which is usually
  the day's high. So m1 passes only when the pullback is deep and its newest bar is narrow: the room to the high must
  be twice the pullback's own range.
  - The synthetic first pullback the v2 tests used (a 2-cent room for 9 cents of risk) now fails with `no_room`.
  - v2 may take fewer trades than DEC-0086's description suggests, and EXP-0059 may need longer to reach its minimum
    of 30 closed trades.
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
- `tests/unit/test_mom_setups.py`: room, bid over the stop, worst-fill size, foreign halving, MACD seed and undefined
  MACD, m2 level and live volume, red volume and the auction bar.
- `tests/unit/test_momentum_scan.py`: news before and after 09:30, news unknown, the leader.
- `tests/unit/test_scan_s_mom.py`: the forming volume, the news read, the seed, foreign names, the leader on the split
  basis.
- `tests/unit/test_runner_s_mom.py`: a replayed day with no room takes no entry.

## Disclosure (what was seen before this record)

- **The owner's decisions in chat on 2026-12-02:** the four rules and the execution choices above.
- **The method's counts used:** those in "Why", from the same private study DEC-0086 used:
  - US-listed against Chinese names, 119 of 169 against 34 of 56;
  - with news against without, 136 of 210 against 98 of 179, which are not comparable rates;
  - news after 09:30 making no difference;
  - 28 rejections for not leading;
  - room to resistance as a repeated stated rule.
- **Not seen:** any result of v2 on any data. It has never run, and no backtest of it has been run.
