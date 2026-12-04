# DEC-0089: SEC filings read as Gap Hunter v2's fresh news, in shadow only

- **Status: ACCEPTED on 2026-12-04.** The owner accepted it by merging the pull request that changed this line from
  PROPOSED (2026-12-04, #804), at the owner's instruction in chat. The shadow takes effect on the host with the release
  that carries its code, and EXP-0062's span starts on the first session that release runs.
- **What it settles:** a second reading of DEC-0088 rule d (fresh news before 09:30) from SEC filings, made in shadow
  beside the live reading and journaled as counts.
- **What it changes:** nothing that trades. Rule d keeps reading DEC-0081's store, and HYP-0076's rule is unchanged.
  The shadow places, cancels and changes no order, and it never delays one (below).
- **Trial:** none. Nothing is added to `config/trial_registry.yaml`.
- **Experiment:** EXP-0062 (counts only).
- **Depends on:** DEC-0088 rule d (the reading it shadows), DEC-0081 (the store rule d reads), DEC-0086 (the scan).

## Why

The live sessions of 2026-12-02 and 2026-12-03 raised the question of whether DEC-0081's store can see news on the
morning it moves a name. An audit of the store's own archive (2026-11-11 to 2026-12-01, 25,706 items, timing only) says
it cannot be relied on to:

- The store publishes in batches. About a third of all items land between 09:02 and 09:04 New York; other batches
  land near 03:02, 14:02 and 17:32.
- Of the 3,810 items whose link carries the wire's date, 70% arrive the same day, 27% the next day and 3% two days
  later. Of the 217 items whose link carries the wire's minute, the median lag is 3.1 hours, the 90th percentile 16.3
  hours, and 15% arrive within an hour.
- Half of the dated items that arrive before 09:30 are the previous day's news.

So before 09:30, rule d mostly asks whether a name had news the day before. SEC filings carry an acceptance time to the
second and are free to read. For the four morning catalysts of those two sessions that the audit looked at, the store
had none before 09:30. SEC filings had two (6-K forms accepted at 08:00 and 09:05 New York). The other two came out
on a press wire whose feed refuses automated readers, so no free source would have had them.

### Disclosure

Before this record was written, the agent read the method trader's published recaps of 2026-12-02 and 2026-12-03,
including his own per-name results, and replayed v2's rules on his names. v2 took no trade on either day, so no v2
result exists. This record changes no rule. Any later record that changes rule d's source must repeat this disclosure.

## The shadow reading (frozen)

- **News forms:** 8-K, 6-K, 425, SC TO-T, SC TO-C, SC14D9C, 424B1, 424B4, 424B5. Amendments are not news.
- **Fresh:** a news form accepted (`acceptanceDateTime`, UTC) in the 24 hours up to and including the scan's minute.
  The window is rule d's.
- **Read from:** the SEC submissions JSON of the name's CIK (the scanner's existing `sec_get`), read again when its
  last read is 60 seconds old or more. A failed read is not kept.
- **Which names:** before 09:30 only, the names whose news rule d read at that scan (today's bars have not failed
  them). Names whose only failing code is `news` are read first.
- **Never in an entry's way:** the shadow runs only at a scan with no candidate. It makes at most 10 SEC reads a scan.
  Each read runs on the shadow's own single worker, and the scan stops waiting for it at 5 seconds from the shadow's
  start or at its own deadline, whichever is sooner; while a read is still running, no new one starts. The
  names left are counted as skipped. A scan that ran out of time before reading the store has no names here and
  records nothing.
- **Never fails the scan:** any error in the shadow is one `news_shadow_error` count, and the scan is journaled as
  usual.
- **Journal (counts in `mom_scan.notes`):**
  - `news_shadow_both`, `news_shadow_sec_only`, `news_shadow_store_only`, `news_shadow_neither`;
  - `news_shadow_unknown` (no CIK or no SEC answer) and `news_shadow_skipped` (a candidate scan, the cap, or the time);
  - `news_sole` (names whose only failing code is `news`) and `news_sole_sec` (of those, the ones SEC calls fresh);
  - `news_shadow_error` (the shadow failed at that scan).
  - A name whose day context the deadline cut short is compared on the store's answer as read, although rule d failed
    it as unread. It is never in `news_sole`.
- **Where:** the live runner (`wt.live.runner_s`) switches it on. Replays and tests leave it off.

## What may follow

- A change of rule d's source, for example "the store or an SEC news form", is a new record amending DEC-0088. It is
  chosen from EXP-0062's counts, never from a P&L of the names it would add.
- A press-wire source joins the shadow only through a dated note here, once a source exists whose terms allow
  automated reading. GlobeNewswire and Accesswire refused an automated reader on 2026-12-04 (HTTP 403). PR Newswire's
  public feed holds only its latest 20 items and names no ticker.

## Not included

- No change to rule d, DEC-0081's store, the other scan rules, the entries or the exits.
- No paid news feed (the owner's choice of 2026-11-26 stands).

## Dated notes

### 2026-12-04: DEC-0090 (proposed) pre-empts the shadow; EXP-0062 keeps counting

DEC-0090 (proposed) makes fresh news a size factor in Gap Hunter v3 (HYP-0079), not a gate. Fresh is an item in
DEC-0081's store or an SEC filing through this record's reader, in the 24 hours before the minute. This answers the
question "What may follow" left open, by the owner's decision of 2026-12-04, before EXP-0062 has run its span.

EXP-0062 keeps counting:

- From v3's switch-on, its span counts the sessions HYP-0079 is armed, not HYP-0076. Its 20-session count carries on
  across the switch.
- `news_sole` stays v2's notion. It is read from the counts-only `v2_*` notes v3 keeps for v2's rules.
- Its other measures are unchanged.

Nothing else in this record changes.
