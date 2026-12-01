"""Backfill daily bars for stock-universe names that no base chunk holds (DEC-0085). Resumable.

The daily store's base chunks (data/daily/chunks/chunk_<nnnnn>.parquet) were built once from the asset list of the
day, and the nightly update fetched only their symbols. A name admitted to the universe later (the corrected fund
filter, a new listing) therefore had no daily row: the pool needs the prior day's row and its chart history, so it
never saw the name. This fetches SIP raw daily bars from START for every ACTIVE universe name (wt.data.universe.
stock_universe) that no base chunk holds, into data/daily/chunks/chunk_bfill_<nnnn>.parquet.

Naming: load_daily and load_daily_tail treat every chunk_*.parquet that does not start with chunk_zupd_ as a BASE
chunk, so a backfill row beats a nightly update row of the same symbol-day (the update was fetched minutes after the
close), and forward_test.update_daily counts these symbols as base symbols from then on. "chunk_bfill_" sorts after
"chunk_<digits>" and never collides with build_daily's positional names. Each file is written atomically.

Resumable: a name in any base chunk, an earlier backfill chunk included, is never asked for again, so a stopped run
picks up where it stopped. A name the vendor has no bars for is asked again next run (counted, never an error).
Not build_daily's positional resume: that one skips chunk i by position, which is wrong once the symbol list moves.

Usage (on the host, after the asset refresh `python -m wt.data.universe --assets-only`, outside market hours):
  PYTHONPATH=src .venv/bin/python scripts/backfill_daily.py --dry-run     # counts only, no request
  PYTHONPATH=src .venv/bin/python scripts/backfill_daily.py [--per-minute 100] [--limit N]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from wt.data import universe  # noqa: E402
from wt.data.alpaca import AlpacaREST, sip_safe_end  # noqa: E402
from wt.ops.safeio import atomic_replace  # noqa: E402

START = "2024-06-01"          # ~2.5 years: more than PoolConfig.daily_lookback (300 sessions) plus the tail margin
BATCH = 200
PREFIX = "chunk_bfill_"
_NUM = re.compile(rf"^{PREFIX}(\d+)\.parquet$")


def chunk_dir() -> Path:
    return universe.DAILY.parent / "chunks"


def base_symbols(chunks: Path) -> set[str]:
    """Symbols held by any base chunk (every chunk_*.parquet but chunk_zupd_*), earlier backfills included."""
    out: set[str] = set()
    for f in sorted(chunks.glob("chunk_*.parquet")):
        if not f.name.startswith("chunk_zupd_"):
            out |= set(pd.read_parquet(f, columns=["symbol"]).symbol)
    return out


def todo(chunks: Path, assets: pd.DataFrame) -> tuple[list[str], dict[str, int]]:
    """The active universe names no base chunk holds, and the counts a dry run prints."""
    active = universe.stock_universe(assets, active_only=True)
    have = base_symbols(chunks) if chunks.exists() else set()
    need = sorted(active - have)
    return need, {"universe_active": len(active), "held": len(active & have), "to_fetch": len(need),
                  "batches": -(-len(need) // BATCH)}


def next_index(chunks: Path) -> int:
    nums = [int(m.group(1)) for f in chunks.glob(f"{PREFIX}*.parquet") if (m := _NUM.match(f.name))]
    return max(nums, default=-1) + 1


def fetch(a: AlpacaREST, batch: list[str], start: str, end: str) -> pd.DataFrame:
    """One batch; on a failure, symbol by symbol so one bad name never costs the batch."""
    try:
        return a.bars(batch, "1Day", start, end, feed="sip", adjustment="raw")
    except Exception as e:  # noqa: BLE001 — isolate the bad symbols
        print(f"  batch failed ({e.__class__.__name__}); retrying per symbol", flush=True)
    parts = []
    for s in batch:
        try:
            parts.append(a.bars([s], "1Day", start, end, feed="sip", adjustment="raw"))
        except Exception as e:  # noqa: BLE001
            print(f"    skip one symbol ({e.__class__.__name__})", flush=True)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=universe.COLS)


def run(a: AlpacaREST, chunks: Path, assets: pd.DataFrame, start: str = START, end: str | None = None,
        limit: int | None = None) -> dict[str, int]:
    need, counts = todo(chunks, assets)
    if limit is not None:
        need = need[:limit]
    end = end or sip_safe_end()
    chunks.mkdir(parents=True, exist_ok=True)
    k = next_index(chunks)
    got, empty = 0, 0
    for i in range(0, len(need), BATCH):
        batch = need[i:i + BATCH]
        df = fetch(a, batch, start, end)
        df = df[df.symbol.isin(batch)] if len(df) else df
        held = set(df.symbol) if len(df) else set()
        got, empty = got + len(held), empty + len(batch) - len(held)
        if len(df):                    # no bars at all: no file, and the names are asked again next run
            atomic_replace(chunks / f"{PREFIX}{k:04d}.parquet", df[universe.COLS].to_parquet)
            k += 1
        print(f"  {min(i + BATCH, len(need))}/{len(need)} names asked; {got} with bars", flush=True)
    return {**counts, "asked": len(need), "with_bars": got, "no_bars": empty}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--dry-run", action="store_true", help="print the counts only; no request is made")
    ap.add_argument("--per-minute", type=int, default=100, help="request budget (shared limiter)")
    ap.add_argument("--limit", type=int, default=None, help="ask for at most this many names")
    ap.add_argument("--start", default=START)
    args = ap.parse_args(argv)
    assets = pd.read_parquet(universe.ASSETS)
    if args.dry_run:
        _, counts = todo(chunk_dir(), assets)
        print(" ".join(f"{k}={v}" for k, v in counts.items()))
        return
    out = run(AlpacaREST(per_minute=args.per_minute, shared=True), chunk_dir(), assets, args.start, limit=args.limit)
    print(" ".join(f"{k}={v}" for k, v in out.items()))


if __name__ == "__main__":
    main()
