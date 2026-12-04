# EXP-0059: Gap Hunter v2, the pre-market momentum rule

The forward paper experiment for HYP-0076, under DEC-0086 as amended by DEC-0088 before the first session. Its configuration is frozen in `config.yaml`.

- **Runs:** in `wt.live.runner_s` (job `paper-s`) on the host, from 07:00 New York time.
- **First session:** the first one after both of these:
  - DEC-0085's data correction is live, with the asset refresh, backfill and EDGAR rebuild done;
  - DEC-0086 is accepted.
- **Counts first:** counts are reported from the first session. No R is read before 30 closed trades and 20 sessions.
- **Reports:** carry ids, counts and statistics only. They never carry symbols, headlines or setup names.

## 2026-12-04: ends with HYP-0076 (DEC-0090, proposed)

When DEC-0090 is accepted, HYP-0076 closes, superseded with no verdict. It ran about 2 sessions and made no closed
trade, so this experiment reads no R. EXP-0063 is the forward experiment of HYP-0079, Gap Hunter v3.
