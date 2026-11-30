"""save_day (audit 2026-11-28): the pool file is what says a pool exists, so it is written last, and only once its
pre-market bars are in place. Neither file is ever left half-written."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest

from wt.scanner import pool
from wt.scanner.pool import PoolStats

D = dt.date(2026, 11, 30)


def frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    cands = pd.DataFrame({"date": [D.isoformat()], "symbol": ["GAPR"], "price": [7.3]})
    pmb = pd.DataFrame({"symbol": ["GAPR"], "t": [pd.Timestamp("2026-11-30 09:00", tz="America/New_York")],
                        "o": [7.0], "h": [7.4], "l": [6.9], "c": [7.3], "v": [1000]})
    return cands, pmb


def test_a_failed_bars_write_leaves_no_pool(tmp_path, monkeypatch):
    cands, pmb = frames()
    real = pd.DataFrame.to_parquet

    def to_parquet(self, path, *a, **k):
        if Path(path).parent.name == "pm":
            raise OSError("No space left on device")
        return real(self, path, *a, **k)
    monkeypatch.setattr(pd.DataFrame, "to_parquet", to_parquet)
    with pytest.raises(OSError):
        pool.save_day(D, cands, pmb, PoolStats(), pool_dir=tmp_path / "pool", pm_dir=tmp_path / "pm")
    assert not (tmp_path / "pool" / f"{D}.parquet").exists()      # the desk reads "no pool", as the page says
    assert not list((tmp_path / "pm").iterdir())                    # and no temp file is left behind


def test_a_failed_pool_write_leaves_no_torn_pool(tmp_path, monkeypatch):
    cands, pmb = frames()
    real = pd.DataFrame.to_parquet

    def to_parquet(self, path, *a, **k):
        if Path(path).parent.name == "pool":
            with open(path, "wb") as f:
                f.write(b"PAR1 torn")                            # killed half way through
            raise OSError("killed")
        return real(self, path, *a, **k)
    monkeypatch.setattr(pd.DataFrame, "to_parquet", to_parquet)
    with pytest.raises(OSError):
        pool.save_day(D, cands, pmb, PoolStats(), pool_dir=tmp_path / "pool", pm_dir=tmp_path / "pm")
    assert not list((tmp_path / "pool").iterdir())


def test_both_files_are_written_and_read_back(tmp_path):
    cands, pmb = frames()
    pool.save_day(D, cands, pmb, PoolStats(kept=1), pool_dir=tmp_path / "pool", pm_dir=tmp_path / "pm")
    back = pd.read_parquet(tmp_path / "pool" / f"{D}.parquet")
    assert list(back.symbol) == ["GAPR"] and back.attrs["stats"]["kept"] == 1
    assert list(pd.read_parquet(tmp_path / "pm" / f"{D}.parquet").symbol) == ["GAPR"]


def test_a_day_saved_again_without_bars_replaces_the_earlier_bars_with_none(tmp_path):
    cands, pmb = frames()
    pool.save_day(D, cands, pmb, PoolStats(), pool_dir=tmp_path / "pool", pm_dir=tmp_path / "pm")
    pool.save_day(D, cands, pmb.iloc[0:0], PoolStats(), pool_dir=tmp_path / "pool", pm_dir=tmp_path / "pm")
    again = pd.read_parquet(tmp_path / "pm" / f"{D}.parquet")       # never this pool beside another run's bars
    assert len(again) == 0 and "symbol" in again
