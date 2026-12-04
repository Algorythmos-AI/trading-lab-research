# EXP-0060: two shadow arms beside Gap Hunter v2

The shadow experiment for HYP-0077 (rank 1 only) and HYP-0078 (no MACD veto), under DEC-0087. Its configuration is
in `config.yaml`; it is frozen when DEC-0087 is accepted.

- **Runs:** in `wt.live.runner_s` beside HYP-0076, journal only. It places, cancels and changes no order.
- **Baseline:** control K, DEC-0086 as written, filled by the same simulator as the arms.
- **Switched on:** only by the owner, after acceptance, release and deploy (`S.shadow_on`).
- **Counts first.** No R is read before each arm has 30 closed trades and 20 sessions, and the control has 30
  closed trades.
- **Reports:** carry ids, counts and statistics only. They never carry symbols, headlines or setup names.

**Withdrawn on 2026-12-03** with DEC-0087, before any session: never built, run or read. The reasons are in
DEC-0087, "Withdrawn".
