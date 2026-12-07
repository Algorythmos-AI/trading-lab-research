"""Each HTTP 429 the Alpaca data client waits on leaves one line on stderr; a 5xx leaves none.

`AlpacaREST.get` retries a 429 after its Retry-After (or a back-off) and used to do so in silence, so a job's log held
no trace of the 429s a session saw. The QuantDesk P2 record counts bare `429` tokens in the lab's job logs for its row B
(quantdesk-infra `docs/runbooks/p2_429.sh`): with this line the count is exact for every request that goes through `get`.
The line is `alpaca: 429 on <path>; waiting <N>s (attempt <k>/<tries>)`, the path alone: no host, query, symbol or key.
"""
from __future__ import annotations

import re

import pytest
import requests

import wt.data.alpaca as alpaca
from wt.data.alpaca import AlpacaREST, _route, call_deadline

URL = f"{alpaca.DATA}/v2/stocks/quotes/latest"
PARAMS = {"symbols": "SPY", "feed": "sip"}
KEY, SECRET = "PK-TEST-KEY", "s-test-secret"
BARE_429 = re.compile(r"(^|[^0-9.])429([^0-9.]|$)")      # the token p2_429.sh counts: 429, not 429.50 or x429


class Resp:
    def __init__(self, status: int, headers: dict | None = None) -> None:
        self.status_code, self.headers = status, headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self) -> dict:
        return {"ok": True}


class Session:
    """Answers the given responses in order, then repeats the last one."""

    def __init__(self, *answers: Resp) -> None:
        self.answers, self.calls = list(answers), 0
        self.headers: dict = {}

    def get(self, url: str, params: dict | None = None, timeout: float = 0) -> Resp:
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


class NoLimit:
    def wait(self, priority: bool = False, end: float | None = None) -> None:
        pass


def client(monkeypatch: pytest.MonkeyPatch, *answers: Resp) -> tuple[AlpacaREST, list[float]]:
    sleeps: list[float] = []
    monkeypatch.setattr(alpaca.time, "sleep", sleeps.append)
    a = AlpacaREST(key_id=KEY, secret=SECRET)
    a.rl = NoLimit()
    a.s = Session(*answers)  # type: ignore[assignment]
    return a, sleeps


def test_a_429_then_200_prints_exactly_one_line_with_the_bare_token(monkeypatch, capsys):
    a, sleeps = client(monkeypatch, Resp(429, {"Retry-After": "7"}), Resp(200))
    assert a.get(URL, PARAMS) == {"ok": True}
    out, err = capsys.readouterr()
    assert err == "alpaca: 429 on /v2/stocks/quotes/latest; waiting 7s (attempt 1/8)\n"
    assert out == "" and sleeps == [7.0]
    assert len(BARE_429.findall(err)) == 1
    for secret in ("SPY", "symbols", "feed", "sip", "alpaca.markets", "https", KEY, SECRET):
        assert secret not in err


def test_the_back_off_wait_is_printed_as_a_whole_number_and_attempts_count_up(monkeypatch, capsys):
    a, sleeps = client(monkeypatch, Resp(429), Resp(429), Resp(200))
    assert a.get(URL, PARAMS, tries=5) == {"ok": True}
    err = capsys.readouterr().err
    assert err.splitlines() == ["alpaca: 429 on /v2/stocks/quotes/latest; waiting 2s (attempt 1/5)",
                                "alpaca: 429 on /v2/stocks/quotes/latest; waiting 3s (attempt 2/5)"]
    assert sleeps == [2, 3] and len(BARE_429.findall(err)) == 2


def test_a_5xx_prints_nothing(monkeypatch, capsys):
    a, sleeps = client(monkeypatch, Resp(503, {"Retry-After": "7"}), Resp(500), Resp(200))
    assert a.get(URL, PARAMS) == {"ok": True}
    out, err = capsys.readouterr()
    assert err == "" and out == "" and sleeps == [7.0, 3]


def test_a_429_cut_short_by_the_callers_deadline_is_still_counted_once(monkeypatch, capsys):
    a, sleeps = client(monkeypatch, Resp(429, {"Retry-After": "120"}))
    with call_deadline(alpaca.time.monotonic() + 15.0), pytest.raises(TimeoutError, match="caller's deadline"):
        a.get(URL, PARAMS)
    err = capsys.readouterr().err
    assert err == "alpaca: 429 on /v2/stocks/quotes/latest; waiting 120s (attempt 1/8)\n" and sleeps == []


def test_the_path_carries_no_query_host_symbol_or_id(monkeypatch, capsys):
    a, _ = client(monkeypatch, Resp(429, {"Retry-After": "1"}), Resp(200))
    a.get(f"{alpaca.TRADING}/v2/assets/SPY?status=active&token=secret")
    err = capsys.readouterr().err
    assert err == "alpaca: 429 on /v2/assets/*; waiting 1s (attempt 1/8)\n"
    assert _route(f"{alpaca.DATA}/v1beta1/options/snapshots/BRK.B?feed=opra") == "/v1beta1/options/snapshots/*"
    assert _route(f"{alpaca.DATA}/v2/stocks/bars?symbols=SPY,QQQ&feed=sip") == "/v2/stocks/bars"
    assert _route(f"{alpaca.TRADING}/v2/orders/8f3e9a2c-1d4b-4e6f-9a7b-2c3d4e5f6a7b") == "/v2/orders/*"
    assert _route(f"{alpaca.DATA}/v1beta1/news") == "/v1beta1/news"
