"""Full trade text for the private ntfy topic (owner waiver of 2026-12-09, AGENTS.md "Data classes").

The private topic may carry the symbol, the contract, side, quantity, fills, $ and % P&L, the masked account label
and the New York time. It never carries a setup name, a level or research prose (RESTRICTED): every builder here takes
named values only, never a plan object, so nothing else can reach the text. A reason is a closed word, never a raw
code. A builder never raises: a value it cannot read shows as "?".

The public topic is unchanged: its text still comes from the guards in `wt.ops.alerts`.
"""
from __future__ import annotations

import datetime as dt
import functools
import math
import re
from collections.abc import Callable
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
_OCC = re.compile(r"([A-Z.]{1,6})(\d{2})(\d{2})(\d{2})([CP])(\d{8})")
_F = TypeVar("_F", bound=Callable[..., tuple[str, str]])

CLONE_REASONS = {"premium": "stop", "breakeven": "breakeven", "time": "time", "target": "target",
                 "next-level": "target", "flatten": "close", "day-loss": "latch", "chart": "invalidated",
                 "blind": "data", "stock-feed-stalled": "data", "operational": "operational", "retry": "operational"}
GH_REASONS = {"stop": "stop", "runner_prior_5m_low": "trail", "target": "target", "adopted_exit": "adopted"}


def _num(x: Any) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def px(x: Any) -> str:
    """A price, two decimals ("?" when unreadable)."""
    f = _num(x)
    return "?" if f is None else f"{f:.2f}"


def usd(x: Any, sign: bool = False) -> str:
    """Dollars with a thousands separator: $1,000.00, or +$49.30 / -$20.35 with `sign`."""
    f = _num(x)
    if f is None:
        return "$?"
    s = f"${abs(f):,.2f}"
    return (("-" if f < 0 else "+") + s) if sign else s


def pct(x: Any, digits: int = 1) -> str:
    """A fraction as a signed percent: 0.246 -> +24.6%."""
    f = _num(x)
    return "?%" if f is None else f"{f * 100:+.{digits}f}%"


def whole(x: Any) -> str:
    f = _num(x)
    return "?" if f is None or not f.is_integer() else str(int(f))


def et(at: Any) -> str:
    """HH:MM ET for an aware datetime or an ISO string ("?" when unreadable or naive)."""
    try:
        t = dt.datetime.fromisoformat(at) if isinstance(at, str) else at
        if not isinstance(t, dt.datetime) or t.tzinfo is None:
            return "? ET"
        return f"{t.astimezone(NY):%H:%M} ET"
    except (TypeError, ValueError):
        return "? ET"


def contract(symbol: str, session: str) -> str:
    """An OCC symbol as `XYZ 100C 01/15`, with ` 0DTE` when it expires on `session` (YYYY-MM-DD). Anything else is
    shown as it is (the symbol is private-class)."""
    m = _OCC.fullmatch(str(symbol))
    if not m:
        return str(symbol)
    root, yy, mm, dd, cp, k = m.groups()
    strike = f"{int(k) / 1000:g}"
    zero = " 0DTE" if session == f"20{yy}-{mm}-{dd}" else ""
    return f"{root} {strike}{cp} {mm}/{dd}{zero}"


def account_label(number: Any) -> str:
    """The masked account label: the last three characters only (`…ABC`); empty when unknown."""
    s = str(number or "").strip()
    return f"…{s[-3:]}" if len(s) >= 3 else ""


def clone_reason(code: Any, state: Any) -> str:
    if state == "unresolved":
        return "hand"
    return CLONE_REASONS.get(code, "other") if isinstance(code, str) else "other"


def gh_reason(code: Any) -> str:
    if not isinstance(code, str):
        return "other"
    return "close" if code.startswith("eod_") else GH_REASONS.get(code, "other")


def _total(fn: _F) -> _F:
    @functools.wraps(fn)
    def inner(*a: Any, **kw: Any) -> tuple[str, str]:
        try:
            return fn(*a, **kw)
        except Exception:  # noqa: BLE001 — a private text must never cost the public page or the trade
            return "Trade page", "A trade page could not be built; the public topic has the short form."
    return inner  # type: ignore[return-value]


def _who(desk: str, account: str) -> str:
    return f"{desk} {account}".rstrip()


@_total
def clone_entry(*, contract: str, qty: Any, fill: Any, stop_pct: Any, target_pct: Any, account: str,
                at: Any) -> tuple[str, str]:
    f, n = _num(fill), _num(qty)
    sp, tp = _num(stop_pct), _num(target_pct)
    cost = None if f is None or n is None else f * 100 * n
    stop = None if f is None or sp is None else f * (1 - sp / 100)
    target = None if f is None or tp is None else f * (1 + tp / 100)
    sp_s = "?" if sp is None else f"-{sp:g}%"
    tp_s = "?" if tp is None else f"+{tp:g}%"
    return (f"Clone ENTRY {contract}",
            f"{_who('PAPER-O clone', account)} | BUY {whole(qty)} {contract} at {px(f)} = {usd(cost)} | "
            f"stop {px(stop)} ({sp_s}) | target {px(target)} ({tp_s}) | {et(at)}")


@_total
def clone_exit(*, contract: str, qty: Any, fill: Any, exit_fill: Any, pnl: Any, rop: Any, reason: Any,
               account: str, filled_at: Any, at: Any, state: Any = "closed") -> tuple[str, str]:
    reason = clone_reason(reason, state)      # a raw code never reaches the text
    return (f"Clone EXIT {contract} {usd(pnl, sign=True)} ({pct(rop)})",
            f"{_who('PAPER-O clone', account)} | SELL {whole(qty)} {contract} at {px(exit_fill)} "
            f"(in {px(fill)} at {et(filled_at)}) | P&L {usd(pnl, sign=True)} / {pct(rop)} after fees | "
            f"reason {reason} | {et(at)}")


@_total
def gh_entry(*, symbol: str, qty: Any, fill: Any, stop: Any, account: str, at: Any) -> tuple[str, str]:
    f, s, n = _num(fill), _num(stop), _num(qty)
    cost = None if f is None or n is None else f * n
    risk = None if f is None or s is None or n is None else (f - s) * n
    move = None if f is None or s is None or not f else (s - f) / f
    return (f"Gap Hunter ENTRY {symbol} {whole(qty)} sh",
            f"{_who('PAPER-S Gap Hunter', account)} | BUY {whole(qty)} {symbol} at {px(f)} = {usd(cost)} | "
            f"stop {px(s)} ({pct(move)}, 1R = {usd(risk)}) | {et(at)}")


@_total
def gh_exit(*, symbol: str, qty: Any, entry: Any, exit_px: Any, r_mult: Any, reason: Any, estimated: bool,
            account: str, at: Any) -> tuple[str, str]:
    reason = gh_reason(reason)                # a raw code never reaches the text
    e, x, n, r = _num(entry), _num(exit_px), _num(qty), _num(r_mult)
    pnl = None if e is None or x is None or n is None else (x - e) * n
    move = None if e is None or x is None or not e else (x - e) / e
    r_s = "?R" if r is None else f"{r:+.2f}R"
    est = " | exit price estimated" if estimated else ""
    return (f"Gap Hunter EXIT {symbol} {usd(pnl, sign=True)} ({pct(move)})",
            f"{_who('PAPER-S Gap Hunter', account)} | SELL {whole(qty)} {symbol} at {px(x)} (in {px(e)}) | "
            f"P&L {usd(pnl, sign=True)} / {pct(move)} / {r_s} | reason {reason}{est} | {et(at)}")
