"""load_daily: a nightly update chunk that repeats a session already in the base chunks must not duplicate rows."""
import pandas as pd

from wt.data import universe


def _bars(syms, day, c):
    t = pd.Timestamp(f"{day} 04:00", tz="UTC")
    return pd.DataFrame({"symbol": syms, "t": [t] * len(syms), "o": c, "h": c, "l": c, "c": c, "v": 100, "n": 1, "vw": c})


def test_update_chunk_overlapping_base_is_deduplicated(tmp_path, monkeypatch):
    chunks = tmp_path / "chunks"
    chunks.mkdir()
    monkeypatch.setattr(universe, "DAILY", tmp_path / "daily.parquet")
    pd.concat([_bars(["AA", "BB"], "2026-09-24", 1.0), _bars(["AA", "BB"], "2026-09-25", 2.0)]).to_parquet(chunks / "chunk_00000.parquet")
    _bars(["AA", "BB"], "2026-09-25", 2.5).to_parquet(chunks / "chunk_zupd_2026-09-25.parquet")
    d = universe.load_daily()
    assert not d.duplicated(["symbol", "date"]).any() and len(d) == 4
    assert (d[d.date.astype(str) == "2026-09-25"].c == 2.0).all()      # the base (rebuilt) copy wins


def test_base_chunks_beat_update_chunks_and_later_updates_beat_earlier_ones(tmp_path, monkeypatch):
    chunks = tmp_path / "chunks"
    chunks.mkdir()
    monkeypatch.setattr(universe, "DAILY", tmp_path / "daily.parquet")
    _bars(["AA"], "2026-09-28", 9.0).to_parquet(chunks / "chunk_zupd_2026-09-28.parquet")    # the night's fetch
    pd.concat([_bars(["AA"], "2026-09-28", 9.5), _bars(["AA"], "2026-09-29", 7.0)]).to_parquet(
        chunks / "chunk_zupd_2026-09-29.parquet")                                           # a later update file
    got = {str(k): v for k, v in universe.load_daily().set_index("date").c.items()}
    assert got == {"2026-09-28": 9.5, "2026-09-29": 7.0}                     # among update chunks the later file wins
    pd.concat([_bars(["AA"], "2026-09-25", 1.0), _bars(["AA"], "2026-09-28", 8.8)]).to_parquet(chunks / "chunk_99999.parquet")
    got = {str(k): v for k, v in universe.load_daily().set_index("date").c.items()}
    assert got == {"2026-09-25": 1.0, "2026-09-28": 8.8, "2026-09-29": 7.0}   # a base rebuild beats both


# ---- DEC-0085: the stock universe ------------------------------------------------------------------------------
import datetime as dt  # noqa: E402
import importlib.util  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from wt.core.clock import ET  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Invented names: the shapes of real listings, never a real issuer.
IN = ["Zentrova Holdings Ltd Class A Ordinary Shares", "Quillmark Biotech Ltd American Depositary Shares",
      "Harlow Bay Mining Corp Common Shares", "Pellucid Systems Inc. American Depository Shares",
      "Norrland Energy Inc. Class A Subordinate Voting Shares", "Brevik Labs Inc. Common Stock",
      "Ostrava Pharma plc American Depositary Shares, each representing ten Ordinary Shares",
      "Perpetuals Example Ltd American Depositary Shares", "Example Apparel Class C Common Stock, $0.0003 1/3 par value"]
OUT = ["Example Select Sector ETF", "Example Physical Gold Trust", "Example 2x Leveraged Fund",
       "Example Bank Depositary Shares, each representing a 1/1,000th interest in a share of Series A Preferred Stock",
       "Example Re Ltd. Depositary Shares, each representing a 1/1,000th Interest in a 5.750% Series F Preference Share",
       "Example Holdings 8.50% Series A Cumulative Redeemable Perpetual Preference Shares",
       "Example Bancorp Depositary Shares (1/1,000 Interest in Ser. B Non-Cum. Prptl. Prfrd. Stock)",
       "Example Bancorp Dep Shs Repstg 1/40th Int Sh Ser A", "EXAMPLE DEP SHARES EACH REPRESENTING 1/1,000TH OF SHARE",
       "Example Holdings Depositary Shares, each representing a 1/1, 000th interest in a share",
       "Example Tech Inc. Warrants", "Example Capital Rights", "Example Partners Units",
       "Example 5.25% Senior Notes due 2031", "Example Index Shares", "Example Acquisition Corp Class A Ordinary Shares"]


