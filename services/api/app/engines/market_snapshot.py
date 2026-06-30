"""market_snapshot — a calm, analytical broad-market read for the Today surface.

Composes already-computed market-wide signals into one compact dict: regime,
trend breadth, sector rotation (leading/lagging), the index move (SPY/QQQ),
a VIX risk band, a few notable large-cap daily moves, and a deterministic
one-line headline. The market part is identical for every user, so it is cached
market-wide (NOT per-user). The per-user "positioning" line (held sectors vs
today's leaders/laggards — the "am I missing anything" read) is computed cheaply
outside the cache.

Deterministic — no LLM call, so it always renders even when the Analyst's Note
is off. Reuses macro_regime / market_breadth / macro_panel / market_price_daily.
Engine contract: returns a dict, never raises.

Honesty: breadth + rotation are a TREND read across the ~500 most liquid US
names (12-month momentum), not an intraday advance/decline line; notable moves
are drawn from the major names Dawo tracks daily, not the whole market — never a
gainers leaderboard.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import date, datetime, timezone, timedelta

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MARKET_SNAPSHOT_ENABLED = os.getenv("MARKET_SNAPSHOT_ENABLED", "1").lower() in ("1", "true", "yes")
MARKET_SNAPSHOT_CACHE_TTL = int(os.getenv("MARKET_SNAPSHOT_CACHE_TTL", "900"))  # 15 min
_NOTABLE_RAW_N = int(os.getenv("MARKET_SNAPSHOT_NOTABLE_RAW", "14"))

# Indices / benchmarks to show as the "index snapshot" + exclude from movers.
_INDEX_SYMBOLS = ["SPY", "QQQ"]
_NON_MOVER_SYMBOLS = {"SPY", "QQQ", "DIA", "IWM", "VTI", "VOO"}

# Market-wide cache: {region: (market_dict, ts)}. The market read is identical
# for all users; one assembly serves everyone for the TTL window.
_cache: dict[str, tuple[dict, float]] = {}


# ---------------------------------------------------------------------------
# Deterministic helpers
# ---------------------------------------------------------------------------

def _index_move(conn, sym: str) -> dict | None:
    """Latest daily % change for a symbol (probe-and-omit). Returns None when
    fewer than 2 closes are on file."""
    try:
        rows = conn.execute(text(
            "SELECT close FROM market_price_daily WHERE symbol = :s ORDER BY ts DESC LIMIT 2"
        ), {"s": sym}).fetchall()
        if len(rows) >= 2 and rows[1][0]:
            today, prev = float(rows[0][0]), float(rows[1][0])
            if prev:
                return {"symbol": sym, "change_pct": round((today - prev) / prev * 100, 2)}
    except Exception:
        pass
    return None


def _vix_band(v: float | None) -> tuple[float | None, str | None]:
    if v is None:
        return None, None
    band = "calm" if v < 16 else ("elevated" if v <= 25 else "stressed")
    return round(float(v), 1), band


def _notable_moves_raw(conn) -> list[dict]:
    """Top absolute daily movers among the tracked US names — a single windowed
    query, deduped to one row per symbol, with plausibility guards. Excludes
    indices. Sectors attached in a second lookup. Returns up to _NOTABLE_RAW_N."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    try:
        rows = conn.execute(text(
            """
            WITH ranked AS (
              SELECT symbol, close, ts,
                     ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY ts DESC) rn
              FROM market_price_daily
              WHERE ts >= :cutoff AND (region = 'us' OR region IS NULL)
            )
            SELECT t.symbol, t.close AS today_close, y.close AS prev_close
            FROM ranked t JOIN ranked y ON t.symbol = y.symbol AND y.rn = 2
            WHERE t.rn = 1
            """
        ), {"cutoff": cutoff}).fetchall()
    except Exception as e:
        log.warning("market_snapshot: notable-moves query failed: %s", e)
        return []

    moves: list[dict] = []
    for r in rows:
        sym = str(r[0]).upper()
        if sym in _NON_MOVER_SYMBOLS:
            continue
        try:
            today, prev = float(r[1]), float(r[2])
        except Exception:
            continue
        if not prev or prev < 1:  # drop penny noise / bad rows
            continue
        pct = (today - prev) / prev * 100
        if abs(pct) < 0.5 or abs(pct) > 40:  # ignore non-moves + likely data errors
            continue
        moves.append({"symbol": sym, "change_pct": round(pct, 2)})

    moves.sort(key=lambda m: abs(m["change_pct"]), reverse=True)
    moves = moves[:_NOTABLE_RAW_N]
    # Attach sectors for the shortlist in one query.
    if moves:
        syms = [m["symbol"] for m in moves]
        try:
            ph = ", ".join(f":s{i}" for i in range(len(syms)))
            params = {f"s{i}": s for i, s in enumerate(syms)}
            secrows = conn.execute(text(
                f"SELECT symbol, sector FROM company_profiles WHERE symbol IN ({ph})"
            ), params).fetchall()
            secmap = {str(r[0]).upper(): r[1] for r in secrows}
            for m in moves:
                m["sector"] = secmap.get(m["symbol"])
        except Exception:
            pass
    return moves


