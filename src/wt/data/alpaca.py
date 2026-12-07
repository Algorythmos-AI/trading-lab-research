"""Alpaca market-data REST client: rate-limited, retrying, cached to parquet.

Free plan facts (verified 2026-09-27, see research/decisions/DEC-0003):
  * SIP historical bars back to 2016; the most recent 15 minutes are not permitted.
  * IEX historical bars start mid-2020.
  * News: Benzinga back to at least 2019 when checked in 2026-09. Since then (found 2026-11-19, confirmed by Alpaca
    support on 2026-11-24, ticket 402305) the API serves only fiscal.ai items from 2026-04-29 on, for every plan, and
    nothing earlier. wt.data.news_archive keeps a local copy from that day (DEC-0003 amendment of 2026-11-26).
"""
from __future__ import annotations

import contextlib
import re
import sys
import threading
import time
from collections import deque
from typing import Iterable, Iterator
from urllib.parse import urlsplit

import pandas as pd
import requests

from wt.core.config import env
from wt.data.feeds import require_feed

DATA = "https://data.alpaca.markets"
TRADING = "https://paper-api.alpaca.markets"

_ROUTE_WORD = re.compile(r"^(v\d+(beta\d+)?|[a-z_-]+)$")   # an API route segment: a version or a lowercase word


def _route(url: str) -> str:
    """The URL's path alone, for a log line: no host, query or key, and every segment that is not a route word (a
    symbol, an id) masked as `*`. A job log is PRIVATE and carries no symbol; the key never leaves the headers."""
    return "/".join(p if not p or _ROUTE_WORD.match(p) else "*" for p in urlsplit(url).path.split("/"))


_call = threading.local()


@contextlib.contextmanager
def call_deadline(end: float) -> Iterator[None]:
    """Every `AlpacaREST.get` this thread makes inside the block gives up at `end` (a time.monotonic value): a wait
    or a retry that would run past it raises TimeoutError instead, and a request's timeout is cut to the time left.

    The live runners' `with_deadline` wraps each data call in it with the caller's own deadline. That deadline returns
    to the caller but cannot stop the call, and an unbounded retry during an outage used to hold the four data
    workers for minutes. Outside any block (research, routine jobs, the runners' startup reads on the main thread),
    `get` retries as before."""
    prior = getattr(_call, "end", None)
    _call.end = end if prior is None else min(prior, end)
    try:
        yield
    finally:
        _call.end = prior


def time_left() -> float | None:
    """Seconds left before this thread's `call_deadline` (None outside one). A reader that is not an `AlpacaREST.get`
    (the SEC's submissions, say) cuts its own timeout to it."""
    end = getattr(_call, "end", None)
    return None if end is None else end - time.monotonic()


@contextlib.contextmanager
def priority_calls() -> Iterator[None]:
    """Every `AlpacaREST.get` this thread makes inside the block draws on the limiter's whole budget, reserve included:
    the live stock desk's stop and exit reads (Gap Hunter v2 watches its stop on the bid), which a minute scan must
    never starve of calls."""
    prior = getattr(_call, "priority", False)
    _call.priority = True
    try:
        yield
    finally:
        _call.priority = prior


class RateLimiter:
    """At most `per_minute` calls in any 60 seconds, shared by every thread of the process (under a lock). Ordinary
    calls stop at `per_minute - reserve`: the last `reserve` calls of the window are kept for priority callers
    (`priority_calls`). A wait that would run past the caller's deadline (`end`, a time.monotonic value) raises
    TimeoutError at once instead of sleeping up to a minute; the lock is never held while sleeping."""

    def __init__(self, per_minute: int = 180, reserve: int = 0):
        if not 0 <= reserve < per_minute:
            raise ValueError("the reserve must leave ordinary calls at least one call a minute")
        self.per_minute, self.reserve = per_minute, reserve
        self.calls: deque[float] = deque()
        self.lock = threading.Lock()

    def wait(self, priority: bool = False, end: float | None = None) -> None:
        cap = self.per_minute if priority else self.per_minute - self.reserve
        while True:
            with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0] >= 60:
                    self.calls.popleft()
                if len(self.calls) < cap:
                    self.calls.append(now)
                    return
                # the call that must age out of the window before this caller fits
                sleep_for = 60 - (now - self.calls[len(self.calls) - cap]) + 0.05
            if end is not None and time.monotonic() + sleep_for > end:
                raise TimeoutError("the rate limiter's wait would run past the caller's deadline")
            time.sleep(max(sleep_for, 0.01))