@pytest.mark.parametrize("name", IN)
def test_ordinary_ads_and_common_shares_are_stocks(name):
    assert not universe.fund_like(name)


@pytest.mark.parametrize("name", OUT)
def test_funds_trusts_preferred_depositary_warrants_and_units_stay_out(name):
    assert universe.fund_like(name)


def assets_frame():
    rows = [("ZNTV", IN[0], "active"), ("QLMK", IN[1], "active"), ("HBMC", IN[2], "active"), ("BRVK", IN[5], "active"),
            ("OLDX", IN[0], "inactive"), ("XETF", OUT[0], "active"), ("XPRF", OUT[3], "active"),
            ("ZNTVW", "Zentrova Holdings Ltd Warrant", "active"), ("ABCDU", "Brevik Labs Common", "active"),
            ("BRK.B", "Example Class B Common Stock", "active"), ("AB/C", "Example Common Stock", "active"),
            ("ab", "Example Common Stock", "active"), ("NONAM", None, "active")]
    df = pd.DataFrame(rows, columns=["symbol", "name", "status"])
    df["exchange"] = "NASDAQ"
    df["is_fund_like"] = True                       # the old pattern's flag: stock_universe recomputes it from the name
    df["has_dot"] = df.symbol.str.contains(r"[./]")
    return df


def test_stock_universe_applies_every_rule():
    a = assets_frame()
    assert universe.stock_universe(a) == {"ZNTV", "QLMK", "HBMC", "BRVK", "OLDX", "NONAM"}
    assert universe.stock_universe(a, active_only=True) == {"ZNTV", "QLMK", "HBMC", "BRVK", "NONAM"}


def test_the_pool_build_and_the_routine_share_one_definition(tmp_path, monkeypatch):
    bp = _script("build_pool")
    f = tmp_path / "assets.parquet"
    assets_frame().to_parquet(f)
    monkeypatch.setattr(bp, "ASSETS", f)
    assert bp.universe_symbols() == universe.stock_universe(assets_frame())
    for script in ("build_pool", "premarket_routine", "forward_test"):      # no private copy of the rule is left
        text = (ROOT / f"scripts/{script}.py").read_text()
        assert "is_fund_like" not in text and "has_dot" not in text, script
    assert "stock_universe(" in (ROOT / "scripts/premarket_routine.py").read_text()


def test_build_assets_replaces_the_file_atomically_and_refuses_an_empty_list(tmp_path, monkeypatch):
    monkeypatch.setattr(universe, "ASSETS", tmp_path / "assets.parquet")

    class Client:
        def __init__(self, rows):
            self.rows = rows

        def assets(self, status):
            return [r for r in self.rows if r["status"] == status]

    rows = [{"symbol": "ZNTV", "name": IN[0], "exchange": "NASDAQ", "status": "active"},
            {"symbol": "XETF", "name": OUT[0], "exchange": "NYSE", "status": "active"},
            {"symbol": "OTCX", "name": IN[2], "exchange": "OTC", "status": "active"}]
    df = universe.build_assets(Client(rows))
    saved = pd.read_parquet(tmp_path / "assets.parquet")
    assert list(saved.symbol) == ["ZNTV", "XETF"] and list(saved.is_fund_like) == [False, True]
    assert len(df) == 2
    with pytest.raises(RuntimeError):
        universe.build_assets(Client([]))
    assert len(pd.read_parquet(tmp_path / "assets.parquet")) == 2          # the earlier list is kept
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_update_daily_fetches_new_universe_names_in_their_own_batches(tmp_path, monkeypatch):
    ft = _script("forward_test")
    chunks = tmp_path / "daily" / "chunks"
    chunks.mkdir(parents=True)
    pd.DataFrame({"symbol": ["BRVK", "SPY"]}).to_parquet(chunks / "chunk_00000.parquet")
    pd.DataFrame({"symbol": ["HBMC"]}).to_parquet(chunks / "chunk_bfill_0000.parquet")     # a backfill is a base chunk
    pd.DataFrame({"symbol": ["ZZZZ"], "t": pd.Timestamp("2026-09-25T04:00Z"), "c": 1.0}).to_parquet(
        chunks / "chunk_zupd_2026-09-25.parquet")                                         # update rows never count
    assets_frame().to_parquet(tmp_path / "daily" / "assets.parquet")
    monkeypatch.setattr(ft, "DAILY", tmp_path / "daily" / "daily.parquet")
    assert ft.update_symbols(chunks) == (["BRVK", "HBMC", "SPY"], ["NONAM", "QLMK", "ZNTV"])
    d, now = dt.date(2026, 9, 28), dt.datetime(2026, 9, 28, 16, 20, tzinfo=ET)
    calls = []

    class Client:
        def __init__(self, fail_new=False):
            self.fail_new = fail_new

        def bars(self, symbols, timeframe, start, end):
            calls.append(list(symbols))
            if self.fail_new and "ZNTV" in symbols:
                raise RuntimeError("HTTP 500")
            return pd.DataFrame({"symbol": list(symbols), "t": pd.Timestamp(f"{start}T04:00Z"), "c": 1.0})

    assert ft.update_daily(Client(), [d], now) == [d]
    assert calls[0] == ["BRVK", "HBMC", "SPY"] and calls[1] == ["NONAM", "QLMK", "ZNTV"]
    out = pd.read_parquet(chunks / f"chunk_zupd_{d}.parquet")
    assert sorted(out.symbol) == ["BRVK", "HBMC", "NONAM", "QLMK", "SPY", "ZNTV"]
    (chunks / f"chunk_zupd_{d}.parquet").unlink()
    assert ft.update_daily(Client(fail_new=True), [d], now) == [d]                         # new names failed: base kept
    assert sorted(pd.read_parquet(chunks / f"chunk_zupd_{d}.parquet").symbol) == ["BRVK", "HBMC", "SPY"]