def _headline(regime: dict | None, breadth: dict | None, rotation: dict | None,
              vix_band: str | None) -> str:
    """A deterministic strategist one-liner from the assembled facts."""
    bits: list[str] = []
    # Cycle / regime
    if regime and regime.get("regime"):
        bits.append(str(regime["regime"]).replace("_", " ").strip().capitalize())
    # Breadth tone
    if breadth and breadth.get("available") and breadth.get("pct_positive_mom_12m") is not None:
        p = breadth["pct_positive_mom_12m"]
        bits.append("broad uptrend" if p >= 60 else ("narrow/weak" if p < 40 else "mixed breadth"))
    # Rotation
    if rotation and rotation.get("available"):
        lead = ", ".join((rotation.get("leading") or [])[:2])
        lag = ", ".join((rotation.get("lagging") or [])[:1])
        rot = ""
        if lead:
            rot = f"{lead} leading"
        if lag:
            rot = (rot + f", {lag} lagging") if rot else f"{lag} lagging"
        if rot:
            bits.append(rot)
    if vix_band:
        bits.append(f"VIX {vix_band}")
    return " · ".join(bits) if bits else "Markets are quiet today."


# ---------------------------------------------------------------------------
# Market part (cached, market-wide)
# ---------------------------------------------------------------------------

def _build_market_part(region: str) -> dict:
    """Assemble the market-wide read (no per-user data). Never raises."""
    regime = breadth = rotation = None
    index: dict[str, dict] = {}
    vix_val = vix_band = None
    notable_raw: list[dict] = []
    try:
        from .macro_regime import get_latest_regime
        from .market_breadth import compute_breadth, compute_sector_rotation
        from .macro_panel import get_signal
        eng = get_engine()
        with eng.connect() as conn:
            try:
                regime = get_latest_regime(conn)
            except Exception:
                pass
            try:
                breadth = compute_breadth(conn)
            except Exception:
                pass
            try:
                rotation = compute_sector_rotation(conn)
            except Exception:
                pass
            for sym in _INDEX_SYMBOLS:
                mv = _index_move(conn, sym)
                if mv:
                    index[sym] = {"change_pct": mv["change_pct"]}
            try:
                vix_val, vix_band = _vix_band(get_signal("vixcls", conn))
            except Exception:
                pass
            notable_raw = _notable_moves_raw(conn)
    except Exception as e:
        log.warning("market_snapshot: market-part assembly failed: %s", e)

    have = bool(
        (regime) or (breadth and breadth.get("available"))
        or (rotation and rotation.get("available")) or index or notable_raw
    )
    if not have:
        return {"available": False}

    return {
        "available": True,
        "as_of": (rotation or breadth or {}).get("as_of") or date.today().isoformat(),
        "index": index,
        "regime": ({
            "regime": regime.get("regime"),
            "recession_prob": regime.get("recession_prob"),
            "rate_trend": regime.get("rate_trend"),
        } if regime else None),
        "vix": ({"value": vix_val, "band": vix_band} if vix_band else None),
        "breadth": ({
            "pct_positive_mom_12m": breadth.get("pct_positive_mom_12m"),
            "read": breadth.get("read"),
        } if breadth and breadth.get("available") else None),
        "rotation": ({
            "leading": rotation.get("leading") or [],
            "lagging": rotation.get("lagging") or [],
        } if rotation and rotation.get("available") else None),
        "headline": _headline(
            regime, breadth, rotation, vix_band,
        ),
        "note": ("Trend read across the ~500 most liquid US names + the major "
                 "names Dawo tracks daily — not an intraday gainers list."),
        "_notable_raw": notable_raw,
    }


