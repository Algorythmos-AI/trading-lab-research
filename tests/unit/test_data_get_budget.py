"""A live data call must free its worker once its caller has given up.

The paper runners run their market-data calls on a four-thread pool behind `with_deadline`. The deadline returns to
the caller but cannot stop the call, and `AlpacaREST.get` retries eight times with waits of up to 60 s and a 60 s
timeout each, so one outage could hold every worker for minutes and slow every poll. `with_deadline` now runs the call
under `call_deadline` with the caller's own deadline, so its GETs stop waiting and retrying at that point, and it
cancels a call that is still waiting for a worker. Without a deadline (research, routine jobs, the runners' startup
reads) `get` retries exactly as before.
"""
from __future__ import annotations

import concurrent.futures as cf
import threading

import pytest
import requests

import wt.data.alpaca as alpaca
from wt.data.alpaca import AlpacaREST, call_deadline
from wt.live import runner_b

URL = f"{alpaca.DATA}/v2/stocks/quotes/latest"
PARAMS = {"symbols": "SPY", "feed": "sip"}


class Clock:
    """time.monotonic and time.sleep for the client: sleeping moves the clock, nothing really waits."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.now += s


class Resp:
    def __init__(self, status: int, headers: dict | None = None) -> None:
        self.status_code, self.headers = status, headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self) -> dict:
        return {"ok": True}


class Session:
    """Every request answers the same way; each one costs `cost` seconds of the fake clock, at most its timeout."""

    def __init__(self, clock: Clock, answer: object, cost: float = 0.0) -> None:
        self.clock, self.answer, self.cost = clock, answer, cost
        self.timeouts: list[float] = []
        self.headers: dict = {}

    def get(self, url: str, params: dict | None = None, timeout: float = 0) -> Resp:
        self.timeouts.append(timeout)
        self.clock.now += min(self.cost, timeout)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer  # type: ignore[return-value]


class NoLimit:
    def wait(self, priority: bool = False, end: float | None = None) -> None:
        pass


def client(monkeypatch: pytest.MonkeyPatch, answer: object, cost: float = 0.0) -> tuple[AlpacaREST, Clock, Session]:
    clock = Clock()
    monkeypatch.setattr(alpaca.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(alpaca.time, "sleep", clock.sleep)
    a = AlpacaREST(key_id="PK-TEST", secret="s-test")
    a.rl = NoLimit()
    s = Session(clock, answer, cost)
    a.s = s  # type: ignore[assignment]
    return a, clock, s


def test_under_a_deadline_a_get_gives_up_by_it_when_the_host_is_down(monkeypatch):
    a, clock, s = client(monkeypatch, requests.ConnectionError("down"), cost=3.0)
    end = clock.now + 15.0
    with call_deadline(end), pytest.raises(TimeoutError, match="caller's deadline"):
        a.get(URL, PARAMS)
    assert clock.now <= end and all(t <= 15.0 for t in s.timeouts)
    assert clock.sleeps == [1, 2] and len(s.timeouts) == 3     # retries that fit are still made; the 4 s wait is not


def test_a_wait_that_would_pass_the_deadline_is_not_slept(monkeypatch):
    a, clock, _ = client(monkeypatch, Resp(503, {"Retry-After": "120"}))
    start = clock.now
    with call_deadline(start + 15.0), pytest.raises(TimeoutError):
        a.get(URL, PARAMS)
    assert clock.sleeps == [] and clock.now == start          # the worker is free at once, not after 15 s


def test_a_hanging_request_is_cut_to_the_time_left(monkeypatch):
    a, clock, s = client(monkeypatch, requests.Timeout("slow"), cost=600.0)
    start = clock.now
    with call_deadline(start + 15.0), pytest.raises(TimeoutError):
        a.get(URL, PARAMS)
    assert s.timeouts == [15.0] and clock.now - start <= 15.0


def test_without_a_deadline_the_retries_are_as_before(monkeypatch):
    a, clock, s = client(monkeypatch, requests.ConnectionError("down"))
    with pytest.raises(RuntimeError, match="after 8 tries"):
        a.get(URL, PARAMS)
    assert clock.sleeps == [1, 2, 4, 8, 16, 32, 60, 60] and s.timeouts == [60] * 8
    b, clock_b, _ = client(monkeypatch, Resp(429, {"Retry-After": "120"}))
    with pytest.raises(RuntimeError):
        b.get(URL, PARAMS, tries=2)
    assert clock_b.sleeps == [120.0, 120.0]          # a long Retry-After is still honoured in full


def test_under_a_deadline_a_get_that_succeeds_returns_as_before(monkeypatch):
    a, clock, s = client(monkeypatch, Resp(200))
    with call_deadline(clock.now + 15.0):
        assert a.get(URL, PARAMS) == {"ok": True}
    assert s.timeouts == [15.0]


def test_a_client_built_without_init_still_gets(monkeypatch):
    """Some tests build the client with __new__ and give it only a session and a limiter."""
    clock = Clock()
    monkeypatch.setattr(alpaca.time, "monotonic", clock.monotonic)
    a = AlpacaREST.__new__(AlpacaREST)
    a.rl = NoLimit()
    a.s = Session(clock, Resp(200))  # type: ignore[assignment]
    assert a.get(URL, PARAMS) == {"ok": True}


def test_the_deadline_is_per_thread_and_nests_to_the_earlier_one():
    with call_deadline(100.0):
        with call_deadline(200.0):
            assert alpaca._call.end == 100.0
        assert alpaca._call.end == 100.0
        seen: list[object] = []
        t = threading.Thread(target=lambda: seen.append(getattr(alpaca._call, "end", None)))
        t.start()
        t.join()
        assert seen == [None]
    assert alpaca._call.end is None


def test_with_deadline_runs_the_call_under_the_callers_deadline(monkeypatch):
    got: list[object] = []
    runner_b.with_deadline(lambda: got.append(alpaca._call.end), deadline_s=5.0)
    assert len(got) == 1 and isinstance(got[0], float)
    assert 0 < got[0] - runner_b.time.monotonic() <= 5.0      # type: ignore[operator]


def test_with_deadline_cancels_a_call_still_waiting_for_a_worker(monkeypatch):
    pool = cf.ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(runner_b, "_pool", pool)
    release = threading.Event()
    ran: list[str] = []
    try:
        with pytest.raises(cf.TimeoutError):
            runner_b.with_deadline(release.wait, 5.0, deadline_s=0.05)          # takes the only worker
        with pytest.raises(cf.TimeoutError):
            runner_b.with_deadline(ran.append, "late", deadline_s=0.05)         # queued behind it
        release.set()
    finally:
        pool.shutdown(wait=True)
    assert ran == []                                  # the queued call never ran after its caller gave up


def test_with_deadline_still_returns_a_result_and_raises_the_calls_error():
    assert runner_b.with_deadline(lambda x: x * 2, 21) == 42

    def boom() -> None:
        raise TimeoutError("GET gave up")

    with pytest.raises(TimeoutError, match="GET gave up"):
        runner_b.with_deadline(boom)


def test_the_limiter_honours_the_callers_deadline_instead_of_sleeping(monkeypatch):
    """Fix 5: a full window raises TimeoutError at once when the wait would pass the deadline (it used to sleep up
    to a minute, holding a data worker and the scan's lock)."""
    clock = Clock()
    monkeypatch.setattr(alpaca.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(alpaca.time, "sleep", clock.sleep)
    rl = alpaca.RateLimiter(3)
    for _ in range(3):
        rl.wait()
    with pytest.raises(TimeoutError):
        rl.wait(end=clock.now + 5.0)
    assert clock.sleeps == []
    rl.wait(end=clock.now + 120.0)                       # room enough: it waits for the window and goes
    assert clock.sleeps and clock.sleeps[0] == pytest.approx(60.05)


def test_the_reserve_is_kept_for_priority_reads(monkeypatch):
    """Fix 5: ordinary calls (the scan) stop short of the reserve; a priority read (a stop's quote) still goes."""
    clock = Clock()
    monkeypatch.setattr(alpaca.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(alpaca.time, "sleep", clock.sleep)
    rl = alpaca.RateLimiter(10, reserve=3)
    for _ in range(7):
        rl.wait()
    with pytest.raises(TimeoutError):
        rl.wait(end=clock.now + 1.0)                     # the scan is held at 7 ...
    for _ in range(3):
        rl.wait(priority=True, end=clock.now + 1.0)      # ... the stop's reads are not
    assert clock.sleeps == [] and hasattr(rl, "lock")


def test_get_passes_the_priority_lane_and_deadline_to_the_limiter(monkeypatch):
    a, clock, _ = client(monkeypatch, Resp(200))
    seen = []

    class Rec:
        def wait(self, priority=False, end=None):
            seen.append((priority, end))
    a.rl = Rec()
    end = clock.now + 9.0
    with alpaca.priority_calls(), call_deadline(end):
        a.get(URL, PARAMS)
    a.get(URL, PARAMS)
    assert seen == [(True, end), (False, None)]
