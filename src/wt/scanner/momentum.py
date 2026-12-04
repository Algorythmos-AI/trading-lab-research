"""Gap Hunter v2's scan (DEC-0086 "The scan", HYP-0076): which names qualify at a minute, and which are candidates.

Pure functions over what the runner has read for one name at one minute (`Reading`). Nothing here fetches data,
reads a clock or places an order; `wt.live.scan_s` builds the readings and `wt.live.runner_s` acts on them.

A name qualifies when every rule holds, in the record's order (each failure has its own code, journaled as a count):

  price      the last price is between US$2.00 and US$20.00
  change     up at least +30% on the prior regular-session close (on the session's split basis)
  rvol       today's volume from 04:00 to this minute is at least 5x the mean volume of the same window over the prior
             20 sessions, on the session's split basis (DEC-0085). `rvol_unknown`: no prior session had bars
  volume     today's volume so far is at least 1,000,000 shares
  float      shares outstanding, on the split basis, at most 10M. An unknown count is not a failure here: see below
  spread     the quoted spread at most 1.5% of the price, and at most US$0.10 when the price is under US$10.
             `spread_unknown`: no two-sided quote
  buyout     not a buyout by DEC-0081's reading (the forward news source). `buyout_unknown`: the news could not be read
  offering   not (an offering prospectus filed in the last 30 sessions and up less than +50%). An unreadable filing
             history is journaled (`offering_unknown`) and does not fail the name: a name with no SEC filer number is
             also the name with an unknown float, which the record admits at rank 1
  back_side  not (the day's high made before 07:00 and the price more than 25% under it)
  vwap       the price at or above the session VWAP from 04:00
  news       before 09:30 only (DEC-0088 rule d): at least one item in the 24 hours before this minute in DEC-0081's
             store. `news_unknown`: the news could not be read, so the name fails (never passes silently); the runner
             pages on that code in `Scan.failed`. From 09:30 there is no news condition (DEC-0086 owner reading 3)

Ranking (`candidates`): the qualifying names by % change, dollar volume breaking a tie, then by symbol so the order
never depends on the order the names were read in. The top three ranks are the candidates. A name with an unknown
float is a candidate only at rank 1 with relative volume of at least 50x, and trades at half size; at rank 2 or 3 it
is dropped and its place is not refilled by rank 4 (the record's top three are ranks, not a count to fill).

The leader check (DEC-0088 rule b): the leader is the name ranked 1 by % change among ALL the readings priced $2-$20
and up at least +30%, before the other rules. If the leader fails any rule this minute (a rule-5 drop of an unknown
float counts as a failure), there is no candidate at all this minute: the scan sits out, noted as `leader_failed` and
`leader_<code>` for each of its failure codes (codes only, never the symbol).

A foreign listing (DEC-0088 rule c, `Reading.foreign`) is not a failure: the candidate carries `foreign` and trades at
half size, the halving multiplying with the day's own (`setups_live.MomDay.size_factor`).

Gap Hunter v3 (HYP-0079, DEC-0090) runs these functions with `rules=V3` (`Rules`; every function defaults to V2, the
rules above): $1-$20, at least +20%, volume at least 300,000 before 09:30, float at most 20M, an unknown rvol passing
on 2,000,000 shares so far, no leader check, and news a size factor (no fresh item in the store and no SEC filing in
the 24 hours before a minute before 09:30: half size), never a failure. Spread, buyout, offering, back side and VWAP
are V2's. V3's scans also journal `sole_<code>` (names failing one rule only).
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

PRICE = (2.0, 20.0)
CHANGE_MIN = 0.30
RVOL_MIN = 5.0
RVOL_SESSIONS = 20
RVOL_BASE_FLOOR = 1_000.0           # a baseline mean under this many shares is read as this many (as K-22 floors it)
VOLUME_MIN = 1_000_000.0
FLOAT_MAX = 10_000_000.0
UNKNOWN_FLOAT_RANK = 1
UNKNOWN_FLOAT_RVOL_MIN = 50.0
UNKNOWN_FLOAT_SIZE = 0.5
SPREAD_PCT_MAX = 0.015
SPREAD_ABS_UNDER_10 = 0.10
OFFERING_SESSIONS = 30
OFFERING_STRONG = 0.50
BACK_SIDE_BEFORE_MIN = 7 * 60       # minutes of the New York day: 07:00
BACK_SIDE_DROP = 0.25
NEWS_HOURS = 24.0                   # DEC-0088 rule d: an item in the 24 hours before the minute
NEWS_UNTIL_MIN = 9 * 60 + 30        # ... needed before 09:30 only
TOP_N = 3
EPS = 1e-9

RULES = ("price", "change", "rvol", "volume", "float", "spread", "buyout", "offering", "back_side", "vwap", "news")


@dataclass(frozen=True)
class Rules:
    """One trial's thresholds: the scan's (this module), the scan's prefilter (`wt.live.scan_s`), and the entries',
    window and exits' (`wt.live.setups_live`). `V2` is HYP-0076 exactly as DEC-0086 + DEC-0088 wrote it, and every
    function defaults to it; `V3` is HYP-0079 (DEC-0090). Chosen by the switched-on trial (`rules_for`)."""
    trial: str
    price: tuple[float, float] = PRICE
    change_min: float = CHANGE_MIN
    rvol_min: float = RVOL_MIN
    volume_min: float = VOLUME_MIN
    volume_min_pre: float = VOLUME_MIN          # before 09:30
    float_max: float = FLOAT_MAX
    rvol_unknown_volume: float | None = None    # an unknown rvol passes, at half size, on this much volume so far
    leader: bool = True                         # DEC-0088 rule b: the leader must qualify, or the minute sits out
    news_gate: bool = True                      # DEC-0088 rule d; False: no fresh news is half size, never a failure
    # the entries (setups_live)
    last_min: int = 9 * 60 + 30                 # the last entry minute ...
    extended_last_min: int = 10 * 60            # ... or this one, while the day is green (or always: below)
    extended_needs_green: bool = True
    flat_min: int = 10 * 60                     # everything flat by this minute
    macd_veto: bool = True
    room_r: float = 2.0                         # DEC-0088 rule a
    room_unknown_ok: bool = False
    leg_min_bars: int = 3                       # m1
    pullback_vol_strict: bool = True            # m1: the pullback's volume under the leg's (False: at most)
    level_touches: int = 2                      # m2

    def volume_floor(self, minute: int) -> float:
        return self.volume_min_pre if minute < NEWS_UNTIL_MIN else self.volume_min

    @property
    def flat_reason(self) -> str:
        return f"time_{self.flat_min // 60:02d}{self.flat_min % 60:02d}"


V2 = Rules(trial="HYP-0076")
V3 = Rules(trial="HYP-0079", price=(1.0, 20.0), change_min=0.20, volume_min_pre=300_000.0, float_max=20_000_000.0,
           rvol_unknown_volume=2_000_000.0, leader=False, news_gate=False, extended_needs_green=False,
           flat_min=10 * 60 + 30, macd_veto=False, room_r=1.5, room_unknown_ok=True, leg_min_bars=2,
           pullback_vol_strict=False, level_touches=1)
V3B = replace(V3, change_min=0.15, rvol_min=3.0, room_r=1.0)   # EXP-0063 ladder step 2 (HYP-0079 config_b)
V3_STEP = "a"                       # EXP-0063 part 1's chosen ladder step: "a" (V3) or "b" (V3B), set by the switch PR
RULE_SETS = {V2.trial: V2, V3.trial: V3 if V3_STEP == "a" else V3B}


def rules_for(trial: str) -> Rules:
    """The thresholds of a Gap Hunter trial; any other trial reads V2's (it never scans)."""
    return RULE_SETS.get(trial, V2)


