# DEC-0085: The stock universe admits ordinary and depositary shares; baselines and share counts on the session's split basis

- **Status: ACCEPTED on 2026-12-02.** The owner accepted it by merging the pull request that changed this line
  from PROPOSED (2026-12-02). His words in chat: "Those 5 written are good", then "merge all of them".
- **What it settles:**
  - which listed names are stocks, for every job that builds a stock universe;
  - that names newly admitted get daily history;
  - that relative-volume baselines and share counts are read on the session's split basis;
  - that the asset list is refreshed.
- **What it changes:** the inputs of every job that builds a stock pool from the date the correction is live on the
  host (the **switch date**, below). No rule, threshold or score changes.
- **Code:** pull request #779 (`fix/universe-data-correction`).
- **Depends on:**
  - DEC-0003 (data sources);
  - DEC-0010 (the round-3 forward trials, whose pools are built "from 09:00–09:25 full-universe snapshots");
  - DEC-0064 (SIP only);
  - DEC-0068 (the Gap Hunter funnel, which reads the 09:25 pool's columns).
- **Hypothesis / experiment:** none. This is a data correction, not a trial. It counts in no family.

## What happened

Gap Hunter made no fill in its first six sessions (2026-11-23 to 12-01). On 2026-12-02 the owner asked why, and the
study of those sessions found four data faults. Each of them made the 09:25 pool miss or mis-read names the method is
built for.

1. **Foreign issuers were dropped as funds.**
   - `FUND_RX` in `src/wt/data/universe.py` matched the bare words "Shares" and "Depositary".
   - So every "Ordinary Shares", "American Depositary Shares" and "Common Shares" listing was flagged `is_fund_like`
     and left out of every stock universe: about 1,250 active names, mostly foreign small caps.
   - Two names the method traded in the period (2026-11-25 and 2026-11-30) were never scanned for this reason.
2. **The asset list and the share-count tables were stale.**
   - `data/daily/assets.parquet` and the EDGAR tables were last built on 2026-09-27.
   - No job rebuilds either of them.
3. **Newly admitted names would have no history.**
   - `build_day` starts from the store's rows for the prior session, so a name with no prior-day row is never scanned.
   - The nightly `update_daily` fetched only the symbols already in the base chunks.
   - So fixing the filter alone would admit nothing.
4. **Reverse splits poisoned the baselines.**
   - Relative volume compared a session's pre-market volume with raw pre-split volumes.
   - Share counts were the filed counts, from before the split.
   - On 2026-12-01 a name with a 1-for-about-100 reverse split six sessions earlier read 1.4× relative volume and an
     unknown float. In post-split shares it had a float of about 0.5M and very high relative volume.

## Decision

1. **One definition of a stock**, `stock_universe()`, used by `build_daily`, the forward test's pool and the
   pre-market routine.
   - A name is a stock when its name does not read as a fund or a preferred security.
   - Bare "Shares" and "Depositary" no longer count as fund words. ETF, ETN, fund, index, trust, notes, warrants,
     rights, units and blank-check names stay out. Preferred securities are still recognised by their own words.
   - Also required: no dot or slash in the symbol, not warrant-like, and one to five capital letters.
2. **History for the newly admitted names.**
   - `scripts/backfill_daily.py` writes SIP raw daily bars from 2024-06-01 for active universe names that no base
     chunk holds.
   - The nightly update fetches the base symbols plus any active universe name still missing.
3. **Split basis.**
   - Pre-market relative-volume baselines are read on the session's share basis, through the split factors.
   - EDGAR share counts are scaled by the splits after the count's cover-page date.
   - Names with a split-like move have their factors fetched again.
4. **Refresh.**
   - The asset list is written atomically and can be refreshed alone.
   - A weekly job refreshing the asset list and the EDGAR tables follows in its own pull request. It changes an
     owner path.
5. **Switch date.** The first session on which the host has the release carrying #779, and the owner has run the
   asset refresh, the backfill and the EDGAR rebuild (in that order).

## What it does to running trials

- **Round 3 (HYP-0010 to HYP-0019, DEC-0010):**
  - Their forward pools take the corrected universe from the switch date.
  - A dated note in DEC-0010 marks the date.
  - Sessions before it and sessions after it are reported apart wherever a round-3 result is read.
- **Gap Hunter (HYP-0072):** closed by DEC-0086 before the switch date, so it never runs on the corrected pool.
- **Nothing frozen moves.** `tests/unit/test_frozen_golden.py` passes unchanged: no source hash and no golden moved.

## The risk it takes

- **More, and less familiar, names.** Foreign listings bring halts, thin books, offerings and reverse splits more
  often. The selection rules that judge them are unchanged here; DEC-0086 sets Gap Hunter's own filters.
- **Share counts for foreign issuers are thinner.**
  - Of the 941 active newly admitted names, 660 have an EDGAR share count. The other 281 read as float unknown.
  - Under DEC-0068 an unknown float fails a hard check, so those names stay out of Gap Hunter until a count is
    found.
- **Split factors depend on the feed.** A split the factor table does not know is not corrected. The split-like
  re-fetch narrows this but does not close it.

## Tests

From #779:
- `tests/unit/test_universe.py`:
  - the name table both ways;
  - one definition shared by every caller;
  - the atomic write;
  - `update_daily` with new names, and with a failure among them;
  - backfill chunks beating update rows;
  - resume and the dry run.
- `tests/unit/test_split_baselines.py`:
  - a reverse split inside the window through a real `SplitStore`;
  - share counts scaled by splits.

## Not included

- No change to any selection rule, threshold or score.
- `features.build_candidates` (the watchlist trial's builder) keeps raw pre-market baselines; only its share count
  is scaled.

## Owner steps (after the release, outside market hours, on the host)

1. `PYTHONPATH=src .venv/bin/python -m wt.data.universe --assets-only`
2. `PYTHONPATH=src .venv/bin/python scripts/backfill_daily.py --dry-run`, then without `--dry-run`
3. `PYTHONPATH=src .venv/bin/python -m wt.data.edgar`

Then add the switch date to this record as a dated note.

## Disclosure (what was seen before this record)

- **Gap Hunter's own journal for 2026-11-23 to 12-01:** counts and reason codes per rule and minute, the orders
  placed and cancelled, and the 09:30 one-minute volumes of its picks. No R and no P&L.
- **The source trader's published sessions for 2026:** the names he traded, his times, prices, floats and relative
  volumes, and whether each trade was a win or a loss, by his own account. Two of his names in the period were found
  in the asset list flagged as funds.
- **Not seen:** any Gap Hunter or round-3 result computed on a corrected pool.

## Dated notes

### 2026-12-03: switch date

The switch date is **2026-12-03** (the New York session of that date). The host runs Release #796 (main
`026a5fae`), which carries #779. Before that session the owner ran, in order:
- the asset refresh (`wt-universe-refresh`, 2026-12-03 00:20 UTC);
- the backfill (`scripts/backfill_daily.py`, finished just before the rebuild);
- the EDGAR rebuild (`python -m wt.data.edgar`, 01:38 UTC).

An EDGAR rebuild also ran between the refresh and the backfill; the last one, after the backfill, is the one in force.
Counts only: 5,324 active names in the stock universe, 1,008 of them new to the daily history (all 1,008 returned
bars), 155,146 share-count rows over 10,151 CIKs. The note in DEC-0010 carries the same date.

