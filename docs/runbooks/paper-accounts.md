# Paper accounts

> **Gap Hunter is paused, and its account (…JU0) now belongs to QuantDesk (owner's decision, 2026-12-23, Sydney).**
>
> - **Why:** QuantDesk (the `quantdesk-*` repos) needs a paper account of its own for its options paper period, and
>   Alpaca allows three per login. It disarms on any position or order it did not send, so the two cannot share one.
> - **Done at Alpaca, 2026-12-22 about 18:05 UTC, with no position and no open order:** new orders suspended
>   (`suspend_trade`), options trading level 2, no shorting, margin multiplier 1.
> - **Still the owner's to do on the host:** Gap Hunter's own kill switch,
>   `sudo -u wt make -C /home/wt/trading kill DESK=s REASON="account lent to QuantDesk"`. The suspension is lifted
>   for QuantDesk, so it does not replace the kill switch.
> - **Do not** remove that kill switch, lift the suspension, change the account's settings or place an order in …JU0
>   from this repo until the owner says Gap Hunter has an account again. An order Alpaca refuses in `paper-s` during
>   the pause is expected, not a fault to fix.
> - **Not affected:** the options clone (…3VG), market data (…Y7I) and every other job. No rule, record or experiment
>   of Gap Hunter changed; sessions in the pause are missing data, not zero-trade sessions.

> **Market data (…Y7I): options trading level lowered from 3 to 2 (owner's decision, 2026-12-23, Sydney).**
>
> - **Done at Alpaca, 2026-12-22 about 20:21 UTC,** in the account's Configure page, and read back after a reload.
>   Nothing else on the account changed: not its key pair, not its other settings.
> - **Why:** QuantDesk repeats its broker stop test there on 2026-12-23, from 09:45 New York, and the answer must come
>   from the same level as …JU0, which is 2. That test places a few small paper option orders in …Y7I.
> - **Effect here:** none expected. The level limits which option orders the account may place, not market data, and
>   no job of this repo places orders in …Y7I. Leave it at 2 until the owner says otherwise.
> - Alpaca now shows this account as "Market data (host)", its name in the table below.

The owner has **three** Alpaca paper accounts, under one login (Alpaca allows three paper accounts per login). There
is no fourth, and there is no "QQQ account": QQQ and QQQM are tickers, not accounts. Accounts are named here as the
owner named them in Alpaca, with the last three characters of the account number only (this repo is public).

| Alpaca name | Account | Key pair | Used by now | Places orders |
|---|---|---|---|---|
| Market data (host) | …Y7I | `APCA_API_KEY_ID` / `APCA_API_SECRET_KEY` | the market-data jobs (routine, forward test, pipeline check, deploy gate), `options-live`'s market data (never its positions), research scripts, hand-run tools on the Mac | no job, since the QQQ rule was retired (DEC-0069) |
| Lab options clone (host) | …3VG | `APCA_CLONE_KEY_ID` / `APCA_CLONE_SECRET_KEY` | the options clone (`paper-o`) | yes: the clone's option orders |
| QuantDesk options trader (Gap Hunter's, **paused, lent to QuantDesk: see the top**) | …JU0 | `APCA_S_KEY_ID` / `APCA_S_SECRET_KEY` | until 2026-12-22, the stock desk, Gap Hunter (`paper-s`, `wt.live.runner_s`) | yes, for the rule in `S.switched_on`: HYP-0072 (DEC-0076, the rotation) since 2026-11-25, in place of HYP-0071 |

Where each pair lives (host checked 2026-11-25, read-only; Mac 2026-11-20):

- Host (`/run/wt-secrets/env`): `APCA_API_*` (…Y7I), `APCA_CLONE_*` (…3VG) and `APCA_S_*`. `APCA_OPTIONS_*` is not
  set.
- Mac (`~/trading/.env`): `APCA_API_*` (…Y7I) and `APCA_S_*` (…JU0).
- No two pairs share a key.

## History (so the records read right)

- **Until about 2026-11-17 the host used a fourth account**, "Manual options (mine)" (…ISF). Its key pair was on the
  host as both `APCA_API_*` and `APCA_OPTIONS_*`, so the QQQ rule (`paper-b`), the options clone and the owner's
  hand-placed option trades all shared it. Every order of the QQQ rule's paper book (the nine QQQM trades of
  2026-10-19 to 2026-11-11 in `data/live/journal.jsonl`) was placed there, not in …Y7I.
- About 2026-11-17 the pairs were split: `APCA_API_*` → …Y7I (then named "Paper Trading", renamed "Robot B stocks
  (host)"), `APCA_CLONE_*` → …3VG (then "Shadow GCP", never traded before; renamed "Clone options (host)").
- **2026-11-20:** the owner deleted …ISF to make room for Gap Hunter's account (…JU0, first named "Bounce Hunter
  (sleeve S)"). Its keys were removed from the host. The QQQ rule's orders and the hand-placed option trades went
  with it; the repo's journals and the forward ledger are the only record of them left.
- …Y7I has held one AAPL share since 2026-04-16, bought by hand. The owner sold it on 2026-11-20 (one share at
  350.50, filled 10:02 UTC). Checked afterwards: all three accounts have no position and no open order.
- **2026-12-23 (Sydney):** two accounts were renamed in Alpaca on the owner's instruction, so that each name says who
  trades there: …JU0 from "Gap Hunter" to "QuantDesk options trader", and …3VG from "Clone options (host)" to "Lab
  options clone (host)". …Y7I had already become "Market data (host)". Only the names changed: not a key pair, not a
  setting. Older records and a few code comments and messages keep the earlier names. The last three characters are
  what identify an account.

## Rules for agents

- **Never create, delete, rename or reset an account, and never generate or regenerate a key pair.** Those are the
  owner's, in Alpaca's own pages. A reset revokes the pair everywhere it is used (`keys-and-feeds.md`).
- Name an account by its Alpaca name and the last three characters, as in the table. Do not call any account the
  "QQQ account" or "Robot B's account" in new text: Robot B's QQQ rule is retired and never traded in …Y7I.
- Before a plan step depends on which account a pair reaches, check it read-only (below). Do not trust an older
  note, this one included.

## Checking which account a pair reaches (read-only)

On the host, as `wt`, with the env file loaded: for each pair, `GET https://paper-api.alpaca.markets/v2/account`
and print `account_number` and `status`, then `GET /v2/positions` and `GET /v2/orders?status=open` and print
counts. Print no key, no secret and no balance. `make keys-check` shows which pair a Python tool will use, without
any value.
