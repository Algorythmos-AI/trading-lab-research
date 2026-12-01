"""DEC-0085: pre-market volume baselines and share counts are put on the session's share basis, so a reverse split
inside the baseline window no longer inflates the baseline (and deflates relative volume) by the split ratio.
Fake data client, temporary factor and share tables; no network."""
import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pandas as pd

from wt.data import edgar
from wt.data.corpactions import SplitFactors, split_like_move
from wt.scanner import pool as pool_mod
from wt.scanner.features import adjust_pm_volume
from wt.scanner.pool import DailyIndex, PoolConfig

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
_spec = importlib.util.spec_from_file_location("build_pool", ROOT / "scripts/build_pool.py")
bp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bp)

D, P = dt.date(2024, 3, 1), dt.date(2024, 2, 29)
S = P - dt.timedelta(days=9)                      # a 1:100 reverse split, inside the 20 baseline sessions
DAYS = [P - dt.timedelta(days=k) for k in range(40, -1, -1)]
NY = "America/New_York"


def ts(day, hhmm):
    return pd.Timestamp(f"{day} {hhmm}", tz=NY).tz_convert("UTC")


def raw_daily():
    """RVSX: 0.05 on 100M shares a day before the split, 5.00 on 1M after (same dollar volume, as a split leaves it).
    STDY: a steady name that never split."""
    rows = []
    for day in DAYS:
        pre = day < S
        rows.append({"symbol": "RVSX", "date": day, "o": 0.05 if pre else 5.0, "h": 0.05 if pre else 5.0,
                     "l": 0.05 if pre else 5.0, "c": 0.05 if pre else 5.0, "v": 1e8 if pre else 1e6})
        rows.append({"symbol": "STDY", "date": day, "o": 4.0, "h": 4.0, "l": 4.0, "c": 4.0, "v": 1e6})
    return pd.DataFrame(rows)


class Client:
    """Minute bars on D (RVSX 5.50 = +10%, STDY 4.40 = +10%, 5,000 shares every 3 minutes) and split-adjusted
    daily history (the vendor knows the split)."""

    def __init__(self):
        self.adj_calls = []

    def bars(self, symbols, timeframe, start, end, feed="sip", adjustment="raw"):
        if timeframe == "1Day":
            assert adjustment == "split"
            self.adj_calls.append(sorted(symbols))
            raw = raw_daily()
            raw = raw[raw.symbol.isin(symbols)].copy()
            pre = (raw.symbol == "RVSX") & (raw.date < S)
            raw.loc[pre, "c"] *= 100
            raw["t"] = [pd.Timestamp(str(x), tz=NY).tz_convert("UTC") for x in raw.date]
            return raw[["symbol", "t", "o", "h", "l", "c", "v"]]
        px = {"RVSX": 5.5, "STDY": 4.4}
        out = [{"symbol": s, "t": t, "o": px[s], "h": px[s], "l": px[s], "c": px[s], "v": 5000, "n": 1, "vw": px[s]}
               for s in symbols if s in px for t in pd.date_range(max(pd.Timestamp(start), ts(D, "04:00")),
                                                                  min(pd.Timestamp(end), ts(D, "09:24")), freq="3min")]
        return pd.DataFrame(out, columns=["symbol", "t", "o", "h", "l", "c", "v", "n", "vw"])

    def news(self, symbols, start, end):
        return []


class Cache:
    """Cached pre-market volume in RAW shares: 1M a morning before the split, 10k after (the same dollars)."""

    def missing(self, symbols, dates):
        return []

    def get(self, symbols, dates):
        rows = [{"symbol": s, "date": d, "pm_volume": (1e6 if d < S else 1e4) if s == "RVSX" else 1e4}
                for s in symbols for d in dates]
        return pd.DataFrame(rows, columns=["symbol", "date", "pm_volume"])


class Shares:
    def asof(self, s, d):
        return 5e6


def stale_store(tmp_path, monkeypatch):
    """Both names fetched a month before D, when no split was known: f = 1 throughout."""
    t = pd.DataFrame({"symbol": ["RVSX", "STDY"], "date": dt.date(2018, 6, 1), "f": 1.0,
                      "fetched_through": P - dt.timedelta(days=30)})
    f = tmp_path / "split_factors.parquet"
    t.to_parquet(f)
    monkeypatch.setattr(bp, "FACTORS", f)
    return bp.SplitStore(Client(), raw_daily())


def build(tmp_path, monkeypatch, splits, refresh):
    monkeypatch.setattr(pool_mod, "POOL_DIR", tmp_path / "candidates")
    monkeypatch.setattr(pool_mod, "PM_BARS_DIR", tmp_path / "pm_bars")
    sessions = DAYS + [D]
    cands, _, _ = pool_mod.build_day(D, P, splits.a, DailyIndex(raw_daily()), {"RVSX", "STDY"}, splits.sf, Cache(),
                                     Shares(), sessions[-25:-1], PoolConfig(), split_refresh=refresh)
    return cands.set_index("symbol")


