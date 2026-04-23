"""
splits_engine — Phase 7.33 foundation for stock-split-aware cost basis.

Responsibilities:
  • Fetch + persist vendor split histories (FMP primary) into
    `stock_splits(symbol, ex_date, numerator, denominator, provider)`.
  • Provide a pure helper that adjusts a pre-split price to the
    post-split quote space given a known `as_of_date`.
  • Expose a read helper that returns relevant splits for a symbol
    after a given trade date — the filter that drives the adjustment.

What it deliberately does NOT do:
  • Never mutates `portfolio_positions.avg_cost`. Adjustment is
    always derived at read time so the raw value stays intact for
    audit.
  • Never auto-adjusts when `as_of_date` is unknown. A position with
    no purchase_date is not adjusted — the caller renders a raw P&L
    and the UI surfaces a "looks like pre-split" opt-in badge when
    the heuristic fires (Track D in the plan).

Schema refresher (v20260424_0115):
    stock_splits(symbol TEXT, ex_date DATE, numerator INT, denominator INT,
                 provider TEXT, fetched_at TIMESTAMPTZ, PK (symbol, ex_date))

Ratio semantics (matches FMP `/stable/stock-splits`):
    NVDA 10:1     → numerator=10, denominator=1  → factor = 10.0  (forward)
    reverse 1:10  → numerator=1,  denominator=10 → factor = 0.1   (reverse)
    `adjusted = raw / factor` for a price dated BEFORE the ex_date.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable

from sqlalchemy import text

log = logging.getLogger(__name__)


# ── Dataclass helpers ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class Split:
    symbol: str
    ex_date: date
    numerator: int
    denominator: int
    provider: str | None = None

    @property
    def factor(self) -> float:
        """Multiplicative factor. Divide a pre-split price by this to get
        the post-split equivalent. 10.0 for NVDA 10:1, 0.1 for a 1:10
        reverse split."""
        if self.denominator == 0:
            return 1.0
        return float(self.numerator) / float(self.denominator)


# ── Date coercion ───────────────────────────────────────────────────────────


def _coerce_date(value: Any) -> date | None:
    """Tolerant coercion from str/date/datetime to `date`. Returns None
    when nothing sensible parses so callers can skip the row."""
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        # Try a handful of common shapes without pulling in dateutil.
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(s[: len(fmt) + 4], fmt).date()
            except ValueError:
                continue
    return None


# ── Fetch + persist ─────────────────────────────────────────────────────────


def fetch_and_persist_splits(symbol: str) -> int:
    """Pull the split history for `symbol` from FMP and upsert into
    `stock_splits`. Returns the number of rows written (existing or
    new — UPSERT is idempotent).

    Returns 0 when FMP returns None (API failure / unknown ticker);
    callers should not interpret 0 as "no splits exist" without also
    checking the DB."""
    from ..integrations import fmp  # local import — avoid eager network
    from ..db import get_engine

    raw = fmp.get_stock_splits(symbol)
    if raw is None:
        log.info("splits_engine: fmp returned None for %s — no update", symbol)
        return 0
    if not isinstance(raw, list):
        log.warning("splits_engine: unexpected fmp shape for %s: %r", symbol, type(raw))
        return 0

    rows_written = 0
    eng = get_engine()
    is_sqlite = eng.dialect.name == "sqlite"
    with eng.begin() as conn:
        for item in raw:
            if not isinstance(item, dict):
                continue
            ex_date = _coerce_date(item.get("date") or item.get("ex_date"))
            if ex_date is None:
                continue
            num = item.get("numerator")
            den = item.get("denominator")
            if not isinstance(num, (int, float)) or not isinstance(den, (int, float)):
                continue
            num_i, den_i = int(num), int(den)
            if num_i <= 0 or den_i <= 0:
                continue
            params = {
                "sym": symbol.upper(),
                "d": ex_date.isoformat() if is_sqlite else ex_date,
                "n": num_i,
                "de": den_i,
                "prov": "fmp",
            }
            if is_sqlite:
                conn.execute(text("""
                    INSERT INTO stock_splits (symbol, ex_date, numerator, denominator, provider)
                    VALUES (:sym, :d, :n, :de, :prov)
                    ON CONFLICT (symbol, ex_date) DO UPDATE SET
                        numerator = excluded.numerator,
                        denominator = excluded.denominator,
                        provider = excluded.provider
                """), params)
            else:
                conn.execute(text("""
                    INSERT INTO stock_splits (symbol, ex_date, numerator, denominator, provider)
                    VALUES (:sym, :d, :n, :de, :prov)
                    ON CONFLICT (symbol, ex_date) DO UPDATE SET
                        numerator = EXCLUDED.numerator,
                        denominator = EXCLUDED.denominator,
                        provider = EXCLUDED.provider,
                        fetched_at = now()
                """), params)
            rows_written += 1
    return rows_written


def persist_manual_split(
    symbol: str,
    ex_date: date | str,
    numerator: int,
    denominator: int,
    provider: str = "manual",
) -> bool:
    """Record a split manually (used by the hardcoded seed + by a
    user-triggered "I know this stock split on X" flow). Idempotent."""
    from ..db import get_engine

    ex = _coerce_date(ex_date)
    if ex is None:
        return False
    if numerator <= 0 or denominator <= 0:
        return False

    eng = get_engine()
    is_sqlite = eng.dialect.name == "sqlite"
    params = {
        "sym": symbol.upper(),
        "d": ex.isoformat() if is_sqlite else ex,
        "n": int(numerator),
        "de": int(denominator),
        "prov": provider,
    }
    with eng.begin() as conn:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO stock_splits (symbol, ex_date, numerator, denominator, provider)
                VALUES (:sym, :d, :n, :de, :prov)
                ON CONFLICT (symbol, ex_date) DO UPDATE SET
                    numerator = excluded.numerator,
                    denominator = excluded.denominator,
                    provider = excluded.provider
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO stock_splits (symbol, ex_date, numerator, denominator, provider)
                VALUES (:sym, :d, :n, :de, :prov)
                ON CONFLICT (symbol, ex_date) DO UPDATE SET
                    numerator = EXCLUDED.numerator,
                    denominator = EXCLUDED.denominator,
                    provider = EXCLUDED.provider,
                    fetched_at = now()
            """), params)
    return True