@dataclass(frozen=True)
class Reading:
    """What is known about one name at one minute. Prices in US$, volumes in shares on the session's basis.

    `rvol`: None when no baseline exists. `float_shares`: None when unknown. `buyout`: True, False, or None when the
    news could not be read. `offering_recent`: an offering prospectus in the last 30 sessions (None: unreadable).
    `hod_min`: the minute of the New York day at which the day's high (from 04:00) was made. `minute`: the minute of
    the New York day of the scan. `fresh_news`: an item in DEC-0081's store in the 24 hours before the scan (None: the
    news could not be read). `foreign`: a foreign listing (DEC-0088 rule c), sized at half. `sec_news`: an SEC filing
    in the same 24 hours (only V3 reads it). `context_read`: False when today's bars already fail the name, so its
    day context was never read: its rvol is then `not_read`, not `rvol_unknown`."""
    symbol: str
    last: float
    prev_close: float
    volume: float
    dollar_volume: float
    rvol: float | None
    float_shares: float | None
    bid: float | None
    ask: float | None
    buyout: bool | None
    offering_recent: bool | None
    hod: float
    hod_min: int
    vwap: float
    minute: int
    fresh_news: bool | None
    foreign: bool = False
    sec_news: bool | None = None        # an SEC filing (DEC-0089's forms) in the same 24 hours; V3's size only
    context_read: bool = True           # False: today's bars already fail it, so its day context was never read

    @property
    def change(self) -> float:
        return self.last / self.prev_close - 1.0 if self.prev_close > 0 else float("nan")


