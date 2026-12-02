"""EXP-0061's harness (scripts/replay_check_v2.py) on a tiny synthetic session. No network: a fake market-data client
serves made-up bars, so the counts of qualified, top three and trigger can be checked by hand. Also: the trades file is
read through its whitelist only, and no symbol or result field reaches an output."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from mom_bars import m1_rows
from spec_bars import DAY as DAY_TEXT
from spec_bars import minute_bars

ROOT = Path(__file__).resolve().parents[2]
DAY = dt.date.fromisoformat(str(DAY_TEXT))


@pytest.fixture(scope="module")
def rc() -> Any:
    spec = importlib.util.spec_from_file_location("replay_check_v2", ROOT / "scripts" / "replay_check_v2.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                       # its dataclasses look their module up while being built
    spec.loader.exec_module(mod)
    return mod


def ny(d: dt.date, hhmm: str) -> pd.Timestamp:
    return pd.Timestamp(f"{d} {hhmm}", tz="America/New_York").tz_convert("UTC")


SESSIONS = [d.date() for d in pd.bdate_range(end=DAY, periods=46)]
PREV = SESSIONS[-2]
PREV_CLOSE = {"AAA": 3.8, "BBB": 3.0, "CCC": 3.8}         # made-up names and prices


def heavy(rows: list[tuple]) -> list[tuple]:
    return [(o, h, low, c, v * 3) for o, h, low, c, v in rows]


def today_bars() -> dict[str, pd.DataFrame]:
    """AAA: an m1 forms by 07:45 (trigger 5.71) and bar 07:46 trades through it. BBB: the same bars, up more on its
    close, so it ranks first. CCC: the same prices on too little volume to qualify."""
    rows = heavy(m1_rows()) + [(5.66, 5.75, 5.65, 5.74, 100_000)]
    a = minute_bars(rows, start_et="07:00")
    thin = minute_bars([(o, h, low, c, 2_000) for o, h, low, c, _ in rows], start_et="07:00")
    return {"AAA": a, "BBB": a.copy(), "CCC": thin}


class FakeReal:
    """The slice of AlpacaREST the harness uses, from made-up data. Counts its calls."""

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.today = today_bars()

    def bars(self, symbols: list[str], tf: str, start: str, end: str, feed: str = "sip",
             adjustment: str = "raw") -> pd.DataFrame:
        assert feed == "sip"
        self.calls[tf] += 1
        s, e = pd.Timestamp(start), pd.Timestamp(end)
        out = []
        for sym in symbols:
            if tf == "1Day":
                for d in SESSIONS[:-1]:
                    t = ny(d, "00:00")
                    if s <= t <= e:
                        out.append({"symbol": sym, "t": t, "o": 1.0, "h": 1.0, "l": 1.0, "c": PREV_CLOSE[sym], "v": 1e5})
            elif tf == "1Hour":
                b = self.today[sym]
                out.append({"symbol": sym, "t": ny(DAY, "07:00"), "o": float(b.o.iloc[0]), "h": float(b.h.max()),
                            "l": float(b.l.min()), "c": float(b.c.iloc[-1]), "v": float(b.v.sum())})
            elif e <= ny(DAY, "00:00"):                         # a prior session's pre-market: a thin baseline
                out.append({"symbol": sym, "t": s, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1_000.0})
            else:
                b = self.today[sym]
                out.append(b[(b.t >= s) & (b.t < e)].assign(symbol=sym))
        frames = [x if isinstance(x, pd.DataFrame) else pd.DataFrame([x]) for x in out]
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["symbol", "t", "v"])

    def news(self, symbols: list[str], start: str, end: str) -> list[dict[str, Any]]:
        self.calls["news"] += 1                          # one fresh item a name: DEC-0088 rule d is met
        return [{"symbols": [x], "headline": "update", "created_at": ny(PREV, "18:00").isoformat()} for x in symbols]

    def get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        assert url.endswith("/v2/stocks/quotes") and params["feed"] == "sip" and params["limit"] == 1
        self.calls["quotes"] += 1
        sym = params["symbols"]
        return {"quotes": {sym: [{"bp": 5.60, "ap": 5.62, "t": params["end"]}]}}


def daily_frame() -> pd.DataFrame:
    rows = [{"symbol": s, "date": PREV, "o": c, "h": c, "l": c, "c": c, "v": 1e5} for s, c in PREV_CLOSE.items()]
    rows += [{"symbol": s, "date": DAY, "o": 5.0, "h": 5.75, "l": 4.9, "c": 5.7, "v": 1e6} for s in PREV_CLOSE]
    rows += [{"symbol": "ZZZ", "date": PREV, "o": 50.0, "h": 50.0, "l": 50.0, "c": 50.0, "v": 1e5},
             {"symbol": "ZZZ", "date": DAY, "o": 50.0, "h": 70.0, "l": 50.0, "c": 70.0, "v": 1e5}]
    return pd.DataFrame(rows)


POISON = "SENTINEL-DO-NOT-READ"


def trades_file(tmp_path: Path) -> Path:
    rows = [
        {"date": str(DAY), "sym": "AAA", "entry_et": "07:46", "first_alert_et": "07:30", "tape_check": "ok",
         "result": POISON, "exit": POISON, "market": POISON, "reasons": POISON, "price": POISON},
        {"date": str(DAY), "sym": "CCC", "entry_et": None, "first_alert_et": "07:40", "tape_check": "price_off x",
         "result": POISON, "exit": POISON},
        {"date": str(DAY), "sym": "AAA", "entry_et": "11:15", "result": POISON},
        {"date": None, "sym": "AAA", "entry_et": "07:46", "result": POISON},
        {"date": str(DAY), "sym": "AAA", "entry_et": None, "first_alert_et": None, "exit": POISON},
    ]
    p = tmp_path / "trades.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return p


class Guarded(dict):
    """A parsed trade row that fails the test if anything but a whitelisted field is read, or the row is walked."""
    keep: tuple[str, ...] = ()

    def get(self, k: Any, default: Any = None) -> Any:
        assert k in self.keep, f"read a field outside the whitelist: {k}"
        return super().get(k, default)

    def __getitem__(self, k: Any) -> Any:
        assert k in self.keep, f"read a field outside the whitelist: {k}"
        return super().__getitem__(k)

    def __iter__(self) -> Any:
        raise AssertionError("the row was walked")

    def items(self) -> Any:
        raise AssertionError("the row was walked")

    def values(self) -> Any:
        raise AssertionError("the row was walked")


def test_the_loader_reads_only_the_whitelist(rc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Guarded.keep = rc.KEEP
    real_loads = json.loads
    monkeypatch.setattr(rc.json, "loads", lambda s, *a, **k: Guarded(real_loads(s, *a, **k)))
    rows = rc.load_trades(trades_file(tmp_path))
    assert [rc.window(r) for r in rows] == ["in", "in", "out", "no_date", "no_time"]
    assert (rows[0].minute, rows[0].source, rows[0].tape) == (7 * 60 + 46, "entry", "ok")
    assert (rows[1].minute, rows[1].source, rows[1].tape) == (7 * 60 + 40, "alert", "price_off")
    assert set(rc.Row.__dataclass_fields__) == {"day", "sym", "minute", "source", "tape"}
    assert POISON not in repr(rows)


def test_one_day_counts_qualified_top_three_and_trigger(rc: Any, tmp_path: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rc, "SCAN_LAST_DEFAULT", 7 * 60 + 55)      # a short scan keeps the test fast
    rows = [r for r in rc.load_trades(trades_file(tmp_path)) if r.day == DAY]
    real = FakeReal()
    tally: Counter[str] = Counter()
    sessions = {d: ("09:30", "16:00") for d in SESSIONS}
    inp = rc.DayInputs(DAY, sessions, daily_frame(), rows, shares_asof=lambda s, d, f: 5e6, cik_of=None,
                       float_table=True)
    res = rc.run_day(real, inp, rc.memo_sec(tally, fetch=lambda cik: None), tally)

    cs = res["candidate_set"]
    assert (cs["rule_a"], cs["union"], cs["traded_added"]) == (3, 3, 0)          # ZZZ is over $20/1.3 the day before
    assert res["minutes_scanned"] == 56 and not res["scan_errors"]
    aaa, ccc = sorted(res["rows"], key=lambda r: r["source"] != "entry")
    # AAA: qualified at 07:46, listed (rank 2 behind BBB), and its m1 is live at 07:46
    assert (aaa["a"], aaa["a_codes"], aaa["b"], aaa["b_rank3"], aaa["c"], aaa["c_and_b"], aaa["d"]) == \
        (True, [], True, True, True, True, None)
    assert aaa["m_at"]["m1"] == "ok"
    # CCC: too little volume all morning (no relative volume read either), never listed
    assert ccc["a"] is False and "volume" in ccc["a_codes"] and ccc["b"] is False and ccc["c_and_b"] is False
    assert (ccc["window"], ccc["source"], ccc["tape"]) == ("in", "alert", "price_off")
    # BBB was listed and not traded; AAA and CCC were traded
    assert res["distinct_listed_not_traded"] == 1 and res["distinct_listed_in_window"] == 2
    assert res["notes"].get("offering_unknown", 0) > 0                  # no CIK map: offerings unread, journaled
    assert real.calls["quotes"] == tally["quote_requests"] > 0
    assert res["quotes_fetched"] == real.calls["quotes"]
    # the day context (daily bars and 20 prior pre-markets) is read once, not again in the second pass
    # (1Day, raw and split each: the day context, the leader's own context read, and the session's split factors;
    # 1Min: each of the two context reads takes 20 prior pre-markets and the previous session's MACD seed; DEC-0088)
    assert real.calls["1Day"] == 6 and real.calls["1Min"] == 2 * (20 + 1) + 1

    text = json.dumps(res)
    for s in ("AAA", "BBB", "CCC", POISON):
        assert s not in text

    out = rc.summarize([res], {"out": 1, "no_date": 1, "no_time": 1})
    assert (out["in"]["rows"], out["in"]["a_qualified"], out["in"]["b_top3"], out["in"]["c_trigger"]) == (2, 1, 1, 1)
    assert out["in"]["a_first"] == {ccc["a_first"]: 1}
    assert out["per_day"]["distinct_listed_not_traded_total"] == 1
    assert out["in"]["by_news_era"]["before"]["rows"] == 2


def test_a_repeated_event_key_is_measured_once(rc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two rows with the same (date, symbol, minute) but another source or tape code are one event (config.yaml)."""
    import dataclasses
    monkeypatch.setattr(rc, "SCAN_LAST_DEFAULT", 7 * 60 + 55)
    rows = [r for r in rc.load_trades(trades_file(tmp_path)) if r.day == DAY]
    rows.append(dataclasses.replace(rows[0], source="alert", tape="near_date"))
    tally: Counter[str] = Counter()
    sessions = {d: ("09:30", "16:00") for d in SESSIONS}
    inp = rc.DayInputs(DAY, sessions, daily_frame(), rows, shares_asof=lambda s, d, f: 5e6, cik_of=None,
                       float_table=True)
    res = rc.run_day(FakeReal(), inp, rc.memo_sec(tally, fetch=lambda cik: None), tally)
    assert len(res["rows"]) == 2 and res["repeated_rows"] == 1