def test_a_reverse_split_inside_the_window_is_taken_out_of_the_baseline(tmp_path, monkeypatch):
    splits = stale_store(tmp_path, monkeypatch)
    got = build(tmp_path, monkeypatch, splits, lambda syms: splits.refresh(syms, D, split_like=syms))
    pm = 5000 * len(pd.date_range(ts(D, "04:00"), ts(D, "09:24"), freq="3min"))
    assert splits.a.adj_calls == [["RVSX"]]                     # only the name whose history jumped is fetched again
    assert abs(got.loc["RVSX", "rvol_pm"] - pm / 1e4) < 1e-9    # every baseline day is 10k of today's shares
    assert abs(got.loc["RVSX", "rvol_tod_base"] - pm / 1e4) < 1e-9
    assert abs(got.loc["STDY", "rvol_pm"] - pm / 1e4) < 1e-9    # a name without a split is unchanged
    assert not got.loc["RVSX", "suspect_split"]                 # its chart history is on one basis too


def test_without_a_refresh_the_cache_is_read_as_it_was(tmp_path, monkeypatch):
    splits = stale_store(tmp_path, monkeypatch)
    got = build(tmp_path, monkeypatch, splits, None)
    assert splits.a.adj_calls == []
    pm = 5000 * len(pd.date_range(ts(D, "04:00"), ts(D, "09:24"), freq="3min"))
    assert got.loc["RVSX", "rvol_pm"] < pm / 1e5                # the old defect: a baseline 100x too large


def test_adjust_pm_volume_scales_shares_only_and_keeps_the_cache_raw():
    sf = SplitFactors(pd.DataFrame({"symbol": ["RVSX", "RVSX"], "date": [dt.date(2018, 6, 1), S], "f": [0.01, 1.0]}))
    base = pd.DataFrame({"symbol": ["RVSX", "RVSX", "OTHR"], "date": [S - dt.timedelta(days=1), S, S],
                         "pm_volume": [1e6, 1e4, 7.0], "pm_dollar_vol": [5e4, 5e4, 1.0]})
    out = adjust_pm_volume(base, sf, D)
    assert out.pm_volume.tolist() == [1e4, 1e4, 7.0] and out.pm_dollar_vol.tolist() == [5e4, 5e4, 1.0]
    assert base.pm_volume.tolist() == [1e6, 1e4, 7.0]           # the frame read from the cache is untouched
    assert adjust_pm_volume(pd.DataFrame(), sf, D).empty


def test_split_like_move_needs_a_jump_without_a_dollar_surge():
    h = raw_daily()
    assert split_like_move(h[h.symbol == "RVSX"])               # x100 on the same dollar volume
    assert not split_like_move(h[h.symbol == "STDY"])
    run = h[h.symbol == "STDY"].copy()
    run.loc[run.index[-1], ["c", "v"]] = [8.0, 2e7]             # +100% on 40x the dollar volume: news, not a split
    assert not split_like_move(run)


def test_share_counts_are_scaled_by_splits_after_their_date(tmp_path, monkeypatch):
    end = S - dt.timedelta(days=30)
    later = S + dt.timedelta(days=1)
    pd.DataFrame({"cik": [1, 1, 2], "entity": ["A", "A", "B"], "end": [end, later, end], "shares": [50e6, 0.6e6, 9e6],
                  "known_from": [end + dt.timedelta(days=5), later + dt.timedelta(days=5),
                                 end + dt.timedelta(days=5)]}).to_parquet(tmp_path / "so.parquet")
    pd.DataFrame({"ticker": ["RVSX", "STDY"], "cik": [1, 2]}).to_parquet(tmp_path / "map.parquet")
    monkeypatch.setattr(edgar, "OUT", tmp_path / "so.parquet")
    monkeypatch.setattr(edgar, "MAP", tmp_path / "map.parquet")
    sf = SplitFactors(pd.DataFrame({"symbol": ["RVSX", "RVSX"], "date": [dt.date(2018, 6, 1), S], "f": [0.01, 1.0]}))
    plain, scaled = edgar.SharesOutstanding(), edgar.SharesOutstanding(split_factors=lambda: sf)
    assert plain.asof("RVSX", S) == 50e6                       # as filed (the research scripts)
    assert scaled.asof("RVSX", S) == 0.5e6                     # 50M pre-split shares are 0.5M after a 1:100 split
    assert scaled.asof("RVSX", S - dt.timedelta(days=1)) == 50e6   # before the split, the filed basis is right
    assert scaled.asof("RVSX", later + dt.timedelta(days=6)) == 0.6e6  # a count filed after the split: unchanged
    assert scaled.asof("STDY", D) == 9e6 and scaled.asof("NONE", D) is None