def _get_market_part(region: str) -> dict:
    entry = _cache.get(region)
    if entry is not None:
        part, ts = entry
        if time.time() - ts <= MARKET_SNAPSHOT_CACHE_TTL:
            return part
    part = _build_market_part(region)
    if part.get("available"):
        _cache[region] = (part, time.time())
    return part


# ---------------------------------------------------------------------------
# Per-user positioning
# ---------------------------------------------------------------------------

def _held_sectors(conn, held_symbols: list[str]) -> set[str]:
    if not held_symbols:
        return set()
    try:
        ph = ", ".join(f":s{i}" for i in range(len(held_symbols)))
        params = {f"s{i}": s.upper() for i, s in enumerate(held_symbols)}
        rows = conn.execute(text(
            f"SELECT DISTINCT sector FROM company_profiles "
            f"WHERE UPPER(symbol) IN ({ph}) AND sector IS NOT NULL"
        ), params).fetchall()
        return {str(r[0]) for r in rows if r[0]}
    except Exception:
        return set()


def _positioning_line(conn, held_symbols: list[str], rotation: dict | None) -> str | None:
    """One personalized 'how your portfolio sits vs the market' line. Priority:
    a held sector in today's laggards or leaders, or a market leader you don't
    own. Falls back to naming your largest held sector so this line — the email's
    single most differentiated sentence — is never empty when you hold names."""
    held = _held_sectors(conn, held_symbols)
    leading = (rotation or {}).get("leading") or []
    lagging = (rotation or {}).get("lagging") or []
    # A leader you don't own (the clearer "missing" signal) takes priority.
    for sec in leading:
        if sec and sec not in held:
            return f"You don't hold {sec} — today's market leader."
    for sec in lagging:
        if sec and sec in held:
            return f"Your {sec} exposure sits in today's market laggards."
    # A held sector that's leading (positive framing).
    for sec in leading:
        if sec and sec in held:
            return f"Your {sec} exposure is among today's market leaders."
    # Deterministic fallback: name the largest held sector so every send carries
    # at least one portfolio-contextual observation.
    top = _largest_held_sector(conn, held_symbols)
    if top:
        return f"Your largest exposure is {top[0]} ({top[1]} holding{'s' if top[1] != 1 else ''})."
    return None


def _largest_held_sector(conn, held_symbols: list[str]) -> tuple[str, int] | None:
    """(sector, holding_count) for the user's most-represented sector, or None."""
    if not held_symbols:
        return None
    try:
        ph = ", ".join(f":s{i}" for i in range(len(held_symbols)))
        params = {f"s{i}": s.upper() for i, s in enumerate(held_symbols)}
        rows = conn.execute(text(
            f"SELECT sector, COUNT(DISTINCT symbol) AS n FROM company_profiles "
            f"WHERE UPPER(symbol) IN ({ph}) AND sector IS NOT NULL "
            f"GROUP BY sector ORDER BY n DESC"
        ), params).fetchall()
        if rows and rows[0][0]:
            return (str(rows[0][0]), int(rows[0][1]))
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def build_market_snapshot(conn=None, held_symbols: list[str] | None = None,
                          region: str = "us") -> dict:
    """The broad-market read for Today. Market part is cached market-wide; the
    notable-moves exclusion + positioning line are applied per-user. Never raises.
    """
    if not MARKET_SNAPSHOT_ENABLED:
        return {"available": False, "reason": "feature_disabled"}
    try:
        market = _get_market_part(region)
        if not market.get("available"):
            return market
        snap = {k: v for k, v in market.items() if k != "_notable_raw"}
        held = {str(s).upper() for s in (held_symbols or [])}
        raw = market.get("_notable_raw") or []
        snap["notable_moves"] = [m for m in raw if m["symbol"] not in held][:5]
        if held_symbols:
            try:
                owns_conn = conn is None
                _conn = conn or get_engine().connect()
                try:
                    pos = _positioning_line(_conn, held_symbols, market.get("rotation"))
                finally:
                    if owns_conn:
                        _conn.close()
                if pos:
                    snap["positioning"] = pos
            except Exception:
                pass
        return snap
    except Exception as e:
        log.warning("build_market_snapshot failed: %s", e)
        return {"available": False, "error": str(e)}