class SharedRateLimiter:
    """Cross-process cap (plan D6): every process using the same file shares one 60-second window of call
    timestamps, guarded by an exclusive file lock. The process also keeps its own per-minute cap."""

    def __init__(self, path, global_per_minute: int = 180, own_per_minute: int = 180):
        from pathlib import Path
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.cap = global_per_minute
        self.own = RateLimiter(own_per_minute)

    def wait(self, priority: bool = False, end: float | None = None) -> None:
        import fcntl
        import json
        self.own.wait(priority, end)
        while True:
            with open(self.path, "a+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                f.seek(0)
                try:
                    calls = json.loads(f.read() or "[]")
                except ValueError:
                    calls = []
                now = time.time()
                calls = [t for t in calls if now - t < 60]
                if len(calls) < self.cap:
                    calls.append(now)
                    f.seek(0)
                    f.truncate()
                    f.write(json.dumps(calls))
                    return
                sleep_for = 60 - (now - calls[0]) + 0.05
            if end is not None and time.monotonic() + sleep_for > end:
                raise TimeoutError("the shared rate limiter's wait would run past the caller's deadline")
            time.sleep(max(0.05, sleep_for))


class AlpacaREST:
    def __init__(self, per_minute: int = 180, shared: bool = False, global_per_minute: int = 180,
                 key_id: str | None = None, secret: str | None = None, reserve: int = 0):
        """shared=True joins the cross-process limiter (data/.alpaca_rate.json). Research and routine jobs opt in;
        the default keeps the paper runner's existing per-process limiter unchanged. key_id and secret: another
        account's key pair (sleeve S, DEC-0066), both or neither; the default is APCA_API_*, as before. reserve:
        calls a minute only `priority_calls` may use (the per-process limiter)."""
        if (key_id is None) != (secret is None):
            raise ValueError("a key id and its secret go together")
        self.s = requests.Session()
        self.s.headers.update({"APCA-API-KEY-ID": key_id or env("APCA_API_KEY_ID"),
                               "APCA-API-SECRET-KEY": secret or env("APCA_API_SECRET_KEY")})
        if shared:
            from wt.core.config import DATA_DIR
            self.rl = SharedRateLimiter(DATA_DIR / ".alpaca_rate.json", global_per_minute, per_minute)
        else:
            self.rl = RateLimiter(per_minute, reserve)

    def get(self, url: str, params: dict | None = None, tries: int = 8) -> dict | list:
        require_feed(url, params)          # a data request without a feed would follow the subscription (B9)
        end = getattr(_call, "end", None)  # set only inside call_deadline: the caller has a deadline

        def left(wait: float = 0.0) -> float:
            """Seconds left before `end` (no limit outside call_deadline). TimeoutError when `wait` would not fit."""
            if end is None:
                return float("inf")
            rest = end - time.monotonic()
            if rest <= wait:
                raise TimeoutError(f"GET gave up at its caller's deadline: {url}")
            return rest

        for attempt in range(tries):
            left()
            self.rl.wait(priority=getattr(_call, "priority", False), end=end)
            try:
                r = self.s.get(url, params=params, timeout=min(60, left()))
            except requests.RequestException:
                wait = min(60, 2 ** attempt)
                left(wait)
                time.sleep(wait)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                ra = r.headers.get("Retry-After")
                wait = float(ra) if ra and ra.replace(".", "").isdigit() else min(60, 2 ** attempt + 1)
                if r.status_code == 429:
                    # One line per 429 on stderr, which the jobs wrapper appends to the job's log: the count of 429s
                    # a session saw is read from there (the QuantDesk P2 record's row B). Written before the deadline
                    # check so a 429 the deadline cuts short is still counted, in one write so lines from the pool's
                    # threads cannot merge. The path only: no host, query, symbol or key (see _route).
                    print(f"alpaca: 429 on {_route(url)}; waiting {wait:g}s (attempt {attempt + 1}/{tries})\n",
                          end="", file=sys.stderr, flush=True)
                left(wait)
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"GET failed after {tries} tries: {url} {params}")

    def get_response(self, url: str, params: dict | None = None, timeout: float = 60, stream: bool = False,
                     remaining=None) -> requests.Response:
        """One GET with the feed guard and the rate limiter, and no retry: the caller reads the status and the headers
        itself (wt.options.select_fetch counts its requests, honours Retry-After and reads X-RateLimit-Limit).

        `remaining`, when given, is called after the limiter's wait and returns the seconds left in the caller's time
        budget: at zero or below nothing is sent (requests.Timeout), otherwise the timeout is cut to it."""
        require_feed(url, params)          # a data request without a feed would follow the subscription (B9)
        self.rl.wait()
        if remaining is not None:
            left = remaining()
            if left <= 0:
                raise requests.Timeout("the caller's time budget ran out during the rate limiter's wait")
            timeout = min(timeout, left)
        return self.s.get(url, params=params, timeout=timeout, stream=stream)

    # ---- reference data -------------------------------------------------
    def assets(self, status: str) -> list[dict]:
        return self.get(f"{TRADING}/v2/assets", {"status": status, "asset_class": "us_equity"})

    def calendar(self, start: str, end: str) -> pd.DataFrame:
        df = pd.DataFrame(self.get(f"{TRADING}/v2/calendar", {"start": start, "end": end}))
        df["date"] = pd.to_datetime(df["date"]).dt.date
        return df

    # ---- bars -----------------------------------------------------------
    def bars(self, symbols: Iterable[str], timeframe: str, start: str, end: str,
             feed: str = "sip", adjustment: str = "raw") -> pd.DataFrame:
        """Multi-symbol bars, all pages. Returns columns: symbol,t,o,h,l,c,v,n,vw (t = bar START, UTC)."""
        symbols = list(symbols)
        out: list[dict] = []
        for i in range(0, len(symbols), 200):
            params = {"symbols": ",".join(symbols[i:i + 200]), "timeframe": timeframe, "start": start,
                      "end": end, "feed": feed, "adjustment": adjustment, "limit": 10000}
            token = None
            while True:
                if token:
                    params["page_token"] = token
                j = self.get(f"{DATA}/v2/stocks/bars", params)
                for sym, rows in (j.get("bars") or {}).items():
                    for r in rows:
                        r["symbol"] = sym
                        out.append(r)
                token = j.get("next_page_token")
                if not token:
                    break
        if not out:
            return pd.DataFrame(columns=["symbol", "t", "o", "h", "l", "c", "v", "n", "vw"])
        df = pd.DataFrame(out)
        df["t"] = pd.to_datetime(df["t"], utc=True)
        return df[["symbol", "t", "o", "h", "l", "c", "v", "n", "vw"]]

    # ---- news -----------------------------------------------------------
    def news(self, symbols: Iterable[str], start: str, end: str) -> list[dict]:
        symbols = list(symbols)
        out: list[dict] = []
        for i in range(0, len(symbols), 50):
            params = {"symbols": ",".join(symbols[i:i + 50]), "start": start, "end": end,
                      "limit": 50, "include_content": "false", "sort": "asc"}
            token = None
            while True:
                if token:
                    params["page_token"] = token
                j = self.get(f"{DATA}/v1beta1/news", params)
                out.extend(j.get("news", []))
                token = j.get("next_page_token")
                if not token:
                    break
        return out


SIP_DELAY_MIN = 16      # the free plan refuses SIP newer than 15 minutes (HTTP 403, verified 2026-09-28); 1 min margin


def sip_safe_end(now: pd.Timestamp | None = None) -> str:
    """The latest request end the free plan accepts for SIP, as UTC ISO: now - SIP_DELAY_MIN.

    Use it instead of a date-only end: an end of today's US date counts as recent and is refused (403, verified
    2026-09-28), and a date computed from the local Sydney clock is often today's US date."""
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now).tz_convert("UTC")
    return (now - pd.Timedelta(minutes=SIP_DELAY_MIN)).strftime("%Y-%m-%dT%H:%M:%SZ")
