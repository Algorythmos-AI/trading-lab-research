"""Sleeve S: the registered reversal rule (HYP-0019's entry and exit, traded by HYP-0070), read live.

The batch simulation sees a whole day at once: it finds a signal, then lets `wt.backtest.engine.simulate` decide
whether the entry fills and how the trade ends. A live runner sees one closed bar at a time and has to carry those
engine rules itself. This module is those rules as small pure functions over closed bars, so the runner and the
tests share one statement of each:

  signal      `wt.signals.spec_setups.reversal_long`, unchanged, acted on only when it forms on the newest closed bar;
  the order   a buy stop-limit at the trigger with a limit 10% of R above it (the strict collar), valid until five
              minutes after the signal's five-minute bucket ended;
  no order    the spread at the signal is unknown or over US$0.05, or the collar is narrower than the slippage the
              simulation charges (it never fills such an entry, so the desk does not send one);
  cancelled   a bar after the signal trades under the stop before the entry fills, or reaches the trigger without
              filling the order (the simulation's "gapped through the collar": no trade), or the order expires;
  exit        all shares at the target fixed at the signal; the stagnation stop (under +0.5R once five minutes
              have passed); the protective stop at the low of the day when the signal formed.

A name gets two attempts a day. An attempt that is refused for its spread, or whose order does not fill, ends the
name for the day, as in `scripts/r3_intraday.py chains`. Nothing here places an order or reads a clock.

The registered gap entries (ENT-GG-1 to ENT-GG-4, traded by HYP-0071 in the day's primary name) are here too, under
the neutral codes e1 to e4. The batch detectors (`wt.signals.spec_setups`) read a whole day: they find an order's
expiry by bar index, skip a signal on the newest bar, and two of them decide a signal by looking at the bar it would
fill on. A live desk has closed bars and a clock. So each rule is restated as a function of the closed bars and the
minute in progress that answers one question: which order of this rule should be resting right now, if any.

  e1  from the 09:30 bar's close: a buy over the lowest pre-market level that bar left unbroken, until 10:00;
  e2  the 09:30 bar's high for the 09:31 minute only; then, from 09:35, the first five minutes' high until 09:50;
  e3  from 09:50: the first completed five-minute pattern (flag, flat top, ABCD), until 11:00;
  e4  once a bar has closed under the open: over the newest closed bar's high (never under the open), re-priced at
      every bar, until 10:00.

A rule's order is gone once a closed bar after its signal reached its trigger (it filled, or it never will), or
traded under its stop first, or its window ended. `gap_walk` is the batch outcome read this way, bar by bar, with
the engine's own fill arithmetic; tests/unit/test_gap_live.py holds each rule to the batch detector and the engine.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pandas as pd

from wt.backtest.engine import EntrySignal
from wt.backtest.management import ema as _engine_ema
from wt.core.clock import ET
from wt.core.types import OrderStatus
from wt.scanner.momentum import V2, V3, Rules
from wt.signals.bars import PM_OPEN, RTH_OPEN, bucket_complete_at, et_minutes, resample_clock
from wt.signals.common import ema
from wt.signals.musts import first_minute_volume_ok, nearest_above, reward_risk_ok, spread_ok
from wt.signals.patterns import Pattern, abcd, bull_flag, flat_top
from wt.signals.setups import TICK
from wt.signals.spec_setups import ATTEMPTS, bv_1m, bv_5m, reversal_long

TRIAL = "HYP-0070"
MAX_ATTEMPTS = ATTEMPTS["REV-1"]
COLLAR_FRAC_OF_R = 0.10          # wt.backtest.engine.Costs.collar_frac_of_R
MIN_SLIP = 0.01                  # scripts/r3_intraday.py: slippage = max(1 cent, half the spread)
ORDER_LIFE_MIN = 5               # the entry rests until five minutes after its bucket ended
STAGNATION_MIN = 5               # wt.backtest.management.MeanRevert5
STAGNATION_R = 0.5
PREV_MIN_BARS = 60               # reversal_long needs this much of the prior session to warm its indicators up


def rev_context(prev_rth: pd.DataFrame, daily_volumes: list[float], curve: np.ndarray) -> dict[str, Any]:
    """What `reversal_long` reads besides today's bars. `daily_volumes`: the prior sessions' volumes, oldest first,
    on today's share basis."""
    v = [float(x) for x in daily_volumes if x is not None and np.isfinite(x)]
    return {"prev_rth": prev_rth, "curve": curve,
            "adv5": float(np.mean(v[-5:])) if v else 0.0, "adv20": float(np.mean(v[-20:])) if v else 0.0}


def first_index_after(bars: pd.DataFrame, t: Any, inclusive: bool = False) -> int:
    """Index of the first bar that starts after `t` (or at it, if inclusive); len(bars) when there is none."""
    ts = pd.to_datetime(bars.t, utc=True)
    at = pd.Timestamp(t).tz_convert("UTC")
    return int(((ts < at) if inclusive else (ts <= at)).sum())


def fresh_signal(bars: pd.DataFrame, ctx: dict[str, Any], start: int) -> tuple[EntrySignal | None, bool]:
    """(signal, fresh). The first signal from bar `start` on, and whether it formed on the newest closed bar. A
    signal on an older bar was missed (a data gap, a late start): it is reported and never acted on."""
    if len(bars) <= start:
        return None, False
    sig = reversal_long(bars.reset_index(drop=True), ctx, start=start)
    if sig is None:
        return None, False
    return sig, sig.bar_index == len(bars) - 1


