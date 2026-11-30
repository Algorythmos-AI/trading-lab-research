# DEC-0083: a closed trade's exit price is read again before it is estimated

- **Status: ACCEPTED on 2026-11-30.** The owner approved it for merge (#761). It takes effect on the host with the
  release that carries it.
- **Evidence:** the 2026-11-28 repository audit (code reading, re-verified on 2026-11-30 against `integration`). No
  P&L was read for this record.
- **Kind:** an execution and booking fix in the stock desk's runner (`src/wt/live/runner_s.py`). It changes no rule:
  no signal, stop price, target, size, limit, latch or stop line, and no frozen config. It adds one fail-closed entry
  block (`exit_unpriced`, below) for the minutes a closed trade waits to be booked. HYP-0071's rule
  (DEC-0068) and its rotation, HYP-0072 (DEC-0076, the trial switched on in `config/risk.yaml`), are untouched.
- **Desks:** the stock desk, Gap Hunter (`wt.live.runner_s`), and every plan it books (its gap plan, adopted
  positions). Robot B (`runner_b`) books its own trades and is not changed. The options clone is not affected.

## What happened

When a trade closes, the order manager reads the average fill of the plan's sells (`OMS.exit_fill`). If that read
fails (a transport error) or finds no filled sell yet, `OMS._close` leaves `exit_fill_price` empty and the runner's
`book` tries once more. If that try fails too, the same call books the trade at once:

- the exit price is taken as the plan's stop, and the journal's `trade_closed` row says `exit_price_estimated: true`;
- the virtual account is booked with proceeds at that price;
- the running desk counts the trade as -1R toward the day stop.

Nothing reads the price again afterwards: the comment in `book` said "retried on the next poll", but once the row is
journaled no later call books it. So a read that fails for a few seconds after a fill turns a real result into a
guess for good. The guess can be wrong either way: a winning exit is counted as a loser, and a stop that filled
through its price (a gap) is counted as -1R instead of worse. The cumulative stop rule (`wt.risk.stop_rule`) leaves
estimated trades out.

A restart did not count such a trade as the running desk did. `day_state` rebuilds the day stop from the journaled
`R`, which for an estimated trade is the stop's R. For a plan whose stop had trailed, that R can be 0 or positive,
while the running desk had counted -1R. Its docstring already said "a trade with no real exit price counts as a
loser of unknown size (R taken as -1)".

## What changes

- **Read again, for a bounded time.** When `book` finds no exit price, it does not book the trade. The plan waits in
  `unpriced`, and every poll reads its sells again. The journal says so once (`exit_price_pending`).
- **The bound.** After `EXIT_PRICE_WAIT_S` (300 s) without a price, the trade is booked as today: estimated at the
  stop, `exit_price_estimated: true`, -1R. At the session's end every waiting plan is booked at once (estimated if
  still unread), so nothing is left unbooked overnight.
- **A restart counts an estimated trade as -1R** (`day_state`), the same as the running desk.
- While a plan waits, its virtual-account booking, its `trade_closed` row and its "closed its trade" notice wait
  with it. Exits, stops and the flat checks are not touched: the trade is already closed at the broker.
- **No entry while a trade waits.** Its cost has not come off the account's settled cash and its proceeds are not
  in the unsettled cash yet, so an entry checked and sized on that cash could be one the booked account refuses. The
  entry gates add `exit_unpriced` while any plan waits; the blocked signal is journaled as every other block is.
- The wait starts at the open at the earliest, so a plan from an earlier session booked before the open gets the
  full wait once the polls begin. The `trade_closed` row says how long it waited (`exit_price_waited_s`).
- The read-again step has its own error guard: a booking that raises is journaled (`book_error`) and never costs the
  poll its exit management.

## The risk it takes

- For up to 300 s after a close whose sells cannot be read, the day stop has not counted the trade yet. Gap Hunter
  and its rotation take one trade a day (the day's attempt is settled by the fill), so no second entry depends on
  that count inside the wait. A rule that trades more than once a day would see the day stop up to 300 s late. An adopted position's close does not feed the day stop.
- No new entry for up to 300 s after such a close. Under Gap Hunter that matters when a position held from an
  earlier session closes before the day's trade: the day's entry waits for the booking. If the day's trigger is
  reached inside the wait, the day's attempt ends as missed, as it does under any other entry block. An order
  already resting is not cancelled by the block.
- The journal row and the virtual account are written up to 300 s later than now in that case. Readers that look
  for the trade during the wait (the dashboard's Today view, the status header) see it closed at the broker but not
  yet booked.

## Tests

`tests/unit/test_runner_s.py`, whole sessions replayed:

- a stop-out whose first three sell reads fail is booked at its real fill (the stop less slippage), not estimated,
  and journals `exit_price_pending` (fails without this change);
- a stop-out whose sells are never read is still booked, estimated at the stop, when the wait ends, not at the
  session's end (`exit_price_waited_s` within the bound);
- no entry is placed while a closed trade waits, and the blocked signal names `exit_unpriced` (fails without the
  block);
- `day_state` counts an estimated row with `R` 0.5 as a loser of -1R (fails without this change).

## Not included

- The cumulative stop rule (`wt.risk.stop_rule`) still leaves estimated trades out. Counting them would change a
  rule and needs its own record.
- `OMS._close` still swallows a failed read; the runner now handles it.