def rvol_tod(today: float, baseline: Sequence[float]) -> float | None:
    """Relative volume by time of day: today's 04:00-to-now volume over the mean of the same window in the prior
    sessions given (the last RVOL_SESSIONS of them; already on the session's split basis). None with no baseline."""
    base = [float(x) for x in list(baseline)[-RVOL_SESSIONS:] if math.isfinite(float(x))]
    if not base:
        return None
    return float(today) / max(sum(base) / len(base), RVOL_BASE_FLOOR)


def spread_ok(last: float, bid: float | None, ask: float | None) -> bool | None:
    """Scan rule 6. None when there is no two-sided quote."""
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return None
    s = ask - bid
    if s > SPREAD_PCT_MAX * last + EPS:
        return False
    return not (last < 10.0 and s > SPREAD_ABS_UNDER_10 + EPS)


def failures(r: Reading, rules: Rules = V2) -> list[str]:
    """Every rule the name fails at this minute, as codes in the record's order (empty: it qualifies). An unknown
    float is not among them; `offering_unknown` is a note, not a failure (see the module docstring). Under V3 an
    unknown rvol passes on `rvol_unknown_volume` (sized at half by `scan`), and news is never a failure."""
    out: list[str] = []
    if not (rules.price[0] - EPS <= r.last <= rules.price[1] + EPS):
        out.append("price")
    ch = r.change
    if not (math.isfinite(ch) and ch >= rules.change_min - EPS):
        out.append("change")
    if r.rvol is None:
        if not r.context_read:
            out.append("not_read")
        elif not rvol_unknown_passes(r, rules):
            out.append("rvol_unknown")
    elif r.rvol < rules.rvol_min - EPS:
        out.append("rvol")
    if r.volume < rules.volume_floor(r.minute) - EPS:
        out.append("volume")
    if r.float_shares is not None and r.float_shares > rules.float_max + EPS:
        out.append("float")
    sp = spread_ok(r.last, r.bid, r.ask)
    if sp is None:
        out.append("spread_unknown")
    elif not sp:
        out.append("spread")
    if r.buyout is None:
        out.append("buyout_unknown")
    elif r.buyout:
        out.append("buyout")
    if r.offering_recent and math.isfinite(ch) and ch < OFFERING_STRONG - EPS:
        out.append("offering")
    if r.hod_min < BACK_SIDE_BEFORE_MIN and r.last < r.hod * (1.0 - BACK_SIDE_DROP) - EPS:
        out.append("back_side")
    if r.last < r.vwap - EPS:
        out.append("vwap")
    if rules.news_gate and r.minute < NEWS_UNTIL_MIN:
        if r.fresh_news is None:
            out.append("news_unknown")
        elif not r.fresh_news:
            out.append("news")
    return out


def rvol_unknown_passes(r: Reading, rules: Rules = V2) -> bool:
    """V3: a name with no rvol baseline (no prior session's bars: a new listing) passes on its volume so far."""
    return (rules.rvol_unknown_volume is not None and r.rvol is None and r.context_read
            and r.volume >= rules.rvol_unknown_volume - EPS)


def news_fresh(r: Reading) -> bool:
    """An item in the store or an SEC filing in the 24 hours before the minute (V3's size factor)."""
    return bool(r.fresh_news) or bool(r.sec_news)