def bucket_end_minute(bars: pd.DataFrame, sig: EntrySignal) -> int:
    """The minute of day at which the signal's five-minute bucket ended."""
    t5, _ = resample_clock(bars, 5)
    done = bucket_complete_at(t5, bars, 5)
    hits = [k for k in range(len(t5)) if int(done[k]) == sig.bar_index
            and abs(round(float(t5.h.iloc[k]) + TICK, 4) - sig.trigger) < 1e-9]
    if not hits:
        m = int(et_minutes(bars)[sig.bar_index])
        return RTH_OPEN + ((m - RTH_OPEN) // 5 + 1) * 5
    return int(t5.end.iloc[hits[-1]])


@dataclass(frozen=True)
class Staged:
    """One entry the desk may rest: every price on the cent grid."""
    symbol: str
    attempt: int                 # 1 or 2
    signal_t: pd.Timestamp       # start of the bar the signal formed on
    trigger: float
    limit: float
    stop: float
    target: float
    expires_at: dt.datetime      # the order is cancelled at this time if it has not filled
    spread: float

    @property
    def risk(self) -> float:
        return self.trigger - self.stop


def stage(symbol: str, attempt: int, sig: EntrySignal, bars: pd.DataFrame, day: dt.date,
          spread: float | None) -> tuple[Staged | None, str]:
    """(order, "") or (None, why not). `spread`: the NBBO spread at the signal in dollars, None when unknown."""
    if not spread_ok(spread):
        return None, "spread"
    assert spread is not None
    trigger = math.ceil(round(sig.trigger * 100, 6)) / 100
    stop = math.floor(round(sig.stop * 100, 6)) / 100
    risk = trigger - stop
    if risk < 2 * TICK - 1e-9 or sig.target is None:
        return None, "risk"
    limit = math.floor(round((trigger + COLLAR_FRAC_OF_R * risk) * 100, 6)) / 100
    if trigger + max(MIN_SLIP, spread / 2) > limit + 1e-9:
        return None, "collar"                  # the simulation never fills this entry (strict collar, D38)
    end = bucket_end_minute(bars, sig) + ORDER_LIFE_MIN
    expires = dt.datetime.combine(day, dt.time(end // 60, end % 60), tzinfo=ET)
    return Staged(symbol, attempt, pd.Timestamp(bars.t.iloc[sig.bar_index]), round(trigger, 2), round(limit, 2),
                  round(stop, 2), round(float(sig.target), 2), expires, float(spread)), ""


def entry_verdict(bars: pd.DataFrame, s: Staged, filled_qty: int, now: dt.datetime) -> str | None:
    """Why a resting entry must be cancelled now, or None while it may keep resting. Read from closed bars after
    the signal bar, oldest first, in the simulation's order on each bar: the trigger before the stop."""
    after = bars[pd.to_datetime(bars.t, utc=True) > s.signal_t]
    for bar in after.itertuples():
        if float(bar.h) >= s.trigger - 1e-9:
            # the bar that reached the trigger has closed: what filled is the trade; nothing may fill later
            return "partial_fill" if filled_qty else "no_fill"
        if float(bar.l) < s.stop - 1e-9:
            return "stop_traded_first"
    if now >= s.expires_at:
        return "expired"
    return None


def entry_bar_time(bars: pd.DataFrame, s: Staged) -> pd.Timestamp | None:
    """Start of the bar the entry filled on: the first closed bar after the signal that reached the trigger. None
    until that bar has closed. Read from the bars, never from the time a poll noticed the fill, so it is the bar
    the simulation enters on and it survives a restart."""
    after = bars[pd.to_datetime(bars.t, utc=True) > s.signal_t]
    hit = after[after.h.astype(float) >= s.trigger - 1e-9]
    return pd.Timestamp(hit.t.iloc[0]) if len(hit) else None


def target_price(staged_target: float, entry: float, stop: float) -> float:
    """The exit target: the one fixed at the signal, or 2R above the fill if the fill came in over it."""
    return round(staged_target if staged_target > entry else entry + 2.0 * (entry - stop), 2)


def stagnant(bars: pd.DataFrame, entry_t: Any, entry: float, stop: float) -> bool:
    """The stagnation stop, asked at the close of the newest bar: at least five minutes since the entry bar began,
    and the close under +0.5R. Never on the entry bar itself."""
    if not len(bars) or entry <= stop:
        return False
    entry_bar = pd.Timestamp(entry_t).tz_convert("UTC").floor("min")
    last_t = pd.Timestamp(bars.t.iloc[-1]).tz_convert("UTC")
    if last_t <= entry_bar:
        return False
    minutes = (last_t - entry_bar).total_seconds() / 60 + 1
    return minutes >= STAGNATION_MIN and float(bars.c.iloc[-1]) - entry < STAGNATION_R * (entry - stop)


@dataclass
class NameState:
    """One universe name's day."""
    start_t: pd.Timestamp        # signals are read from the first bar at or after this time
    inclusive: bool = True       # False after a trade: from the bar after the one it exited on
    attempts: int = 0            # entries that filled
    done: str = ""               # why the name is finished for the day ("" while it is live)

    def start_index(self, bars: pd.DataFrame) -> int:
        return first_index_after(bars, self.start_t, inclusive=self.inclusive)

    def after_trade(self, exit_t: Any) -> None:
        self.attempts += 1
        if self.attempts >= MAX_ATTEMPTS:
            self.done = "attempts"
        self.start_t, self.inclusive = pd.Timestamp(exit_t).tz_convert("UTC").floor("min"), False


# ---- the registered gap exit, one closed bar at a time ----------------------------------------------------------------
# wt.backtest.management.WT ("SPEC-0001 EXT-01..06"), as the engine applies it bar by bar:
#   stop first; a failed breakout bar exits at the next open; then, on bars after the entry bar, the first target
#   sells half (the whole position when it is under two shares) and moves the stop to breakeven; before that target
#   the stagnation stop applies; after it the stop trails the low of each completed five-minute bucket and a
#   five-minute close under EMA9 exits at the next open.
WT_TARGET_R = 2.0
EMA_N = 9


@dataclass
class WTState:
    """What the gap exit remembers between bars. `stop` is where the protective stop should rest now."""
    entry: float
    stop0: float                 # the stop at entry: R is measured against it
    qty0: int
    t1: float                    # the first target
    entry_bar: pd.Timestamp      # start of the bar the entry filled on
    stop: float
    partial_done: bool = False
    last_bucket: int = -1        # the last completed five-minute bucket already applied
    stop_reason: str = "stop"    # what a stop-out is called: the engine renames it once the stop has trailed
    bv_fail: bool = False        # the breakout bar failed its volume check: out at the next open
    bv_bar: pd.Timestamp | None = None   # the bar at whose close that check is known (None: the entry bar)

    @property
    def risk(self) -> float:
        return self.entry - self.stop0

    @property
    def t1_price(self) -> float:
        """The first target as an order price: on the cent grid, never under the target itself."""
        return math.ceil(round(self.t1 * 100, 6)) / 100

    @property
    def partial_qty(self) -> int:
        """Shares the first target sells: half, or everything when the position is under two shares."""
        return self.qty0 if self.qty0 < 2 else self.qty0 // 2


def wt_start(entry: float, stop0: float, qty0: int, entry_bar: Any, signal_target: float | None,
             bv_fail: bool = False, bv_bar: Any = None) -> WTState:
    risk = entry - stop0
    t1 = signal_target if signal_target and signal_target > entry else entry + WT_TARGET_R * risk
    # t1 is kept exactly as the engine computes it (entry + 2 x (entry - stop), unrounded): the engine compares a
    # bar's high with that number, and a rounded copy would call a touch one bar sooner or later than it does
    return WTState(entry=entry, stop0=stop0, qty0=int(qty0), t1=float(t1),
                   entry_bar=pd.Timestamp(entry_bar).tz_convert("UTC").floor("min"), stop=stop0, bv_fail=bv_fail,
                   bv_bar=None if bv_bar is None else pd.Timestamp(bv_bar).tz_convert("UTC").floor("min"))


@dataclass(frozen=True)
class WTAction:
    """One thing the gap exit asks for at the close of the newest bar.
    kind: "exit" (the whole position, at the market, at the next open), "partial" (sell `qty` at `price` or
    better: the first target), or "stop" (raise the resting stop to `price`)."""
    kind: str
    reason: str
    qty: int = 0
    price: float = 0.0


def _ema(values: np.ndarray, n: int) -> np.ndarray:
    """The exit engine's own EMA (wt.backtest.management.ema), not an algebraically equal form: with equal closes
    the two differ in the last bit, and a close exactly on the EMA must exit in both or in neither."""
    return _engine_ema(np.asarray(values, float), n)


def wt_on_partial(s: WTState) -> WTAction:
    """The first target has sold: the stop goes to breakeven."""
    s.partial_done = True
    s.stop = max(s.stop, s.entry)
    return WTAction("stop", "breakeven", price=round(s.stop, 4))


def wt_step(bars: pd.DataFrame, s: WTState, warm_c5: list[float] | None = None) -> list[WTAction]:
    """What the exit asks for at the close of the newest closed bar, in the engine's order. `bars`: the session's
    closed bars. The stop itself rests at the broker and the first target is a price to sell at, so neither is
    decided here; this is everything else. The state is advanced as the engine advances its own."""
    if not len(bars):
        return []
    last_t = pd.Timestamp(bars.t.iloc[-1]).tz_convert("UTC")
    if last_t < s.entry_bar:
        return []
    if s.bv_fail and last_t == (s.entry_bar if s.bv_bar is None else s.bv_bar):
        return [WTAction("exit", "breakout_volume_fail")]     # before the target and the rule exits, as the engine
    if last_t == s.entry_bar:
        return []                                             # targets and rule exits start on the bar after entry
    if not s.partial_done:
        return [WTAction("exit", f"time_stop_{STAGNATION_MIN}m")] if stagnant(bars, s.entry_bar, s.entry, s.stop0) else []
    b5, done = resample_clock(bars, 5)
    k = int(done[-1])
    if k < 0 or k == s.last_bucket:
        return []
    s.last_bucket = k
    s.stop_reason = "runner_prior_5m_low"
    out: list[WTAction] = []
    low = float(b5.l.iloc[k])
    if low > s.stop + 1e-9:
        s.stop = low
        out.append(WTAction("stop", "runner_prior_5m_low", price=round(low, 4)))
    warm = np.asarray(warm_c5 or [], float)
    e5 = _ema(np.r_[warm, b5.c.to_numpy(float)], EMA_N)[len(warm):]
    if float(b5.c.iloc[k]) < float(e5[k]):
        out.append(WTAction("exit", "runner_5m_close_below_ema9"))
    return out


# ---- the registered gap entries, one closed bar at a time -------------------------------------------------------------
GAP_TRIAL = "HYP-0071"
ROTATION_TRIAL = "HYP-0072"                # DEC-0076: the same entries, in the best-ranked tier-2 name with a valid order
GAP_TRIALS = (GAP_TRIAL, ROTATION_TRIAL)   # the gap trials of the desk; a session trades at most one of them
GAP_CODES = ("e1", "e2", "e3", "e4")       # ENT-GG-1 .. ENT-GG-4; a journal row or a page carries the code only
GAP_FIRST_MIN_VOL = 100_000.0
GAP_MIN_RR = 2.0
E1_END, E1_STOP_CAP = 600, 0.20            # ENT-GG-1: until 10:00; the stop is at most 20 cents under the trigger
E2_ONE_MIN, E2_FIVE_FROM, E2_FIVE_END = RTH_OPEN + 1, RTH_OPEN + 5, 590
E3_FIRST, E3_LAST, E3_FRESH_AFTER = 590, 660, 585
E4_END = 600
GAP_LAST_MINUTE = max(E1_END, E2_FIVE_END, E3_LAST, E4_END)     # no gap entry rests at or after this minute


@dataclass(frozen=True)
class GapOrder:
    """The order one gap entry rule wants resting now. Prices are the batch signal's own (four decimals)."""
    code: str                    # e1..e4
    trigger: float
    stop: float
    signal_i: int                # index of the closed bar the batch detector calls the signal bar
    valid_until: int             # minute of day: the order may fill only on a bar that starts before it
    one_bar: bool = False        # re-decided at every bar: it rests for the minute in progress only
    bv: str = ""                 # the breakout-volume check its fill carries: "1m", "5m" or none

    @property
    def risk(self) -> float:
        return self.trigger - self.stop


def gap_context(row: Any, pm_bars: pd.DataFrame | None) -> dict[str, Any]:
    """What the gap entries read besides today's bars, from the primary's row of the 09:25 pool and its pre-market
    minute bars: the same dictionary `scripts/r3_run.py ctx_for` builds (a test holds the two together)."""
    def get(key: str) -> Any:
        return row.get(key) if hasattr(row, "get") else getattr(row, key, None)

    def num(v: Any) -> float | None:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return f if math.isfinite(f) else None

    pat = None
    kind, trig, stop = get("pm_pattern"), num(get("pm_pattern_trigger")), num(get("pm_pattern_stop"))
    if isinstance(kind, str) and trig is not None and stop is not None:
        pat = Pattern(kind, trig, stop, -1, trig)
    levels = get("overhead_levels")
    overhead = [] if levels is None or isinstance(levels, (int, float, str)) else [float(x) for x in levels]
    pm = pm_bars if pm_bars is not None else pd.DataFrame(columns=["t", "o", "h", "l", "c", "v"])
    return {"pm_high": num(get("pm_high")), "pm_pattern": pat, "pm_bars": pm.reset_index(drop=True),
            "overhead": overhead}


def _ceiling(ctx: dict[str, Any], trig: float) -> float | None:
    """The nearest level over the trigger: daily overhead levels and the pre-market high (spec_setups._ceiling)."""
    levels = list(ctx.get("overhead") or [])
    pmh = ctx.get("pm_high")
    if pmh is not None and pmh > trig:
        levels.append(pmh)
    return nearest_above(levels, trig)


def _room(ctx: dict[str, Any], trig: float, stop: float) -> bool:
    return bool(reward_risk_ok(trig, stop, _ceiling(ctx, trig), GAP_MIN_RR))


def _opened(bars: pd.DataFrame, m: np.ndarray) -> bool:
    """The session's first bar is the 09:30 bar and it traded the first-minute volume."""
    return bool(len(bars) and int(m[0]) == RTH_OPEN and first_minute_volume_ok(float(bars.v.iloc[0]), GAP_FIRST_MIN_VOL))


@dataclass(frozen=True)
class GapWhy:
    """One rule's answer for a minute: its order, or why it has none. Journal words only (codes, never a setup name).

    `why`: "ok" (an order rests), "not_opened" (no 09:30 bar, or under the first-minute volume), "waiting" (its
    window has not opened), "no_level" (no pre-market level over the 09:30 high), "no_pattern", "never_red" (no bar
    has closed under the open), "no_room" (under 2:1 to the nearest level over the trigger: `trigger`, `stop` and
    `ceiling` say which), "spent" (its order was reached, or traded under its stop) or "closed" (its window is over)."""
    code: str
    why: str
    order: GapOrder | None = None
    trigger: float | None = None
    stop: float | None = None
    ceiling: float | None = None

    def row(self) -> dict[str, Any]:
        """The journal's words for it: the reason, with the prices when they say something."""
        out: dict[str, Any] = {"why": self.why}
        for k in ("trigger", "stop", "ceiling"):
            v = getattr(self, k)
            if v is not None:
                out[k] = round(float(v), 4)
        return out


def _no_room(code: str, ctx: dict[str, Any], trig: float, stop: float) -> GapWhy:
    return GapWhy(code, "no_room", None, trig, stop, _ceiling(ctx, trig))


def _still(order: GapOrder, bars: pd.DataFrame, m: np.ndarray, now_min: int) -> GapWhy:
    """The order, if it should still rest: no closed bar after its signal has reached its trigger (then it filled or
    it never will), none traded under its stop first, and its window is open. The engine's entry loop, bar by bar."""
    h, low = bars.h.to_numpy(float), bars.l.to_numpy(float)
    for k in range(order.signal_i + 1, len(bars)):
        if int(m[k]) >= order.valid_until:
            return GapWhy(order.code, "closed")
        if h[k] >= order.trigger or low[k] < order.stop:
            return GapWhy(order.code, "spent", None, order.trigger, order.stop)
    if now_min < order.valid_until:
        return GapWhy(order.code, "ok", order, order.trigger, order.stop)
    return GapWhy(order.code, "closed")


def _e1(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int, m: np.ndarray) -> GapWhy:
    if not _opened(bars, m):
        return GapWhy("e1", "not_opened")
    h0, l0 = float(bars.h.iloc[0]), float(bars.l.iloc[0])
    levels: list[tuple[float, float | None]] = []
    pat = ctx.get("pm_pattern")
    if pat is not None:
        levels.append((float(pat.trigger), float(pat.stop)))
    if ctx.get("pm_high") is not None:
        levels.append((float(ctx["pm_high"]), None))
    unbroken = [x for x in levels if x[0] > h0 + 1e-9]
    if not unbroken:
        return GapWhy("e1", "no_level")
    lvl, pstop = min(unbroken, key=lambda x: x[0])
    trig = round(lvl + TICK, 4)
    stop = round(max((pstop if pstop is not None else l0) - TICK, trig - E1_STOP_CAP), 4)
    if trig - stop < TICK or not _room(ctx, trig, stop):
        return _no_room("e1", ctx, trig, stop)
    return _still(GapOrder("e1", trig, stop, 0, E1_END, bv="1m"), bars, m, now_min)


def gap_e1(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int,
           m: np.ndarray | None = None) -> GapOrder | None:
    """ENT-GG-1 (`gg_level_break`): over the lowest pre-market level the 09:30 bar left unbroken."""
    return _e1(bars, ctx, now_min, et_minutes(bars) if m is None else m).order


def _e2(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int, m: np.ndarray) -> GapWhy:
    if not _opened(bars, m):
        return GapWhy("e2", "not_opened")
    h, low = bars.h.to_numpy(float), bars.l.to_numpy(float)
    trig1, stop1 = round(h[0] + TICK, 4), round(low[0] - TICK, 4)
    room1 = _room(ctx, trig1, stop1)
    if room1:
        if len(bars) == 1 and now_min == E2_ONE_MIN:
            o = GapOrder("e2", trig1, stop1, 0, E2_ONE_MIN + 1, one_bar=True)
            return GapWhy("e2", "ok", o, trig1, stop1)
        if len(bars) > 1 and int(m[1]) == E2_ONE_MIN and h[1] >= trig1:
            return GapWhy("e2", "spent", None, trig1, stop1)   # it triggered: the ladder's one attempt is spent
    if now_min < E2_FIVE_FROM:
        return GapWhy("e2", "waiting") if room1 else _no_room("e2", ctx, trig1, stop1)
    first5 = m < E2_FIVE_FROM
    sig = int(np.nonzero(first5)[0][-1])
    trig5, stop5 = round(float(h[first5].max()) + TICK, 4), round(float(low[first5].min()) - TICK, 4)
    if not _room(ctx, trig5, stop5):
        return _no_room("e2", ctx, trig5, stop5)
    return _still(GapOrder("e2", trig5, stop5, sig, E2_FIVE_END), bars, m, now_min)


def gap_e2(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int,
           m: np.ndarray | None = None) -> GapOrder | None:
    """ENT-GG-2 (`orb_ladder`): the 09:30 bar's high, for the 09:31 minute only; if that order did not trigger (or
    had no 2:1 room), the first five minutes' high from 09:35 to 09:50. The batch detector learns whether the
    one-minute order triggered by reading the 09:31 bar; here the order simply rests for that minute."""
    return _e2(bars, ctx, now_min, et_minutes(bars) if m is None else m).order


def _e3(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int, m: np.ndarray | None) -> GapWhy:
    if now_min < E3_FIRST:
        return GapWhy("e3", "waiting")
    if not len(bars) or not first_minute_volume_ok(float(bars.v.iloc[0]), GAP_FIRST_MIN_VOL):
        return GapWhy("e3", "not_opened")
    pm = ctx.get("pm_bars")
    allb = pd.concat([pm, bars], ignore_index=True) if pm is not None and len(pm) else bars.reset_index(drop=True)
    off = len(allb) - len(bars)
    b5, _ = resample_clock(allb, 5, anchor=PM_OPEN)
    starts = b5.start.to_numpy()
    rth = np.nonzero(starts >= RTH_OPEN)[0]
    if not len(rth):
        return GapWhy("e3", "no_pattern")
    rth0 = int(rth[0])
    done = bucket_complete_at(b5, allb, 5)
    e9 = ema(b5.c.to_numpy(float), 9)
    ends = b5.end.to_numpy()
    roomless: GapWhy | None = None
    for k in range(rth0, len(b5)):
        end = int(ends[k])
        if end < E3_FIRST or end > E3_LAST or done[k] < 0:
            continue
        sig = int(done[k]) - off
        if sig < 0:
            continue
        pat = bull_flag(b5, k, ema_values=e9)
        cons_start = k - pat.meta["flag_bars"] + 1 if pat else None
        if pat is None:
            pat = flat_top(b5, k, ema_values=e9)
            cons_start = k - pat.meta["window_bars"] + 1 if pat else None
        if pat is None:
            pat = abcd(b5, k, start=rth0, ema_values=e9)
            cons_start = pat.meta["c_idx"] if pat else None
        if pat is None or cons_start is None or starts[cons_start] < E3_FRESH_AFTER:
            continue
        trig, stop = round(pat.trigger + TICK, 4), round(pat.stop - TICK, 4)
        if trig - stop < TICK or not _room(ctx, trig, stop):
            roomless = _no_room("e3", ctx, trig, stop)
            continue
        return _still(GapOrder("e3", trig, stop, sig, E3_LAST, bv="5m"), bars,
                      et_minutes(bars) if m is None else m, now_min)
    return roomless if roomless is not None else GapWhy("e3", "no_pattern")


def gap_e3(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int,
           m: np.ndarray | None = None) -> GapOrder | None:
    """ENT-GG-3 (`continuation_5m`): the first five-minute bull flag, flat top or ABCD that completes between 09:50
    and 11:00 with its consolidation starting at or after 09:45. The rule has one signal a day: the first."""
    return _e3(bars, ctx, now_min, m).order


def _e4(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int, m: np.ndarray) -> GapWhy:
    if not _opened(bars, m):
        return GapWhy("e4", "not_opened")
    o, h, low, c = (bars[k].to_numpy(float) for k in "ohlc")
    o0, n, was_below = float(o[0]), len(bars), False
    for j in range(1, n + 1):                                  # j: the bar that the order made at bar j-1's close acts on
        was_below = was_below or bool(c[j - 1] < o0)
        if j < n and int(m[j]) >= E4_END:
            return GapWhy("e4", "closed")
        if not was_below:
            continue
        trig = round(max(o0, float(h[j - 1])) + TICK, 4)
        stop = round(float(low[:j].min()) - TICK, 4)
        rests = trig - stop >= TICK and _room(ctx, trig, stop)
        if j == n:
            if rests and now_min < E4_END:
                return GapWhy("e4", "ok", GapOrder("e4", trig, stop, j - 1, E4_END, one_bar=True), trig, stop)
            return GapWhy("e4", "closed") if rests else _no_room("e4", ctx, trig, stop)
        if rests and h[j] >= trig:
            return GapWhy("e4", "spent", None, trig, stop)      # that order triggered: the rule's one attempt is spent
    return GapWhy("e4", "never_red")


def gap_e4(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int,
           m: np.ndarray | None = None) -> GapOrder | None:
    """ENT-GG-4 (`red_to_green`): once a bar has closed under the opening price, a buy over the newest closed bar's
    high, never under the open, with the stop under the low of the day. Re-priced at every bar until 10:00. The
    batch detector names the bar that triggered; here the order rests one bar ahead of it."""
    return _e4(bars, ctx, now_min, et_minutes(bars) if m is None else m).order


GAP_RULES = {"e1": gap_e1, "e2": gap_e2, "e3": gap_e3, "e4": gap_e4}
_GAP_WHY = {"e1": _e1, "e2": _e2, "e3": _e3, "e4": _e4}


def gap_reasons(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int, codes: tuple[str, ...] = GAP_CODES,
                m: np.ndarray | None = None) -> dict[str, GapWhy]:
    """Each rule's answer for minute `now_min`: its order, or why it has none. The same code as `gap_orders`, which
    keeps only the orders. Empty before the 09:30 bar has closed and from 11:00."""
    if not len(bars) or now_min >= GAP_LAST_MINUTE:
        return {}
    b = bars.reset_index(drop=True)
    m = et_minutes(b) if m is None else m
    return {code: _GAP_WHY[code](b, ctx, now_min, m) for code in codes}


def gap_orders(bars: pd.DataFrame, ctx: dict[str, Any], now_min: int, codes: tuple[str, ...] = GAP_CODES,
               m: np.ndarray | None = None) -> list[GapOrder]:
    """Every rule's order that should rest during minute `now_min`, from the session's closed bars (all of them
    started before that minute). Nothing before the 09:30 bar has closed, nothing from 11:00. `m`: the bars'
    minutes of day, when the caller already has them."""
    return [w.order for w in gap_reasons(bars, ctx, now_min, codes, m).values() if w.order is not None]


def gap_choose(orders: list[GapOrder]) -> GapOrder | None:
    """The one order that may rest: the lowest trigger among the valid ones, the first a rising price reaches
    (DEC-0068, note of 2026-11-20). Ties go to the lower rule number."""
    return min(orders, key=lambda x: (x.trigger, x.code)) if orders else None


def engine_entry(order: GapOrder, bar_open: float, slip: float) -> float | None:
    """The entry price `wt.backtest.engine.simulate` gives a bar that reached the trigger, or None when it gives no
    fill: the bar opened over the collar, or the expected fill is beyond it (the strict collar)."""
    limit = order.trigger + COLLAR_FRAC_OF_R * order.risk
    if bar_open > limit:
        return None
    want = max(order.trigger, bar_open) + slip
    if want > limit + 1e-9:
        return None
    return float(min(want, limit))


@dataclass(frozen=True)
class GapAttempt:
    """The bar that first reached the resting order's trigger: the day's one attempt."""
    bar_i: int
    order: GapOrder
    fill: float | None           # the engine's entry price; None when the engine gives no fill


def gap_walk(bars: pd.DataFrame, ctx: dict[str, Any], codes: tuple[str, ...] = GAP_CODES, slip: float = MIN_SLIP,
             start: int = 0, last_bar: int | None = None,
             seen: set[str] | None = None) -> GapAttempt | None:
    """The day read as the desk reads it: at each bar's close the lowest valid order rests for the next bar, and
    the first bar to reach it is the attempt. `start`: the first bar index whose close is decided on (bars before
    it were walked already). `last_bar`: no entry on a bar at or after this index (the end-of-day flatten).
    `seen` collects the codes that had a valid order at any time."""
    b = bars.reset_index(drop=True)
    m = et_minutes(b) if len(b) else np.array([], int)
    o, h = b.o.to_numpy(float), b.h.to_numpy(float)
    stop_at = len(b) if last_bar is None else min(len(b), last_bar)
    for i in range(max(start, 0), stop_at - 1):
        nxt = int(m[i + 1])
        if nxt >= GAP_LAST_MINUTE:
            break
        orders = gap_orders(b.iloc[: i + 1], ctx, nxt, codes, m[: i + 1])
        if seen is not None:
            seen.update(x.code for x in orders)
        order = gap_choose(orders)
        if order is not None and h[i + 1] >= order.trigger:
            return GapAttempt(i + 1, order, engine_entry(order, float(o[i + 1]), slip))
    return None


def gap_bv(kind: str, bars: pd.DataFrame, pm_bars: pd.DataFrame | None, entry_i: int) -> tuple[int, bool] | None:
    """The breakout-volume check of an entry filled on bar `entry_i`: (the bar at whose close it is known, whether
    it failed). None while it is not known yet, and for an entry that carries none. `bars`: closed bars."""
    if kind not in ("1m", "5m") or entry_i >= len(bars):
        return None
    info = (bv_1m if kind == "1m" else bv_5m)(bars.reset_index(drop=True), pm_bars)
    at = int(info["complete"][entry_i])
    return None if at < 0 else (at, not bool(info["ok"][entry_i]))


def gap_cents(order: GapOrder) -> tuple[float, float]:
    """(trigger, stop) on the cent grid: the trigger never under the rule's, the stop never over it."""
    return (round(math.ceil(round(order.trigger * 100, 6)) / 100, 2),
            round(math.floor(round(order.stop * 100, 6)) / 100, 2))


def gap_stage(symbol: str, attempt: int, order: GapOrder, bars: pd.DataFrame, day: dt.date, spread: float | None,
              now_min: int) -> tuple[Staged | None, str]:
    """(the order on the cent grid, "") or (None, why not): the spread must, at least two cents of risk, and a
    collar wide enough for the slippage the simulation charges. A one-bar order is cancelled when the minute it
    was decided for ends; the others when their window does."""
    if not spread_ok(spread):
        return None, "spread"
    assert spread is not None
    trigger, stop = gap_cents(order)
    risk = trigger - stop
    if risk < 2 * TICK - 1e-9:
        return None, "risk"
    limit = math.floor(round((trigger + COLLAR_FRAC_OF_R * risk) * 100, 6)) / 100
    if trigger + max(MIN_SLIP, spread / 2) > limit + 1e-9:
        return None, "collar"
    end = min(now_min + 1, order.valid_until) if order.one_bar else order.valid_until
    expires = dt.datetime.combine(day, dt.time(end // 60, end % 60), tzinfo=ET)
    return Staged(symbol, attempt, pd.Timestamp(bars.t.iloc[order.signal_i]), round(trigger, 2), round(limit, 2),
                  round(stop, 2), 0.0, expires, float(spread)), ""


# ---- Gap Hunter v2 (DEC-0086 "The entries", "Exits", "Day limits", "Size"; HYP-0076) --------------------------------
# The two entries and their vetoes, as functions of the candidate's closed one-minute bars from 04:00 and the last
# trade read at the poll. A trigger is a trade at or over a price, so it is decided at a poll on the last trade, never
# by an order resting at the broker (pre-market takes limit orders only). Codes m1 and m2; never a setup's name.
#
#   m1  first pullback: a leg of at least 3 bars making higher highs, or at least +10% off its swing low; then 1 to 3
#       bars whose highs stay under the leg's high, on less average volume than the leg's bars. Trigger: the newest
#       closed bar's high + $0.01. Stop: the pullback's low - $0.01.
#   m2  level break and hold: the level is the next whole or half dollar above the newest close, or the day's high
#       when that is nearer. At least 2 of the last 10 closed bars reached it without closing over it. Trigger: the
#       level + $0.01, while the newest closed bar's volume is over the mean of the 20 bars before it. Stop: the level
#       - max($0.05, half the 14-bar ATR).
#
# Readings this code takes where the record leaves a choice (listed in the pull request for the owner):
#   * "the current bar's volume" is the forming minute's, read live (DEC-0088 choice h; `scan_s.forming_volume`), over
#     the mean of the 20 closed bars before it. When it cannot be read, the newest closed bar's is used, as DEC-0086's
#     code did, and the row says so (`vol: closed`).
#   * m2's level is read on the live price (DEC-0088 choice h): the next whole or half dollar over the price, or the
#     day's high if nearer; a level the price has broken in the forming minute (over the newest close, at or under the
#     price - $0.01) is the level being broken, so its trigger is live. With no live price, the newest close is used.
#   * room to resistance is read on the DAILY chart (DEC-0088 rule a): the nearer, over the entry, of the 200-day SMA of
#     the split-adjusted prior closes and the nearest prior daily high over the last 252 sessions; no entry unless it
#     is at least 2R away, and none over the entry is blue sky. The SMA is left out under 200 prior sessions; the highs
#     are read over whatever history exists. The intraday high is not resistance. No daily read: `room_unknown`. Room
#     is an entry check, never a scan rule. Checked on the trigger here and again on the ask in the runner (`mom_room_ok`).
#   * MACD (DEC-0088 choice e): its EMAs run over the previous session's closes (the seed) then today's; while fewer
#     than 35 closes exist it is undefined, and an undefined MACD is not a veto.
#   * the 09:30 opening-auction bar is not read by the red-volume veto (DEC-0088 choice i).
#   * the bid must be at least $0.01 over the stop at the decision (DEC-0088 choice f; `bid_over_stop`).
#   * the size is from the worst fill (DEC-0088 choice g): risk per share = (ask + entry pad) - (stop - exit pad).
#   * a leg is the run of bars up to the newest bar before the pullback, each with a higher high than the one before;
#     its "3 bars" are the bars that made a higher high; its swing low is the lowest low of the run and its start bar.
#   * ATR(14) is the mean true range of the last 14 closed bars; the session VWAP uses each bar's (h + l + c) / 3.
#   * the risk bounds and the size are measured from the ask at the decision (the price the limit buy pays), not the
#     trigger: `mom_signal` checks them on the trigger, and the runner again on the ask (`mom_risk_ok`).
MOM_TRIAL = "HYP-0076"
MOM_V3_TRIAL = V3.trial             # HYP-0079 (DEC-0090): Gap Hunter v3, the same desk on looser rules
MOM_TRIALS = (MOM_TRIAL, MOM_V3_TRIAL)
MOM_CODES = ("m1", "m2")
MOM_START_MIN = 7 * 60               # 07:00 New York: the scan and the entries begin
MOM_LAST_MIN = 9 * 60 + 30           # 09:30: the last entry minute, or 10:00 while the day's realised P&L is above zero
MOM_EXTENDED_LAST_MIN = 10 * 60
MOM_FLAT_MIN = 10 * 60               # everything flat by 10:00
MOM_OPEN_VETO_MIN = 9 * 60 + 30      # 09:30:00-09:30:59: no entry
TICK_UP = 0.01
LEG_MIN_BARS = 3
LEG_MIN_GAIN = 0.10
PULLBACK_BARS = (1, 3)
LEVEL_TOUCHES = 2
LEVEL_LOOKBACK = 10
VOL_AVG_N = 20
ATR_N = 14
M2_STOP_MIN = 0.05
RETRACE_MAX = 0.5
TAIL_LOOKBACK = 3
RED_VOL_LOOKBACK = 15
EXTENSION_ATR = 2.0
RISK_MIN = 0.03
RISK_MAX_PCT = 0.05
ENTRY_PAD = (0.10, 0.03)             # limit = ask + min($0.10, 3% of the price); exits: bid - the same
ENTRY_LIFE_S = 60.0
QUICK_FAIL_S = 180.0
MOM_RISK_PCT = 1.0                   # % of book equity per trade (EXP-0051 risk_pct_per_trade)
SIZE_PAD = 0.02                      # DEC-0086's size pad, replaced by DEC-0088 choice g (the worst fill); kept for record
ROOM_R = 2.0                         # DEC-0088 rule a: the daily level at least 2R over the entry
ROOM_SMA_N = 200                     # the 200-day SMA of split-adjusted prior closes
ROOM_HIGHS_N = 252                   # prior daily highs read, the last 252 sessions
OPEN_AUCTION_MIN = 9 * 60 + 30       # DEC-0088 choice i: the 09:30 bar is not read by the red-volume veto
MOM_ENTRIES_MAX = 4
MOM_PER_NAME_MAX = 2
GIVE_BACK_START_R = 1.0
GIVE_BACK_KEEP = 0.5
MACD = (12, 26, 9)


def pad(price: float) -> float:
    """The lesser of $0.10 and 3% of the price, on the cent grid (never 0)."""
    return max(round(min(ENTRY_PAD[0], ENTRY_PAD[1] * price), 2), 0.01)


def entry_limit(ask: float) -> float:
    return round(ask + pad(ask), 2)


def exit_limit(bid: float) -> float:
    return max(round(bid - pad(bid), 2), 0.01)


def half_dollar_above(price: float, strict: bool = True) -> float:
    """The next whole or half dollar over `price` (strictly over, or at or over with strict=False)."""
    k = math.floor(price * 2 + 1e-9) + 1 if strict else math.ceil(price * 2 - 1e-9)
    return k / 2


def _arr(bars: pd.DataFrame, col: str) -> np.ndarray:
    return np.asarray(bars[col], dtype=float)


def atr(bars: pd.DataFrame, n: int = ATR_N) -> float | None:
    """Mean true range of the last n closed bars (None with fewer than n + 1 bars)."""
    if len(bars) < n + 1:
        return None
    h, low, c = _arr(bars, "h"), _arr(bars, "l"), _arr(bars, "c")
    tr = np.maximum(h[1:], c[:-1]) - np.minimum(low[1:], c[:-1])
    return float(tr[-n:].mean())


def session_vwap(bars: pd.DataFrame) -> float | None:
    """VWAP of the session's bars from 04:00, on each bar's typical price. None with no volume."""
    v = _arr(bars, "v")
    if not len(bars) or v.sum() <= 0:
        return None
    tp = (_arr(bars, "h") + _arr(bars, "l") + _arr(bars, "c")) / 3
    return float((tp * v).sum() / v.sum())


def macd_hist(closes: np.ndarray, seed: np.ndarray | None = None) -> float | None:
    """MACD(12,26,9) minus its signal line at the newest close; None before 26 + 9 closes. `seed`: earlier closes
    (the previous session's, DEC-0088 choice e) the EMAs run over first."""
    fast, slow, sig = MACD
    if seed is not None and len(seed):
        closes = np.concatenate([np.asarray(seed, float), np.asarray(closes, float)])
    if len(closes) < slow + sig:
        return None
    line = ema(closes, fast) - ema(closes, slow)
    return float(line[-1] - ema(line, sig)[-1])


@dataclass(frozen=True)
class DailyRoom:
    """A name's daily-chart resistance (DEC-0088 rule a), from split-adjusted prior sessions only: the 200-day SMA of
    the closes (None under 200 sessions), and the daily highs of the last 252 sessions (or as many as exist)."""
    sma200: float | None
    highs: tuple[float, ...]


def daily_room_level(entry: float, d: DailyRoom) -> float | None:
    """The nearer, over the entry, of the 200-day SMA and the nearest prior daily high; None: blue sky."""
    over = [x for x in (d.sma200, *d.highs) if x is not None and x > entry + 1e-9]
    return min(over) if over else None


def mom_room_ok(entry: float, stop: float, d: DailyRoom | None, rules: Rules = V2) -> bool | None:
    """Room to daily resistance: (level - entry) >= 2 x (entry - stop) (V3: 1.5 x), or blue sky. None: the daily
    bars are unknown (V3: unknown passes)."""
    if d is None:
        return True if rules.room_unknown_ok else None
    lvl = daily_room_level(entry, d)
    return lvl is None or lvl - entry >= rules.room_r * (entry - stop) - 1e-9


def bid_over_stop(bid: float | None, stop: float) -> bool:
    """DEC-0088 choice f: the bid at the decision at least $0.01 over the stop (unknown: no)."""
    return bid is not None and bid >= stop + TICK_UP - 1e-9


def vol_above_avg(bars: pd.DataFrame, i: int, n: int = VOL_AVG_N) -> bool:
    """Is bar i's volume over the mean of the n bars before it (of as many as there are; none: no)."""
    v = _arr(bars, "v")
    prior = v[max(0, i - n):i]
    return bool(len(prior)) and float(v[i]) > float(prior.mean())


def topping_tail(bars: pd.DataFrame, i: int) -> bool:
    """Bar i: an upper wick at least twice the body and at least half the range, on volume over the 20-bar mean."""
    o, h, low, c = (float(bars[k].iloc[i]) for k in ("o", "h", "l", "c"))
    rng, body, wick = h - low, abs(c - o), h - max(o, c)
    return rng > 0 and wick >= 2 * body - 1e-12 and wick >= rng / 2 - 1e-12 and vol_above_avg(bars, i)


@dataclass(frozen=True)
class MomSignal:
    """One entry's state on a candidate at a poll: `why` is "ok" (it may enter now), or the reason it may not."""
    code: str
    why: str
    trigger: float | None = None
    stop: float | None = None
    leg_high: float | None = None
    leg_low: float | None = None
    vol: str | None = None             # m2: whose volume was read, "live" or "closed" (DEC-0088 choice h)

    def row(self) -> dict[str, Any]:
        out: dict[str, Any] = {"why": self.why}
        for k in ("trigger", "stop"):
            v = getattr(self, k)
            if v is not None:
                out[k] = round(float(v), 4)
        if self.vol is not None:
            out["vol"] = self.vol
        return out


def m1_setup(bars: pd.DataFrame, rules: Rules = V2) -> MomSignal:
    """The first-pullback pattern on the closed bars (no live price, no veto): trigger and stop, or why not."""
    if len(bars) < 2:
        return MomSignal("m1", "no_pattern")
    h, low, v = _arr(bars, "h"), _arr(bars, "l"), _arr(bars, "v")
    n = len(bars)
    for k in range(PULLBACK_BARS[0], PULLBACK_BARS[1] + 1):        # the pullback: the newest k bars
        e = n - 1 - k                                               # the leg's last bar
        if e < 1:
            break
        if not np.all(h[e + 1:] < h[e] - 1e-12):
            continue
        s = e
        while s > 0 and h[s] > h[s - 1] + 1e-12:
            s -= 1
        made = e - s                                                # bars that made a higher high
        if made < 1:
            continue                                                # the bar before the pullback must be the leg's
        leg_low = float(low[s:e + 1].min())
        leg_high = float(h[e])
        if made < rules.leg_min_bars and not (leg_low > 0 and leg_high >= leg_low * (1 + LEG_MIN_GAIN) - 1e-12):
            continue
        pb, leg = float(v[e + 1:].mean()), float(v[s:e + 1].mean())
        if pb >= leg if rules.pullback_vol_strict else pb > leg + 1e-9:
            return MomSignal("m1", "pullback_volume", leg_high=leg_high, leg_low=leg_low)
        stop = round(float(low[e + 1:].min()) - TICK_UP, 2)
        trig = round(float(h[-1]) + TICK_UP, 2)
        return MomSignal("m1", "ok", trig, stop, leg_high, leg_low)
    return MomSignal("m1", "no_pattern")


def m2_level(bars: pd.DataFrame, price: float | None) -> float:
    """m2's level on the live price (DEC-0088 choice h). A whole or half dollar, or the day's high, that the price has
    broken in the forming minute (over the newest close, at or under the price - $0.01, and the price no more than the
    entry pad over its trigger) is the level being broken: the highest such. Otherwise the next whole or half dollar
    over the price, or the day's high when that is nearer. With no live price, the newest close stands in for it
    (DEC-0086's code)."""
    h, c = _arr(bars, "h"), _arr(bars, "c")
    close = float(c[-1])
    hod = float(h.max())
    if price is None:
        price = close
    broken = []
    for lvl in (math.floor((price - TICK_UP) * 2 + 1e-9) / 2, hod):
        trig = lvl + TICK_UP
        if close + 1e-9 < lvl and trig <= price + 1e-9 and price <= trig + pad(trig) + 1e-9:
            broken.append(lvl)
    if broken:
        return max(broken)
    level = half_dollar_above(price)
    if price < hod - 1e-12 and hod < level:
        level = hod
    return level


def m2_setup(bars: pd.DataFrame, price: float | None = None, live_volume: float | None = None,
             rules: Rules = V2) -> MomSignal:
    """The level-break pattern (no veto): the level on the live price, the touches on the closed bars, and the forming
    minute's volume over the mean of the 20 closed bars before it (the newest closed bar's when it is unknown)."""
    touches = max(rules.level_touches, 1)
    if len(bars) < touches:
        return MomSignal("m2", "no_pattern")
    h, c, v = _arr(bars, "h"), _arr(bars, "c"), _arr(bars, "v")
    level = m2_level(bars, price)
    w = slice(max(0, len(bars) - LEVEL_LOOKBACK), len(bars))
    touched = int(np.sum((h[w] >= level - 1e-9) & (c[w] < level - 1e-9)))
    if touched < touches:
        return MomSignal("m2", "no_pattern")
    if live_volume is not None:
        prior = v[-VOL_AVG_N:]
        vol, heavy = "live", bool(len(prior)) and float(live_volume) > float(prior.mean())
    else:
        vol, heavy = "closed", vol_above_avg(bars, len(bars) - 1)
    if not heavy:
        return MomSignal("m2", "bar_volume", round(level + TICK_UP, 2), vol=vol)
    a = atr(bars) or 0.0
    stop = round(level - max(M2_STOP_MIN, a / 2), 2)
    return MomSignal("m2", "ok", round(level + TICK_UP, 2), stop, vol=vol)


def mom_vetoes(bars: pd.DataFrame, price: float, now_min_s: tuple[int, int], sig: MomSignal,
               seed: np.ndarray | None = None, rules: Rules = V2) -> list[str]:
    """Every DEC-0086 veto that holds now, for an entry `sig` whose pattern is in place (codes, record order).
    `price`: the last trade. `now_min_s`: (minute of the New York day, second). `seed`: the MACD seed closes. An
    undefined MACD (fewer than 35 closes with the seed) is not a veto (DEC-0088 choice e)."""
    out: list[str] = []
    hist = macd_hist(_arr(bars, "c"), seed) if rules.macd_veto else None
    if hist is not None and hist <= 0:
        out.append("macd")
    vw = session_vwap(bars)
    if vw is None or price < vw - 1e-9:
        out.append("under_vwap")
    if sig.code == "m1" and sig.leg_high is not None and sig.leg_low is not None and sig.stop is not None:
        low = sig.stop + TICK_UP
        if sig.leg_high - low > RETRACE_MAX * (sig.leg_high - sig.leg_low) + 1e-9:
            out.append("retrace")
    n = len(bars)
    if any(topping_tail(bars, i) for i in range(max(0, n - TAIL_LOOKBACK), n)):
        out.append("topping_tail")
    if n:
        v = _arr(bars, "v").copy()
        auction = np.asarray(et_minutes(bars)) == OPEN_AUCTION_MIN   # DEC-0088 choice i: not the opening auction
        v[auction] = -1.0
        big = int(np.argmax(v))                                   # the first of equal highest volumes
        if v[big] >= 0 and big >= n - RED_VOL_LOOKBACK and float(bars.c.iloc[big]) < float(bars.o.iloc[big]):
            out.append("red_volume")
    a = atr(bars)
    e9 = float(ema(_arr(bars, "c"), EMA_N)[-1]) if n else None
    if a is not None and e9 is not None and price > e9 + EXTENSION_ATR * a + 1e-9:
        out.append("extended")
    if now_min_s[0] == MOM_OPEN_VETO_MIN:
        out.append("open_minute")
    return out


def mom_signal(code: str, bars: pd.DataFrame, price: float | None, now_min_s: tuple[int, int],
               seed: np.ndarray | None = None, live_volume: float | None = None,
               daily: DailyRoom | None = None, rules: Rules = V2) -> MomSignal:
    """One entry on one candidate at a poll: "ok" when its pattern holds, the last trade is at or over its trigger,
    no veto holds, the risk per share is inside its bounds and there is room to daily resistance (`no_room`, or
    `room_unknown` with no daily reading; DEC-0088 rule a); otherwise the first reason it is not. `seed`,
    `live_volume`, `daily`: `scan_s.MomScanner.live_inputs`."""
    sig = m1_setup(bars, rules) if code == "m1" else m2_setup(bars, price, live_volume, rules)
    if sig.why != "ok" or sig.trigger is None or sig.stop is None:
        return sig
    risk = sig.trigger - sig.stop
    if risk < RISK_MIN - 1e-9 or risk > RISK_MAX_PCT * sig.trigger + 1e-9:
        return replace(sig, why="risk_bounds")
    if price is None:
        return replace(sig, why="no_price")
    room = mom_room_ok(sig.trigger, sig.stop, daily, rules)
    if room is None:
        return replace(sig, why="room_unknown")
    if not room:
        return replace(sig, why="no_room")
    veto = mom_vetoes(bars, price, now_min_s, sig, seed, rules)
    if veto:
        return replace(sig, why=f"veto_{veto[0]}")
    if price < sig.trigger - 1e-9:
        return replace(sig, why="waiting")
    return sig


def mom_risk_ok(entry: float, stop: float) -> bool:
    """The risk per share from the price the entry pays: at least $0.03 and at most 5% of it."""
    risk = entry - stop
    return RISK_MIN - 1e-9 <= risk <= RISK_MAX_PCT * entry + 1e-9


def mom_signals(bars: pd.DataFrame, price: float | None, now_min_s: tuple[int, int],
                seed: np.ndarray | None = None, live_volume: float | None = None,
                daily: DailyRoom | None = None, rules: Rules = V2) -> dict[str, MomSignal]:
    return {c: mom_signal(c, bars, price, now_min_s, seed, live_volume, daily, rules) for c in MOM_CODES}


def mom_choose(sigs: dict[str, MomSignal]) -> MomSignal | None:
    """The entry to take when both fire: the lower trigger (the nearer one), m1 on a tie."""
    ok = [s for s in sigs.values() if s.why == "ok"]
    return min(ok, key=lambda s: (s.trigger or 0.0, s.code)) if ok else None


# ---- v2 exits ------------------------------------------------------------------------------------------------------------
@dataclass
class MomExit:
    """What the v2 exit remembers. `stop` is the stop the runner watches (none rests at the broker); `ref` the price a
    new high must beat (the highest trade known at the fill); `peak` the highest trade seen since."""
    entry: float
    stop0: float
    qty0: int
    fill_at: str                      # ISO time of the fill
    ref: float
    stop: float = 0.0
    peak: float = 0.0
    new_high: bool = False
    half_done: bool = False
    last_bar: str = ""

    def __post_init__(self) -> None:
        self.stop = self.stop or self.stop0
        self.peak = self.peak or self.ref

    @property
    def risk(self) -> float:
        return self.entry - self.stop0

    @property
    def t1(self) -> float:
        """The next whole or half dollar at least 1R over the entry, or entry + 2R if none is nearer."""
        lvl = half_dollar_above(self.entry + self.risk, strict=False)
        two = self.entry + 2 * self.risk
        return round(min(lvl, two), 4)

    @property
    def half_qty(self) -> int:
        return self.qty0 if self.qty0 < 2 else self.qty0 // 2


def mom_exit_step(s: MomExit, now: pd.Timestamp, now_min: int, bid: float | None, last: float | None,
                  bars: pd.DataFrame, rules: Rules = V2) -> tuple[str, str] | None:
    """The first exit that applies now, as ("all" | "half", reason), or None. Advances `s` (peak, new high, the
    newest bar applied). `bars`: the closed one-minute bars; `last`: the last trade; `bid`: the current bid."""
    # only bars that start after the fill's minute: the fill minute's own high may be a trade before the fill
    after = bars[pd.to_datetime(bars.t, utc=True) > pd.Timestamp(s.fill_at).floor("min")] if len(bars) else bars
    seen = [float(x) for x in after.h] if len(after) else []
    if last is not None:
        seen.append(float(last))
    if seen:
        s.peak = max(s.peak, max(seen))
    if s.peak > s.ref + 1e-9:
        s.new_high = True
    if now_min >= rules.flat_min:
        return "all", rules.flat_reason
    if bid is not None and bid <= s.stop + 1e-9:
        return "all", "stop" if not s.half_done else "stop_breakeven"
    if not s.new_high and (now - pd.Timestamp(s.fill_at)).total_seconds() >= QUICK_FAIL_S:
        return "all", "quick_fail"
    if not s.half_done:
        if bid is not None and bid >= s.t1 - 1e-9:
            return ("all" if s.qty0 < 2 else "half"), "first_target"
        return None
    # the rest: on a trade under the prior bar's low, a close under EMA9, or a topping tail
    if len(bars) >= 2:
        newest = str(bars.t.iloc[-1])
        if newest != s.last_bar and pd.Timestamp(bars.t.iloc[-1]) >= pd.Timestamp(s.fill_at).floor("min"):
            s.last_bar = newest
            if float(bars.l.iloc[-1]) < float(bars.l.iloc[-2]) - 1e-9:
                return "all", "under_prior_low"
            if float(bars.c.iloc[-1]) < float(ema(_arr(bars, "c"), EMA_N)[-1]) - 1e-9:
                return "all", "close_under_ema9"
            if topping_tail(bars, len(bars) - 1):
                return "all", "topping_tail"
        if last is not None and last < float(bars.l.iloc[-1]) - 1e-9:
            return "all", "under_prior_low"
    return None


def mom_on_half(s: MomExit, newest_bar: Any = None) -> None:
    """The first target sold: the stop goes to the entry. `newest_bar`: the start of the newest closed bar at the
    sale. The rest's bar rules start after it: a bar that closed before the half sold is not read for them."""
    s.half_done = True
    s.stop = max(s.stop, s.entry)
    if newest_bar is not None:
        s.last_bar = str(newest_bar)


# ---- v2 day limits and size ----------------------------------------------------------------------------------------------
@dataclass
class MomDay:
    """The day's v2 limits, rebuilt from the journal on a restart. `budget`: the full-size risk in US$ (1R)."""
    budget: float
    entries: int = 0
    per_name: dict[str, int] = field(default_factory=dict)
    lost_in: set[str] = field(default_factory=set)
    last_lost: bool = False
    realised: float = 0.0             # US$
    peak: float = 0.0                 # US$, the highest realised P&L once it has reached +1R
    rules: Rules = V2                 # the entry window (V3: to 10:00 whatever the day's P&L)

    def on_entry(self, sym: str) -> None:
        self.entries += 1
        self.per_name[sym] = self.per_name.get(sym, 0) + 1

    def on_close(self, sym: str, pnl: float) -> None:
        self.realised += pnl
        self.last_lost = pnl < 0
        if pnl < 0:
            self.lost_in.add(sym)
        if self.realised >= GIVE_BACK_START_R * self.budget - 1e-9:
            self.peak = max(self.peak, self.realised)

    def day_block(self, now_min: int) -> str | None:
        """Why no new entry may be taken in any name now, or None."""
        if now_min < MOM_START_MIN:
            return "before_window"
        if now_min >= self.rules.extended_last_min:
            return "window_closed"
        if self.rules.extended_needs_green and now_min >= self.rules.last_min and not self.realised > 1e-9:
            return "after_0930_not_green"
        if self.entries >= MOM_ENTRIES_MAX:
            return "entries_max"
        if self.peak > 0 and self.realised <= GIVE_BACK_KEEP * self.peak + 1e-9:
            return "give_back"
        return None

    def name_block(self, sym: str) -> str | None:
        if sym in self.lost_in:
            return "lost_in_name"
        if self.per_name.get(sym, 0) >= MOM_PER_NAME_MAX:
            return "name_max"
        return None

    def size_factor(self, candidate_size: float, foreign: bool = False) -> float:
        """Half on the day's first trade, after a losing trade, or for an unknown float; never less than half (the
        halvings are one state, not a product: reading of the record's "at half size"). A foreign listing halves
        again, on top of that state (DEC-0088 rule c): 0.25 at the least."""
        half = self.entries == 0 or self.last_lost or candidate_size < 1.0
        return (0.5 if half else 1.0) * (0.5 if foreign else 1.0)


def mom_shares(equity: float, factor: float, ask: float, stop: float, limit: float, settled_cash: float,
               max_qty: int, max_notional: float) -> int:
    """1.0% of equity (times the halving) / the worst fill's risk per share, capped by settled cash and the hard caps.
    The worst fill (DEC-0088 choice g): bought at the ask + the entry pad, sold at the stop - the exit pad."""
    risk = equity * MOM_RISK_PCT / 100 * factor
    dist = (ask + pad(ask)) - (stop - pad(stop))
    if dist <= 0 or limit <= 0:
        return 0
    n = int(risk // dist)
    return max(0, min(n, int(settled_cash // limit), int(max_notional // limit), int(max_qty)))


# ---- v2 execution choices the record leaves open (DEC-0086 dated note of 2026-12-02) ---------------------------------
# None of these changes a rule, a threshold or a score of DEC-0086. They decide what the record does not say: what
# the desk does when an order does not fill, when the account's day-trade count binds, and when a price is stale.
PDT_EQUITY = 25_000.0              # under this the broker's pattern-day-trader rule binds
PDT_DAYTRADES = 3                  # day trades in 5 sessions after which a 4th would be refused
LAST_AGE_PRE_S = 30.0              # the newest trade may be this old at an entry decision before 09:30 ...
LAST_AGE_RTH_S = 10.0              # ... and this old from 09:30
EXIT_MARKET_AFTER = 2              # from 09:30: missed limit tries before a market sell
EXIT_PAD_STEPS = 3                 # before 09:30: the pad widens 1x, 2x, then 3x on each missed try
EXIT_PAGE_AFTER = 3                # before 09:30: missed tries before the owner is paged


def pdt_block(equity: float | None, daytrade_count: int | None) -> bool:
    """Would a new entry risk the broker refusing a 4th day trade in 5 sessions (and so a later exit)? Only when
    both readings are known: equity under US$25,000 and at least 3 day trades counted."""
    return equity is not None and daytrade_count is not None and equity < PDT_EQUITY and daytrade_count >= PDT_DAYTRADES


def last_too_old(age_s: float | None, now_min: int) -> bool:
    """Is the last trade too old to decide an entry on (unknown age is too old)?"""
    limit = LAST_AGE_PRE_S if now_min < MOM_OPEN_VETO_MIN else LAST_AGE_RTH_S
    return age_s is None or age_s > limit


def exit_try(misses: int, now_min: int, reason: str, rules: Rules = V2) -> tuple[str, int]:
    """How the next exit order is sent after `misses` missed tries: ("market", 0) or ("limit", pad multiple).
    From 09:30 a market sell after two missed limits, and from 10:00 at once, whatever reason was decided (a quick
    fail decided at 09:59 is not tried again as a limit at 10:00); before 09:30 the pad widens."""
    after_open = now_min >= MOM_OPEN_VETO_MIN
    if after_open and (now_min >= rules.flat_min or reason == rules.flat_reason or misses >= EXIT_MARKET_AFTER):
        return "market", 0
    return "limit", 1 if after_open else min(misses + 1, EXIT_PAD_STEPS)


def exit_reached(order: Any) -> bool:
    """Did an exit try reach the broker (an order it knows, not one it rejected)? A try the guard refused before it
    was sent, e.g. with no fresh bid, is not a miss: it neither widens the pad nor counts toward the page."""
    return order is not None and getattr(order, "status", None) != OrderStatus.REJECTED


def exit_limit_k(bid: float, k: int) -> float:
    """The bid less k times the pad, on the cent grid (never under a cent)."""
    return max(round(bid - k * pad(bid), 2), 0.01)


def slippage(fill: float, ref: float, risk: float, side: str) -> tuple[float, float | None]:
    """(cents a share, R) a fill gave up against the quote it was decided on: a buy against the ask, a sell against
    the bid. Positive is worse than the quote."""
    c = (fill - ref) if side == "buy" else (ref - fill)
    return round(c * 100, 2), (round(c / risk, 4) if risk > 0 else None)
