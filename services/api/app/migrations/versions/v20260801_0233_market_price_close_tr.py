# app/migrations/versions/v20260801_0233_market_price_close_tr.py
"""Add `close_tr` (TOTAL-RETURN close) to market_price_daily.

WHY. `market_price_daily.close` is SPLIT-adjusted only — it is not a total return. Every
cross-asset/macro pod builds BOTH its signal and its realized return from that column, so every one
of them is dividend-blind. Measured against dividend-adjusted closes:

    TLT  price CAGR 0.11%  vs  true TR 3.55%   -> 3.44%/yr missing
    HYG           -1.41%          4.90%        -> 6.31%/yr missing
    LQD            0.21%          4.54%        -> 4.33%/yr
    IEF            0.55%          3.54%        -> 2.99%/yr
    VNQ            3.18%          7.75%        -> 4.57%/yr
    GLD           10.30%         10.37%        -> ~0  (the control: GLD pays no dividend)

GLD coming out at ~0 is what makes this a measurement fact rather than an inference.

The consequence is not a level shift, it is a SIGN error. Eight of `trend_pod`'s fourteen sleeve
members are income instruments whose PRICE drifts flat-to-down while total return rises, so a
trend-follower reading price-only takes the wrong side of more than half its book. Corrected, that
pod goes 0.014 -> 0.377 and its recorded de-admission rationale ("superseded, ~16x the sleeve
Sharpe") inverts.

`credit_carry` is the starkest case: it is named credit CARRY and the coupon is precisely what was
being dropped.

DESIGN NOTES
  * NEW COLUMN, not a redefinition of `close`. The product also reads this table; `close` keeps its
    meaning and nothing that reads it changes behaviour. Nullable, no default — an un-backfilled row
    reads NULL, and a NULL must be treated as "unknown", never coerced to `close`. Silently falling
    back to `close` would reintroduce exactly the bug this column exists to fix, without the tell.
  * NAMED `close_tr`, not `close_adj`. "Adjusted" is the ambiguity that caused this: `close` IS
    adjusted (for splits) and was assumed to be adjusted for dividends too. `_tr` states the
    semantics.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE market_price_daily ADD COLUMN close_tr DOUBLE PRECISION")
    # Partial index: only backfilled rows are ever queried by the TR path, and on Postgres this
    # keeps the index small while the backfill is incomplete.
    if conn.engine.dialect.name == "sqlite":
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_mpd_close_tr ON market_price_daily(symbol, ts)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_mpd_close_tr ON market_price_daily(symbol, ts) "
                    "WHERE close_tr IS NOT NULL")