def test_the_summary_deletes_the_scratch_cache(rc: Any, tmp_path: Path) -> None:
    out = tmp_path / "out"
    (out / "days").mkdir(parents=True)
    (out / "days" / "2026-12-01.json").write_text(json.dumps({"rows": [], "notes": {}}))
    (out / "daily_2026-01-01_2026-12-01.parquet").write_bytes(b"x")
    (out / "excluded.json").write_text("{}")
    rc.purge_cache(out)
    assert not list(out.glob("daily_*.parquet")) and not list((out / "days").glob("*.json"))
    assert not (out / "excluded.json").exists()


def test_the_trigger_reads_the_minute_bar_as_the_live_price(rc: Any) -> None:
    b = today_bars()["AAA"]
    prior = pd.DataFrame({"t": [ny(PREV, "00:00")], "o": 3.8, "h": 3.8, "l": 3.8, "c": 3.8, "v": 1e5})
    daily = {"AAA": prior}                                    # one prior session, its high under the entry: blue sky
    tape = rc.DayTape(bars={"AAA": b}, daily=daily)
    assert rc.trigger_why("m1", "AAA", 7 * 60 + 46, DAY, tape) == "ok"           # bar 07:46 reaches 5.71
    tape = rc.DayTape(bars={"AAA": b[b.t < ny(DAY, "07:46")]}, daily=daily)
    assert rc.trigger_why("m1", "AAA", 7 * 60 + 46, DAY, tape) == "waiting"      # no print over it: still waiting
    assert rc.trigger_why("m1", "AAA", 7 * 60, DAY, tape) == "no_bars"
    assert rc.trigger_why("m1", "AAA", 7 * 60 + 46, DAY, rc.DayTape(bars={"AAA": b})) == "room_unknown"   # no daily read