# ── Read helpers ────────────────────────────────────────────────────────────


def get_splits_for_symbol(symbol: str, since: date | None = None) -> list[Split]:
    """Return all known splits for `symbol`, most recent first. When
    `since` is given, restricts to splits with `ex_date > since` —
    the filter for "splits that affect a lot opened on `since`"."""
    from ..db import get_engine

    eng = get_engine()
    with eng.connect() as conn:
        if since is not None:
            is_sqlite = eng.dialect.name == "sqlite"
            if is_sqlite:
                rows = conn.execute(text("""
                    SELECT symbol, ex_date, numerator, denominator, provider
                    FROM stock_splits
                    WHERE symbol = :sym AND ex_date > :since
                    ORDER BY ex_date DESC
                """), {"sym": symbol.upper(), "since": since.isoformat()}).mappings().all()
            else:
                rows = conn.execute(text("""
                    SELECT symbol, ex_date, numerator, denominator, provider
                    FROM stock_splits
                    WHERE symbol = :sym AND ex_date > :since
                    ORDER BY ex_date DESC
                """), {"sym": symbol.upper(), "since": since}).mappings().all()
        else:
            rows = conn.execute(text("""
                SELECT symbol, ex_date, numerator, denominator, provider
                FROM stock_splits
                WHERE symbol = :sym
                ORDER BY ex_date DESC
            """), {"sym": symbol.upper()}).mappings().all()

    out: list[Split] = []
    for r in rows:
        ex = _coerce_date(r["ex_date"])
        if ex is None:
            continue
        out.append(Split(
            symbol=r["symbol"],
            ex_date=ex,
            numerator=int(r["numerator"]),
            denominator=int(r["denominator"]),
            provider=r.get("provider"),
        ))
    return out


# ── Price adjustment (pure) ─────────────────────────────────────────────────


def _cumulative_factor(splits: Iterable[Split]) -> float:
    """Multiply split factors. For NVDA's single 10:1 split → 10.0.
    AAPL (pre-2020) has had two forward splits (7:1 in 2014 +
    4:1 in 2020) → cumulative 28.0 for a lot opened before 2014."""
    factor = 1.0
    for s in splits:
        factor *= s.factor
    return factor


