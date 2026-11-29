# Evidence backups, anchors and the primary lease

These run on the GCP host ([gcp-host.md](gcp-host.md)); they were designed for the OCI host of ADR 0004, which was
never provisioned. `wt-install-units` enables the backup timers only when the host's secrets hold `RESTIC_REPOSITORY`.

## Nightly (wt-backup.timer, 19:30 ET after the forward test)
`python -m wt.ops.backup nightly`:
1. Verifies the hash chains of every desk's ledgers. A break in the forward ledger or the paper journal writes
   `var/evidence/chain-broken` (paper-B entries off, exits still managed) and pages "Evidence chain broken". A break
   in the options clone's journal writes `var/options/chain-broken`: the clone arms with entries off (`off:
   evidence-chain`) while it exists, and exits are still managed.
2. `restic backup` of `var/`, `data/live/`, `logs/` (Saturdays also `data/`) to R2 bucket `wt-backups`.
3. Writes `anchors/<ET-date>.json` (line count and head hash of each chain) to R2 bucket `wt-anchors`,
   write-once. "already anchored with DIFFERENT heads" means history was rewritten after anchoring: investigate
   before anything else.
4. Writes `var/dashboard/evidence_digest.json` for the dashboard.

**Chain broken.** Compare the ledger with the last anchor and the restic snapshots (`restic snapshots`,
`restic restore <id> --target /tmp/x --include <ledger>`). Once explained and repaired, the owner removes the
desk's flag, `var/evidence/chain-broken` or `var/options/chain-broken` (and records why in
`research/lessons_learned/`). The clone reads its flag when it arms, so a removal takes effect at the next session.

## Weekly restore test (Saturday 12:00 ET)
`python -m wt.ops.backup restore-test` restores the latest snapshot's ledgers into a temp dir and verifies their
chains. A failure means the backups can't be trusted: fix before the next session.

## Pruning (by hand, monthly; no timer runs it)
`python -m wt.ops.backup prune` keeps 45 days. The bucket lock protects `data/` and `snapshots/` for 30 days, so
some objects can't be removed yet; that is expected ("unable to remove" is a warning). Alert at 8 GB (R2 free is 10).

## R2 setup (owner, once)
Buckets `wt-backups` (lock: prefixes `data/` and `snapshots/`, 30 days), `wt-anchors` (lock: whole bucket, 400
days), `wt-leases` (no lock). One API token per bucket (Object Read & Write, that bucket only). Vault secrets:
`R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `RESTIC_REPOSITORY`
(`s3:https://<account>.r2.cloudflarestorage.com/wt-backups`), `RESTIC_PASSWORD` (also in your password manager:
without it the backups are unreadable). Initialise once: `restic init`.

## The primary lease
The QQQ rule's lease is `wt-leases/paper-b`. Its job is retired (DEC-0069, 2026-11-20), so nothing takes that
lease any more; the object stays in the bucket. While the job ran: on the VM, paper B armed entries only while it
held `wt-leases/paper-b` (20 h, the store's clock). Refused
("held by …", "lost a race", "unreachable") means entries off, exits managed, page "no primary lease".
**Break it** (owner, only when the other holder is certainly stopped): `python -m wt.ops.lease break`.

Sleeve S (job `paper-s`, DEC-0066) has a lease of its own in the same bucket, `wt-leases/paper-s`, with the same
rules and the same token: neither lease says anything about the other. Refused means sleeve S's entries are off,
its exits are managed, and the page is "Sleeve S: no primary lease". Break it with
`python -m wt.ops.lease break paper-s` (`make lease-break LEASE=paper-s`). A console checkout takes no lease.

The options clone (job `paper-o`) has its own lease too, `wt-leases/paper-o`, with the same rules and the same token
(since the audit of 2026-11-28; before it the clone took no lease). Refused, or any doubt, means the clone's entries
are off for the session, its exits are managed, the journal row `lease` says why, and the page is "Options clone: no
primary lease, entries off" (`options-clone:lease`, priority 4); it clears when a session holds the lease. Break it
with `python -m wt.ops.lease break paper-o` (`make lease-break LEASE=paper-o`). A shadow host and a console checkout
take no lease.

## Shadow role
`WT_ROLE=shadow` (Vault) makes the VM's runner turn entries off for every session and wraps its broker so any
order call raises. Its dashboard snapshots (key id `DASHBOARD_KEY_ID`) land in `shadow/latest.json` until the
dashboard's `PRIMARY_HOST` names it.