def candidate_size(r: Reading, rules: Rules = V2) -> float:
    """1.0, or half: an unknown float at rank 1 (both trials); under V3 also an unknown rvol passed on its volume,
    and no fresh news before 09:30. One half, never a product: the runner's `MomDay.size_factor` reads any size
    under 1.0 as its single half state."""
    half = r.float_shares is None
    if not rules.news_gate:
        half = half or rvol_unknown_passes(r, rules) or (r.minute < NEWS_UNTIL_MIN and not news_fresh(r))
    return UNKNOWN_FLOAT_SIZE if half else 1.0


def leader_pool(r: Reading, rules: Rules = V2) -> bool:
    """Does the name take part in the leader ranking: priced $2-$20 and up at least +30% (DEC-0088 rule b)?"""
    ch = r.change
    return (rules.price[0] - EPS <= r.last <= rules.price[1] + EPS and math.isfinite(ch)
            and ch >= rules.change_min - EPS)


@dataclass(frozen=True)
class Candidate:
    rank: int
    reading: Reading
    size: float                         # 1.0, or UNKNOWN_FLOAT_SIZE for an unknown float at rank 1

    @property
    def symbol(self) -> str:
        return self.reading.symbol

    @property
    def foreign(self) -> bool:
        return self.reading.foreign


@dataclass(frozen=True)
class Scan:
    """One minute's scan: the qualifying names in rank order, the candidates, and the failure counts."""
    qualifying: tuple[Reading, ...]
    candidates: tuple[Candidate, ...]
    failed: dict[str, int]
    notes: dict[str, int]


def rank_key(r: Reading) -> tuple[float, float, str]:
    return (-r.change, -r.dollar_volume, r.symbol)


def scan(readings: Iterable[Reading], rules: Rules = V2) -> Scan:
    """Qualify every reading, rank the qualifying names and choose the candidates. Under V3 there is no leader check
    and each name's one-or-half size is `candidate_size`. `sole_<code>` notes (V3 only): names failing one rule."""
    qual: list[Reading] = []
    failed: dict[str, int] = {}
    notes: dict[str, int] = {}
    pool: list[tuple[Reading, list[str]]] = []
    for r in readings:
        why = failures(r, rules)
        if leader_pool(r, rules):
            pool.append((r, why))
        for k in why:
            failed[k] = failed.get(k, 0) + 1
        if rules is not V2 and len(why) == 1:
            notes[f"sole_{why[0]}"] = notes.get(f"sole_{why[0]}", 0) + 1
        if r.offering_recent is None:
            notes["offering_unknown"] = notes.get("offering_unknown", 0) + 1
        if not why:
            qual.append(r)
    qual.sort(key=rank_key)
    if pool and rules.leader:                                 # DEC-0088 rule b: the leader must qualify, or sit out
        lead, lead_why = min(pool, key=lambda x: rank_key(x[0]))
        lead_why = list(lead_why)
        if not lead_why and lead.float_shares is None and not (
                lead.rvol is not None and lead.rvol >= UNKNOWN_FLOAT_RVOL_MIN - EPS):
            lead_why = ["float_unknown"]                      # rule 5's own clause: not admitted as a candidate
        if lead_why:
            notes["leader_failed"] = 1
            for k in lead_why:
                notes[f"leader_{k}"] = 1
            return Scan(tuple(qual), (), dict(sorted(failed.items())), dict(sorted(notes.items())))
    cands: list[Candidate] = []
    for i, r in enumerate(qual[:TOP_N], start=1):
        if r.float_shares is None:
            if i == UNKNOWN_FLOAT_RANK and r.rvol is not None and r.rvol >= UNKNOWN_FLOAT_RVOL_MIN - EPS:
                cands.append(Candidate(i, r, UNKNOWN_FLOAT_SIZE))
            else:
                notes["float_unknown_dropped"] = notes.get("float_unknown_dropped", 0) + 1
            continue
        cands.append(Candidate(i, r, candidate_size(r, rules)))
    return Scan(tuple(qual), tuple(cands), dict(sorted(failed.items())), dict(sorted(notes.items())))