def adjust_price_for_splits(
    symbol: str,
    raw_price: float,
    as_of_date: date | str | None,
    splits: list[Split] | None = None,
) -> tuple[float, list[Split]]:
    """Return `(adjusted_price, splits_applied)`.

    `raw_price` is the per-share price at `as_of_date`. Every split
    that happened strictly AFTER `as_of_date` divides the price by its
    factor. The returned `splits_applied` list is the subset used for
    the adjustment (empty when no applicable splits found).

    Contract guarantees:
      • `as_of_date=None` → returns `(raw_price, [])` unchanged. The
        caller MUST NOT assume "no splits apply"; use the Track D
        heuristic + user confirmation instead.
      • `raw_price <= 0` → returns `(raw_price, [])` unchanged
        (garbage in, garbage out — never divide by zero downstream).
      • Splits fetched from DB when `splits` arg omitted; passed-in
        list (optional) lets callers batch-load once per symbol.
    """
    if raw_price is None or raw_price <= 0:
        return (raw_price, [])
    as_of = _coerce_date(as_of_date)
    if as_of is None:
        return (raw_price, [])
    pool = splits if splits is not None else get_splits_for_symbol(symbol, since=as_of)
    applicable = [s for s in pool if s.ex_date > as_of]
    if not applicable:
        return (raw_price, [])
    factor = _cumulative_factor(applicable)
    if factor <= 0:
        return (raw_price, [])
    return (raw_price / factor, applicable)


# ── Heuristic: "does this avg_cost LOOK pre-split?" ─────────────────────────


def detect_likely_presplit(
    symbol: str,
    avg_cost: float,
    live_price: float,
    *,
    tolerance: float = 0.15,
    splits: list[Split] | None = None,
) -> list[Split] | None:
    """Heuristic for the Track D badge. Given an un-dated position,
    test whether `avg_cost / live_price` is close to a known cumulative
    split factor for `symbol` over the last 5 years. When yes, returns
    the list of splits that would produce that factor so the UI can
    say "NVDA had a 10:1 split on 2024-06-10 — click to adjust".

    Return values:
      • `None`  — no match; don't show the badge.
      • `[]`    — should not happen; defensive.
      • list of `Split` — one or more splits whose cumulative factor
        matches the observed avg_cost / live_price ratio within
        `tolerance` (default 15%). These are the candidates the user
        confirms or rejects via the opt-in modal.

    Intentionally conservative:
      • Only fires when at least one split exists for the symbol.
      • Only fires when `avg_cost / live_price >= 1.5` (smaller ratios
        are probably real losses, not split artefacts).
      • Tolerance is fractional — `|observed_factor - split_factor| /
        split_factor <= tolerance`.
    """
    if avg_cost is None or live_price is None:
        return None
    if avg_cost <= 0 or live_price <= 0:
        return None
    ratio = avg_cost / live_price
    if ratio < 1.5:
        return None
    pool = splits if splits is not None else get_splits_for_symbol(symbol)
    if not pool:
        return None
    # Walk candidate cumulative factors, newest-first. Try the full set,
    # then progressively trim the oldest splits — so a user who bought
    # BETWEEN two splits still matches against the most-recent one.
    # Splits arrive most-recent first from get_splits_for_symbol.
    for window_size in range(len(pool), 0, -1):
        window = pool[:window_size]
        cumulative = _cumulative_factor(window)
        if cumulative <= 1.0:
            continue
        if abs(ratio - cumulative) / cumulative <= tolerance:
            return window
    return None


# ── Batch refresh driver ────────────────────────────────────────────────────


def run_splits_refresh(symbols: Iterable[str] | None = None) -> dict[str, int]:
    """Scheduler entry-point. When `symbols` is None, walks distinct
    tickers in `portfolio_positions` ∪ `portfolio_lots` ∪
    `coverage_universe` and refreshes splits for each. Returns a
    `{symbol: rows_written}` dict for logging."""
    from ..db import get_engine

    out: dict[str, int] = {}
    if symbols is None:
        eng = get_engine()
        with eng.connect() as conn:
            # Three-way union — any ticker the app knows about.
            rows = conn.execute(text("""
                SELECT DISTINCT symbol FROM portfolio_positions
                WHERE symbol IS NOT NULL
                UNION
                SELECT DISTINCT symbol FROM portfolio_lots
                WHERE symbol IS NOT NULL
                UNION
                SELECT DISTINCT symbol FROM coverage_universe
                WHERE symbol IS NOT NULL
            """)).all()
        symbols = [r[0] for r in rows if r[0]]
    for sym in symbols:
        try:
            out[sym] = fetch_and_persist_splits(sym)
        except Exception as e:
            log.warning("splits_engine: fetch failed for %s: %s", sym, e)
            out[sym] = 0
    log.info("splits_engine: refresh processed %d symbols", len(out))
    return out