def _rows(sym, days, c):
    return pd.DataFrame({"symbol": sym, "t": [pd.Timestamp(f"{x} 04:00", tz="UTC") for x in days], "o": c, "h": c,
                         "l": c, "c": c, "v": 100, "n": 1, "vw": c})


def test_backfill_writes_base_chunks_that_beat_update_rows_and_resumes(tmp_path, monkeypatch, capsys):
    bf = _script("backfill_daily")
    chunks = tmp_path / "chunks"
    chunks.mkdir()
    monkeypatch.setattr(universe, "DAILY", tmp_path / "daily.parquet")
    days = ["2026-09-23", "2026-09-24", "2026-09-25"]
    _rows("BRVK", days, 1.0).to_parquet(chunks / "chunk_00000.parquet")
    _rows("ZNTV", days[-1:], 9.9).to_parquet(chunks / "chunk_zupd_2026-09-25.parquet")    # the nightly fetch, first
    assets = assets_frame()
    need, counts = bf.todo(chunks, assets)
    assert need == ["HBMC", "NONAM", "QLMK", "ZNTV"]                         # update rows alone do not count as held
    assert counts == {"universe_active": 5, "held": 1, "to_fetch": 4, "batches": 1}
    asked = []

    class Client:
        def bars(self, symbols, timeframe, start, end, feed="sip", adjustment="raw"):
            assert (timeframe, start, feed, adjustment) == ("1Day", bf.START, "sip", "raw")
            asked.append(list(symbols))
            got = [_rows(s, days, 2.0) for s in symbols if s != "NONAM"]
            return pd.concat(got, ignore_index=True) if got else pd.DataFrame(columns=universe.COLS)

    out = bf.run(Client(), chunks, assets, end="2026-09-26T00:00:00Z")
    assert out["with_bars"] == 3 and out["no_bars"] == 1
    assert sorted(f.name for f in chunks.glob("chunk_bfill_*.parquet")) == ["chunk_bfill_0000.parquet"]
    tail, _ = universe.load_daily_tail(10)
    full = universe.load_daily()
    for d in (tail, full):
        z = d[d.symbol == "ZNTV"]
        assert len(z) == 3 and (z.c == 2.0).all()                           # the backfill (base) row beats the update
    pd.testing.assert_frame_equal(tail, full.groupby("symbol").tail(10).reset_index(drop=True), check_dtype=False)
    bf.run(Client(), chunks, assets, end="2026-09-26T00:00:00Z")
    assert asked[-1] == ["NONAM"] and len(asked) == 2                       # resumed: only the name with no bars
    assert len(list(chunks.glob("chunk_bfill_*.parquet"))) == 1
    f = tmp_path / "assets.parquet"
    assets.to_parquet(f)
    monkeypatch.setattr(universe, "ASSETS", f)
    capsys.readouterr()
    bf.main(["--dry-run"])
    assert capsys.readouterr().out.strip() == "universe_active=5 held=4 to_fetch=1 batches=1"
