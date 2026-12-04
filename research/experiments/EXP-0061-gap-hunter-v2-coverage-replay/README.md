# EXP-0061: Gap Hunter v2 coverage replay

A counts-only check of Gap Hunter v2's scan and entry triggers, run before v2 trades its first paper session. It asks
whether the v2 code reproduces what it was described from. It uses the method's 2026 traded names, the same sample
behind HYP-0076, DEC-0086 and its amendment DEC-0088 (being written in the pull request "DEC-0088 amends Gap Hunter
v2"). The frozen configuration is `config.yaml`.

## Why

DEC-0086 turned the method's pre-market momentum rules into code, and EXP-0059 will judge that code in paper. Before
the first session, this check asks a narrower question: on the days the trader traded, would v2 have seen his name?
For each name it asks whether v2 would have qualified it, ranked it, and had its trigger live. When the answer is no,
it records the rule that said no. A rule that fails on most of his own names is a bug or a misreading, so it is found
here and not after weeks of paper sessions.

## What it is not

- **Not P&L.** No exit is simulated, and no R or profit is computed for v2. The trader's own win, loss and exit fields
  are dropped when the file is loaded and never joined. AGENTS.md rule 2 holds because this record is registered
  before any run, the smoke day included.
- **Not a tuning run.** Only mechanical bug fixes may follow from it, such as a wrong unit, a wrong basis or a
  misread field. No threshold may change because of it, because this is the sample the thresholds were described from.
- **Not a trial.** It adds nothing to `config/trial_registry.yaml`.

## How

`scripts/replay_check_v2.py` drives v2's own pure functions without changing them:

- the scan's rules and ranking (`wt.scanner.momentum`);
- the minute reader (`wt.live.scan_s.MomScanner` and its helpers);
- the entries and vetoes (`wt.live.setups_live.mom_signal`).

It serves them a session rebuilt from the consolidated tape (SIP), as of a replay clock (`wt.live.replay`). The
approximations are listed in `config.yaml`:

- the candidate set stands in for the whole-market snapshot;
- quotes come in two passes;
- the trigger is read from the bar.

Every v2 call goes through one small adapter block in the script, so the amended functions of DEC-0088 can replace
the current ones with a small change.

## Run

It runs once, on the final integration SHA, after the DEC-0088 and v2 execution pull requests merge. A dated note
here then adds:

- the SHA;
- the date;
- the request count and runtime;
- `results.json`, which holds counts and codes only.

Before that, `--live-check 2026-12-01` runs one session as a plumbing check. Its counts are not part of the result,
and its cache is deleted before the full run.

## Reports

Reports carry counts, reason codes and ids only. They never carry a symbol, a price, a headline, a setup name or any
of the trader's result fields (AGENTS.md, "Data classes").

## 2026-12-02: the run

- **SHA:** integration `0b9f683f` (DEC-0088, #792), plus the `--shard k/n` flag this pull request adds to the
  script. #793 changes no qualification, ranking or trigger function, so the result stands for the release.
- **Run:** 6 shards side by side on the Mac, about 55 minutes, 24,844 market-data requests and 671 SEC
  requests (SIP, the lab's data key). The scratch cache was deleted by `summary`.
- **Deviation from config.yaml:** each of the 6 shards ran with its own 900-a-minute limiter, so the run as a whole
  could exceed the registered 1,000-a-minute cap at a peak (its average was about 450 a minute; the data plan allows
  10,000). The flag now divides the cap across the shards. Nothing in the counts depends on the request rate.
- **Days:** 157 sessions. One session (2026-06-18) failed its data read twice (HTTP error) and is not in
  the counts.
- **His in-window names:** 222. Under the rule as amended by DEC-0088:
  - 4 qualified at his entry minute; 1 of those ranked in the top three; none both
    ranked and triggered (`c_and_b` 0).
  - The first failing reason: the price and +30% prefilter 131 (53 under +30%,
    24 outside $2-20, 26 with no print at that minute,
    28 other); no fresh news item in the 24 hours (DEC-0088 rule d) 47;
    unknown RVOL 24; float 9; the rest under 5 each.
- **Whole market:** candidates in 489 of 23757 scanned minutes;
  names listed that he did not trade on 7 sessions.

### Reading against the go rule

The switch-on plan of 2026-12-02 asked that at least about a third of his in-window names be listed, or a mechanical
fault be ruled out first; the run lists about 2%. The reasons are the rule's own thresholds, not a reading fault: most of his names were under +30% or
outside $2-20 at the minute he entered, or had no news item in the archive in the 24 hours before. Two codes could
be replay artefacts and are not settled here: `prefilter_no_print` (the replay's snapshot at that minute had no
trade) and `prefilter_other` (passes price and change on the raw close but is not in today's asset list, most likely
a listing that has since gone). Neither applies to a live session, which reads the current list and live snapshots.

A known approximation in the counts after qualification: the replay's trigger readings pass the daily room only.
Neither setup gets the live runner's MACD seed (m1 and m2 both), m2 also lacks the forming-minute volume, and the first
trigger read has no price (reviews of #796 and #799). It touches only the trigger and veto counts (`c_trigger`,
`d_veto`, `m_at_entry`), not the qualification counts above.

No threshold is changed on this result (DEC-0088; the pre-registration rule). It means v2 will list few names and
trade rarely; the owner decides the switch-on with that known. EXP-0059's 30 trades or 20 sessions still decide it.
