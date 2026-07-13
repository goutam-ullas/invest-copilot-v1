# app/evals/rank_ic_iterate.py
"""Cheap contract-iteration harness for the v3 ANALYST CONTRACT.

HARNESS-ONLY. Zero production-engine changes. Iterating the analyst contract
(prompt/knobs) through the full E1.1 rank-IC screen costs ~$100 because it
re-runs the whole pipeline (pack build, inversion, spine, both analyst families,
aggregation, MC kernel) on every iteration. But ~90% of that work is
contract-INDEPENDENT and gets re-paid for nothing.

This module splits the work so each contract iteration costs ~$5:

  collect (paid once per contract variant)
    - cache the contract-INDEPENDENT context per (name, anchor) ONCE
      (inversion + spine growth prior + spot + realized 365d) → xe_iter_context
    - run the analyst for THIS contract; cache its raw output keyed by
      contract_hash → xe_iter_analyst

  score (FREE, no LLM, no kernel)
    - read cached analyst outputs → a KERNEL-FREE directional proxy rank-IC
      (Spearman of the analyst's net directional signal vs realized 365d)

The proxy is a NECESSARY-CONDITION filter: if the analyst's raw directional
signal has ~0 rank-IC, the full MC pipeline will not rescue it → kill the bad
contract for pennies. Survivors get CONFIRMED later with the existing
full-kernel rank_ic_probe.py.

Reuses (never reimplements): the analyst pod prompt/contract from
analyst_seat_v3, the blind pack + claims + inversion + spine from the engine,
the realized-365d helper from pit_backtest, and the Spearman helper from
rank_ic_probe.

Never raises out of the public entry points.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

REGION_DEFAULT = "us"

# ---------------------------------------------------------------------------
# Contract variant → canonical hash
# ---------------------------------------------------------------------------

# Knob defaults mirror the current analyst_seat_v3 rung-(i) behavior, except
# n_analysts defaults to 1 (cheaper than the pod's 2) for iteration.
_DEFAULT_KNOBS: dict[str, Any] = {
    "model": None,          # None → resolve _a1_model()/_a2_model() at collect time
    "family": "anthropic",  # "anthropic" | "openai"
    "n_analysts": 1,
    "use_inversion_ctx": True,
    "use_peer_context": False,
    "peer_k": 3,
    "output_mode": "notches",   # "notches" | "mispricing_scalar"
    "extra_instruction": None,
}

# Named preset contracts so the user can `collect --contract=peers` directly.
PRESETS: dict[str, dict[str, Any]] = {
    "baseline": {},
    "peers": {"use_peer_context": True},
    "scalar": {"output_mode": "mispricing_scalar"},
    "peers+scalar": {"use_peer_context": True, "output_mode": "mispricing_scalar"},
}

# The current production persona-notch-seat layer (forecast_seats.py) is NOT a
# knob-varied contract — it's THE live behavior, verbatim. It is cached in the
# SAME xe_iter_analyst table (so kernel_confirm reads it identically to any
# other contract) under this FIXED, well-known hash instead of going through
# contract_hash()/PRESETS. A row's seat_output_json under this hash holds the
# FULL {"seats": [...]} blob from forecast_seats.run_seats_for_symbol
# (multiple seats), not a single seat dict like every other contract stores —
# kernel_confirm's composer must special-case this hash to splice the whole
# list in rather than appending one seat.
NOTCH_LAYER_CONTRACT_HASH = "notch_layer_v1_" + hashlib.sha256(
    b"forecast_seats.run_seats_for_symbol:v1").hexdigest()[:32]

ANALYST_POD_CONTRACT_HASH = "analyst_pod_v3_" + hashlib.sha256(
    b"analyst_seat_v3.run_analyst_pod:v1").hexdigest()[:32]

ANALYST_POD_SUBSTRATE_CONTRACT_HASH = "analyst_pod_substrate_v3_" + hashlib.sha256(
    b"analyst_seat_v3.run_analyst_pod:v1+shared_substrate:v1").hexdigest()[:32]

ANALYST_POD_SUBSTRATE_SPOT_CONTRACT_HASH = (
    "analyst_pod_substrate_spot_v3_" + hashlib.sha256(
        b"analyst_seat_v3.run_analyst_pod:v1+shared_substrate:v1+spot_aware:v1"
    ).hexdigest()[:32]
)


def normalize_contract(contract: dict | None) -> dict:
    """Fill defaults + coerce types so equivalent contracts hash identically."""
    c = dict(_DEFAULT_KNOBS)
    if isinstance(contract, dict):
        for k, v in contract.items():
            if k in c:
                c[k] = v
    c["family"] = str(c["family"]).lower().strip() or "anthropic"
    c["n_analysts"] = max(1, int(c["n_analysts"]))
    c["use_inversion_ctx"] = bool(c["use_inversion_ctx"])
    c["use_peer_context"] = bool(c["use_peer_context"])
    c["peer_k"] = max(0, int(c["peer_k"]))
    if c["output_mode"] not in ("notches", "mispricing_scalar"):
        c["output_mode"] = "notches"
    if c["extra_instruction"] is not None:
        c["extra_instruction"] = str(c["extra_instruction"])
    if c["model"] is not None:
        c["model"] = str(c["model"])
    return c


def contract_hash(contract: dict | None) -> str:
    """Stable sha256 over the canonical (defaults-filled, sorted) contract."""
    c = normalize_contract(contract)
    canon = json.dumps(c, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def resolve_contract(spec: str | dict | None) -> dict:
    """Accept a preset name, a JSON string, or a dict → normalized contract."""
    if spec is None:
        return normalize_contract(None)
    if isinstance(spec, dict):
        return normalize_contract(spec)
    s = str(spec).strip()
    if s in PRESETS:
        return normalize_contract(PRESETS[s])
    try:
        return normalize_contract(json.loads(s))
    except Exception:
        log.warning("resolve_contract: %r is neither a preset nor valid JSON — "
                    "using baseline", s)
        return normalize_contract(None)


# ---------------------------------------------------------------------------
# Cache tables (no migration — CREATE TABLE IF NOT EXISTS, dialect-guarded)
# ---------------------------------------------------------------------------

def _safe(conn, sql: str) -> None:
    """Best-effort DDL (e.g. ADD COLUMN on an already-existing table). Never
    raises; swallows 'column already exists'-class errors identically on
    SQLite + Postgres."""
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def _rollback_quietly(conn) -> None:
    """Clear a failed transaction state without masking the original error."""
    try:
        conn.rollback()
    except Exception:
        pass


def ensure_cache_tables(conn) -> None:
    """Create the two harness cache tables if absent. SQLite + Postgres
    portable. Best-effort DDL; never raises."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    try:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS xe_iter_context (
              symbol            TEXT NOT NULL,
              region            TEXT NOT NULL DEFAULT 'us',
              anchor            TEXT NOT NULL,
              spot              REAL,
              realized_365d     REAL,
              realized_180d     REAL,
              inversion_json    {json_type},
              pack_hash         TEXT,
              prior_growth_json {json_type},
              built_at          {ts_type},
              PRIMARY KEY (symbol, region, anchor)
            )
        """))
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS xe_iter_analyst (
              symbol           TEXT NOT NULL,
              region           TEXT NOT NULL DEFAULT 'us',
              anchor           TEXT NOT NULL,
              contract_hash    TEXT NOT NULL,
              seat_output_json {json_type},
              proxy_scalar     REAL,
              collected_at     {ts_type},
              PRIMARY KEY (symbol, region, anchor, contract_hash)
            )
        """))
        conn.commit()
    except Exception as e:
        log.warning("ensure_cache_tables failed: %s", e)
    # Additive column for tables that already existed before realized_180d was
    # introduced (CREATE TABLE IF NOT EXISTS above won't add it to an existing
    # table) — dialect-guarded, savepoint-wrapped, never raises.
    _safe(conn, "ALTER TABLE xe_iter_context ADD COLUMN realized_180d REAL")
    try:
        conn.commit()
    except Exception:
        pass


def _json_load(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Proxy scalar — kernel-free per-name directional signal
# ---------------------------------------------------------------------------

def _proxy_scalar(seat_output: dict, output_mode: str) -> float | None:
    """Kernel-free directional signal. Higher = more undervalued = higher
    expected forward return.

      notches           → SUM of delta_sigma across drivers (net over/under
                          valuation authored by the analyst).
      mispricing_scalar → the `mispricing` int in [-5, 5] (+ = undervalued).

    Returns None on an abstained/empty seat."""
    if not isinstance(seat_output, dict):
        return None
    if seat_output.get("abstained"):
        return None
    if output_mode == "mispricing_scalar":
        m = seat_output.get("mispricing")
        if m is None:
            return None
        try:
            return float(m)
        except (TypeError, ValueError):
            return None
    # notches mode
    notches = seat_output.get("notches")
    if not isinstance(notches, list):
        return None
    total = 0.0
    seen = False
    for n in notches:
        if not isinstance(n, dict):
            continue
        d = n.get("delta_sigma")
        try:
            total += float(d)
            seen = True
        except (TypeError, ValueError):
            continue
    return total if seen else 0.0


# ---------------------------------------------------------------------------
# The mispricing_scalar variant schema (inline — price-blind)
# ---------------------------------------------------------------------------

_MISPRICING_SCHEMA = {
    "mispricing": ("a SINGLE INTEGER in [-5, 5] scoring how the company's "
                   "FUNDAMENTALS compare to what the market's implied "
                   "fundamentals demand: NEGATIVE = the implied fundamentals are "
                   "too optimistic (company looks OVERVALUED vs its fundamentals), "
                   "POSITIVE = the implied fundamentals are too pessimistic "
                   "(company looks UNDERVALUED). 0 = fairly reflected. This is a "
                   "RELATIVE fundamental judgment, NOT a price, target, or dollar "
                   "figure."),
    "rationale": ("<= 3 sentences grounded in the cited evidence claims, "
                  "explaining the mispricing score. NO price/dollar/target."),
}


# ---------------------------------------------------------------------------
# Peer-context block — the key rank lever (ranking is relative)
# ---------------------------------------------------------------------------

def _peer_context_block(sym: str, anchor: str, region: str,
                        peer_k: int, ctx_by_cell: dict) -> str:
    """Render peer_k OTHER same-anchor names' implied per-driver percentiles as a
    compact 'peers for relative context' block. Percentiles only — NO price
    token. Deterministic peer selection (sorted symbol order, nearest by sector
    when available). Returns '' when no usable peers.

    `ctx_by_cell` maps (symbol, anchor) → the stored context dict (with an
    'inversion' sub-dict). Only invertible peers with per-driver percentiles are
    used."""
    if peer_k <= 0:
        return ""
    from .analyst_seat_v3 import _p  # reuse the pXX renderer

    my = ctx_by_cell.get((sym, anchor)) or {}
    my_sector = ((my.get("inversion") or {}).get("sector")
                 or (my.get("inversion") or {}).get("interpretation") and None)

    cands: list[tuple] = []
    for (psym, panchor), pctx in ctx_by_cell.items():
        if panchor != anchor or psym == sym:
            continue
        inv = pctx.get("inversion") or {}
        pdp = inv.get("per_driver_percentiles") or {}
        if not inv.get("invertible") or not pdp:
            continue
        # sector-nearness key: same sector sorts first (0), else 1
        same_sector = 0 if (my_sector and inv.get("sector") == my_sector) else 1
        cands.append((same_sector, psym, pdp))
    if not cands:
        return ""
    cands.sort(key=lambda t: (t[0], t[1]))  # deterministic

    lines = ["PEERS FOR RELATIVE CONTEXT (same-anchor names' market-implied "
             "cohort percentiles by driver — no prices; use them to place THIS "
             "name RELATIVE to its peers):"]
    for _ss, psym, pdp in cands[:peer_k]:
        parts = [f"{k}={_p(v)}" for k, v in pdp.items()]
        lines.append(f"  {psym}: " + ", ".join(parts))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The variant analyst runner
# ---------------------------------------------------------------------------

def _resolve_model(contract: dict):
    """Resolve the model id + provider callable from the contract knobs."""
    from . import analyst_seat_v3 as a3
    family = contract["family"]
    model = contract["model"]
    if family == "openai":
        model = model or a3._a2_model()
        provider = "openai"
    else:
        model = model or a3._a1_model()
        provider = "anthropic"
    return provider, model


def _run_variant_analyst(context: dict, contract: dict, claims: list[dict],
                         claims_by_id: dict, pack: dict,
                         *, peer_block: str = "",
                         llm_stub=None) -> dict:
    """Assemble the prompt from the knobs, call the LLM, return the raw
    structured output (price-blind). Base contract = analyst_seat_v3._ANALYST_CONTRACT;
    + inversion ctx if on; + peer block if on; + extra_instruction; swaps the
    schema for mispricing_scalar mode. Never raises.

    `llm_stub(system, user, schema, model)` overrides the network call (dry-run
    / tests)."""
    from . import analyst_seat_v3 as a3
    from ..engines.expectations import forecast_seats as fs

    provider, model = _resolve_model(contract)
    system = a3._ANALYST_CONTRACT
    if contract.get("extra_instruction"):
        system = system + "\n\n" + str(contract["extra_instruction"])

    parts = [fs._pack_context_str(pack, claims)]
    if contract["use_inversion_ctx"]:
        parts.append(a3._inversion_context_str(context.get("inversion") or {}))
    if contract["use_peer_context"] and peer_block:
        parts.append(peer_block)

    if contract["output_mode"] == "mispricing_scalar":
        schema = _MISPRICING_SCHEMA
        parts.append(
            "Author your view as ONE mispricing integer in [-5, 5] "
            "(- = overvalued vs its fundamentals, + = undervalued) plus a "
            "rationale. Return ONLY the structured fields. Emit no price, "
            "target, or valuation number anywhere.")
    else:
        schema = fs._SEAT_SCHEMA
        parts.append(
            "Author your assumption set. Return ONLY the structured fields — "
            "notches (each citing claim_ids), p_exceed, fundamental_path, "
            "falsifiers. Emit no price, target, or valuation number anywhere.")

    user = "\n\n".join(p for p in parts if p)

    # Price-blindness assertion on the assembled prompt (peers are percentiles
    # only). The inversion block is already defensively scrubbed upstream.
    if contract["use_peer_context"] and peer_block:
        assert not a3._PRICE_TOKEN_RE.search(peer_block), \
            "peer block leaked a price token"

    try:
        if llm_stub is not None:
            raw = llm_stub(system, user, schema, model)
        elif provider == "anthropic":
            from ..integrations.openai_llm import _call_claude
            raw = _call_claude(system, user, schema, model)
        else:
            from ..integrations.openai_llm import _call_openai
            raw = _call_openai(system, user, schema, model)
    except Exception as e:
        log.warning("_run_variant_analyst(%s) LLM call failed: %s",
                    context.get("symbol"), e)
        return {"abstained": True, "abstain_reason": "llm_unavailable"}

    if not isinstance(raw, dict):
        return {"abstained": True, "abstain_reason": "no_structured_output"}

    # FIREWALL: strip any price-typed key before reading.
    clean, _stripped = fs._reject_price_fields(raw)
    # _reject_price_fields quarantines any non-standard (but non-price) key into
    # a "_extra" bucket — our mispricing_scalar fields live there. Read from the
    # top level first, then the bucket.
    extra = clean.get("_extra") or {}

    if contract["output_mode"] == "mispricing_scalar":
        m = clean.get("mispricing", extra.get("mispricing"))
        try:
            m = int(round(float(m)))
            m = max(-5, min(5, m))
        except (TypeError, ValueError):
            return {"abstained": True, "abstain_reason": "no_mispricing"}
        rationale = fs._sanitize_free_text(
            str(clean.get("rationale", extra.get("rationale")) or "")[:600],
            field="rationale")
        return {"mispricing": m, "rationale": rationale, "abstained": False}

    # notches mode → normalize + finalize like a real seat.
    out = fs._empty_seat_output("iter_analyst", "llm", model_id=model)
    out["notches"] = fs._normalize_notches(clean.get("notches"))
    out["p_exceed"] = fs._normalize_p_exceed(clean.get("p_exceed"))
    out["fundamental_path"] = fs._normalize_fundamental_path(
        clean.get("fundamental_path"))
    out["falsifiers"] = fs._normalize_falsifiers(clean.get("falsifiers"))
    if clean.get("abstained"):
        out["abstained"] = True
        out["abstain_reason"] = "seat_abstained"
    return fs._finalize_seat_output(out, claims_by_id)


# ---------------------------------------------------------------------------
# Context build (contract-independent) — cached once per (name, anchor)
# ---------------------------------------------------------------------------

def _read_context(conn, sym: str, region: str, anchor: str) -> dict | None:
    try:
        with conn.begin_nested():
            row = conn.execute(text("""
                SELECT symbol, region, anchor, spot, realized_365d, realized_180d,
                       inversion_json, pack_hash, prior_growth_json
                  FROM xe_iter_context
                 WHERE symbol = :s AND region = :r AND anchor = :a
            """), {"s": sym, "r": region, "a": anchor}).fetchone()
    except Exception as e:
        log.debug("_read_context(%s@%s) failed: %s", sym, anchor, e)
        _rollback_quietly(conn)
        return None
    if not row:
        return None
    m = row._mapping
    return {
        "symbol": m["symbol"], "region": m["region"], "anchor": m["anchor"],
        "spot": m["spot"], "realized_365d": m["realized_365d"],
        "realized_180d": m["realized_180d"] if "realized_180d" in m.keys() else None,
        "inversion": _json_load(m["inversion_json"]) or {},
        "pack_hash": m["pack_hash"],
        "prior_growth": _json_load(m["prior_growth_json"]) or {},
    }


def _cached_realized_from_features(conn, sym: str, region: str,
                                   anchor: str, *, horizon: int = 365
                                   ) -> float | None:
    """Prefer realized_{horizon}d from the already-populated
    xe_backtest_features cache (fast). Returns None when absent (including
    when the cache table has no realized_180d column — pre-E1.1(c) rows)."""
    col = "realized_365d" if horizon == 365 else f"realized_{horizon}d"
    try:
        # savepoint: xe_backtest_features may lack this column (e.g.
        # realized_180d on pre-E1.1(c) rows) — on Postgres an UndefinedColumn
        # error poisons the whole enclosing transaction unless this leaf read
        # is wrapped in its own savepoint (the sqlite-tests-hide-postgres-bugs
        # class; SQLite silently tolerates what PG aborts on).
        with conn.begin_nested():
            row = conn.execute(text(f"""
                SELECT {col} FROM xe_backtest_features
                 WHERE symbol = :s AND anchor = :a AND region = :r
            """), {"s": sym, "a": anchor, "r": region}).fetchone()
    except Exception:
        _rollback_quietly(conn)
        return None
    if row and row._mapping.get(col) is not None:
        try:
            return float(row._mapping[col])
        except (TypeError, ValueError):
            return None
    return None


def build_context(conn, sym: str, region: str, anchor: str,
                  *, seed: int = 12345) -> dict | None:
    """Build the contract-INDEPENDENT per-cell context ONCE: inversion + spine
    growth prior + spot + realized 365d. Returns the context dict, or None when
    the cell is not invertible (mirrors the probe: skip, record nothing).
    Never raises."""
    from ..engines.expectations import prior_assembler, expectations_inversion

    # spine — for spot + growth prior (and to gate invertibility)
    try:
        dist = prior_assembler.build_distribution(
            sym, region, conn=conn, seed=seed, anchor_date=anchor,
            anchor_pit=True) or {}
    except Exception as e:
        log.debug("build_context(%s@%s) spine failed: %s", sym, anchor, e)
        return None
    if not dist.get("invertible"):
        return None
    spot = dist.get("spot")
    prior = (dist.get("prior") or {}).get("params") or {}
    prior_growth = {
        "growth_y1": prior.get("growth_y1") or {},
        "growth_2_5": prior.get("growth_2_5") or {},
    }

    # inversion — the analyst reference block
    try:
        inv = expectations_inversion.invert_expectations(
            sym, region, conn, anchor_date=anchor, persist=False) or {}
    except Exception as e:
        log.debug("build_context(%s@%s) inversion failed: %s", sym, anchor, e)
        inv = {}
    if inv.get("sector") is None:
        inv["sector"] = dist.get("sector")

    # realized 365d / 180d — prefer the feature cache, else compute via the
    # SAME helper run_engine_pit uses (_matured_ret) so realized matches the
    # probe exactly. FREE either way: a deterministic price-table read, no LLM.
    realized = _cached_realized_from_features(conn, sym, region, anchor,
                                              horizon=365)
    realized_180 = _cached_realized_from_features(conn, sym, region, anchor,
                                                  horizon=180)
    if (realized is None or realized_180 is None) and spot:
        try:
            from .pit_backtest import _matured_ret
            anchor_dt = datetime.fromisoformat(anchor).replace(
                tzinfo=timezone.utc)
            if realized is None:
                realized = _matured_ret(conn, sym, region, anchor_dt, spot, 365)
            if realized_180 is None:
                realized_180 = _matured_ret(conn, sym, region, anchor_dt, spot, 180)
        except Exception as e:
            log.debug("build_context(%s@%s) realized failed: %s", sym, anchor, e)

    return {
        "symbol": sym, "region": region, "anchor": anchor, "spot": spot,
        "realized_365d": realized, "realized_180d": realized_180,
        "inversion": inv, "pack_hash": None, "prior_growth": prior_growth,
    }


def _upsert_context(conn, ctx: dict) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    params = {
        "s": ctx["symbol"], "r": ctx["region"], "a": ctx["anchor"],
        "spot": ctx.get("spot"), "r365": ctx.get("realized_365d"),
        "r180": ctx.get("realized_180d"),
        "inv": json.dumps(ctx.get("inversion") or {}, default=str),
        "ph": ctx.get("pack_hash"),
        "pg": json.dumps(ctx.get("prior_growth") or {}, default=str),
        "ba": datetime.now(timezone.utc).isoformat(),
    }
    on = "ON CONFLICT(symbol, region, anchor)" if is_sqlite \
        else "ON CONFLICT (symbol, region, anchor)"
    upd = ("excluded" if is_sqlite else "EXCLUDED")
    try:
        with conn.begin_nested():
            conn.execute(text(f"""
                INSERT INTO xe_iter_context
                  (symbol, region, anchor, spot, realized_365d, realized_180d,
                   inversion_json, pack_hash, prior_growth_json, built_at)
                VALUES (:s, :r, :a, :spot, :r365, :r180, :inv, :ph, :pg, :ba)
                {on} DO UPDATE SET
                  spot={upd}.spot, realized_365d={upd}.realized_365d,
                  realized_180d={upd}.realized_180d,
                  inversion_json={upd}.inversion_json, pack_hash={upd}.pack_hash,
                  prior_growth_json={upd}.prior_growth_json, built_at={upd}.built_at
            """), params)
        conn.commit()
    except Exception as e:
        log.warning("_upsert_context(%s@%s) failed: %s",
                    ctx.get("symbol"), ctx.get("anchor"), e)
        _rollback_quietly(conn)


def backfill_realized_180d(region: str = REGION_DEFAULT, conn=None) -> dict:
    """One-time backfill: for every already-cached xe_iter_context row missing
    realized_180d, compute it via the feature cache or _matured_ret (same free
    deterministic price read build_context uses) and update in place. Never
    raises. Idempotent — rows that already have realized_180d are skipped."""
    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()
    stats = {"ok": True, "n_rows": 0, "n_backfilled": 0, "n_still_missing": 0}
    try:
        ensure_cache_tables(conn)
        rows = conn.execute(text("""
            SELECT symbol, region, anchor, spot FROM xe_iter_context
             WHERE region = :r AND realized_180d IS NULL
        """), {"r": region}).fetchall()
        stats["n_rows"] = len(rows)
        from .pit_backtest import _matured_ret
        for row in rows:
            m = row._mapping
            sym, anchor, spot = m["symbol"], m["anchor"], m["spot"]
            r180 = _cached_realized_from_features(conn, sym, region, anchor,
                                                  horizon=180)
            if r180 is None and spot:
                try:
                    anchor_dt = datetime.fromisoformat(anchor).replace(
                        tzinfo=timezone.utc)
                    r180 = _matured_ret(conn, sym, region, anchor_dt, spot, 180)
                except Exception as e:
                    log.debug("backfill_realized_180d(%s@%s) failed: %s",
                             sym, anchor, e)
            if r180 is None:
                stats["n_still_missing"] += 1
                continue
            try:
                with conn.begin_nested():
                    conn.execute(text("""
                        UPDATE xe_iter_context SET realized_180d = :r180
                         WHERE symbol = :s AND region = :r AND anchor = :a
                    """), {"r180": r180, "s": sym, "r": region, "a": anchor})
                conn.commit()
                stats["n_backfilled"] += 1
            except Exception as e:
                log.warning("backfill_realized_180d update(%s@%s) failed: %s",
                           sym, anchor, e)
                _rollback_quietly(conn)
        return stats
    except Exception as e:
        log.warning("backfill_realized_180d failed: %s", e)
        return {**stats, "ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _upsert_analyst(conn, sym: str, region: str, anchor: str, chash: str,
                    seat_output: dict, proxy: float | None) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    params = {
        "s": sym, "r": region, "a": anchor, "h": chash,
        "so": json.dumps(seat_output or {}, default=str),
        "px": proxy, "ca": datetime.now(timezone.utc).isoformat(),
    }
    on = "ON CONFLICT(symbol, region, anchor, contract_hash)" if is_sqlite \
        else "ON CONFLICT (symbol, region, anchor, contract_hash)"
    upd = ("excluded" if is_sqlite else "EXCLUDED")
    try:
        with conn.begin_nested():
            conn.execute(text(f"""
                INSERT INTO xe_iter_analyst
                  (symbol, region, anchor, contract_hash, seat_output_json,
                   proxy_scalar, collected_at)
                VALUES (:s, :r, :a, :h, :so, :px, :ca)
                {on} DO UPDATE SET
                  seat_output_json={upd}.seat_output_json,
                  proxy_scalar={upd}.proxy_scalar, collected_at={upd}.collected_at
            """), params)
        conn.commit()
    except Exception as e:
        log.warning("_upsert_analyst(%s@%s) failed: %s", sym, anchor, e)
        _rollback_quietly(conn)


def _analyst_exists(conn, sym: str, region: str, anchor: str,
                    chash: str) -> bool:
    try:
        with conn.begin_nested():
            row = conn.execute(text("""
                SELECT seat_output_json FROM xe_iter_analyst
                 WHERE symbol=:s AND region=:r AND anchor=:a AND contract_hash=:h
            """), {"s": sym, "r": region, "a": anchor, "h": chash}).fetchone()
    except Exception as e:
        log.debug("_analyst_exists(%s@%s) failed: %s", sym, anchor, e)
        _rollback_quietly(conn)
        return False
    if row is None:
        return False
    payload = row._mapping.get("seat_output_json")
    if _contains_transient_failure(payload):
        return False
    return True


def _contains_transient_failure(payload: Any) -> bool:
    blob = json.dumps(payload, default=str).lower() if not isinstance(payload, str) \
        else payload.lower()
    return (
        "llm_unavailable" in blob
        or "rate_limit" in blob
        or "insufficient_quota" in blob
        or "low_credit" in blob
        or "low credit" in blob
        or "insufficient credit" in blob
        or "credit balance" in blob
        or "provider_error" in blob
    )


def _is_transient_analyst_failure(seat_output: dict | None) -> bool:
    """Provider/runtime failures must not be cached as completed cells.

    Deterministic abstentions (e.g. pack unavailable or no usable evidence)
    are stable enough to cache. A provider outage/credit/rate-limit failure is
    not: writing it would make the idempotent collector silently skip the cell
    forever on resume.
    """
    if not isinstance(seat_output, dict) or not seat_output.get("abstained"):
        return False
    return _contains_transient_failure(seat_output)


def _is_transient_notch_failure(seats_result: dict | None) -> bool:
    if not isinstance(seats_result, dict):
        return True
    if seats_result.get("ok") is False:
        return True
    return _contains_transient_failure(seats_result)


# ---------------------------------------------------------------------------
# collect
# ---------------------------------------------------------------------------

def collect(symbols: list[str], anchors: list[str], contract: dict | str | None,
            region: str = REGION_DEFAULT, conn=None, *,
            dry_run: bool = False, seed: int = 12345,
            verbose: bool = True) -> dict:
    """For each (sym, anchor): load-or-build xe_iter_context (once); skip cells
    already collected for this contract_hash (idempotent/resumable); run the
    variant analyst; compute proxy_scalar; upsert xe_iter_analyst.

    Non-invertible cells → skip (record nothing), like the probe. Never raises.

    `dry_run=True` stubs the LLM with a deterministic fake (zero network)."""
    contract = resolve_contract(contract)
    chash = contract_hash(contract)
    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()

    stub = _dry_run_stub if dry_run else None
    stats = {"ok": True, "contract_hash": chash, "n_cells": 0,
             "contexts_built": 0, "contexts_reused": 0,
             "analyst_collected": 0, "analyst_skipped": 0,
             "analyst_failed_transient": 0,
             "non_invertible": 0, "llm_calls": 0}
    try:
        ensure_cache_tables(conn)

        symbols = [s.strip().upper() for s in symbols if s and s.strip()]
        anchors = [a.strip() for a in anchors if a and a.strip()]
        cells = [(s, a) for a in anchors for s in symbols]
        stats["n_cells"] = len(cells)

        if verbose:
            _print_collect_estimate(symbols, anchors, contract, chash, dry_run)

        # First pass: build/read all contexts (needed so peer context has the
        # whole anchor cross-section available).
        ctx_by_cell: dict = {}
        for (sym, anchor) in cells:
            ctx = _read_context(conn, sym, region, anchor)
            if ctx is not None:
                stats["contexts_reused"] += 1
            else:
                ctx = build_context(conn, sym, region, anchor, seed=seed)
                if ctx is None:
                    stats["non_invertible"] += 1
                    continue
                _upsert_context(conn, ctx)
                stats["contexts_built"] += 1
            ctx_by_cell[(sym, anchor)] = ctx

        # Second pass: run the analyst per usable cell (resumable per contract).
        for (sym, anchor), ctx in ctx_by_cell.items():
            if _analyst_exists(conn, sym, region, anchor, chash):
                stats["analyst_skipped"] += 1
                continue
            # Rebuild pack + claims cheaply at collect time (they are contract
            # independent but not stored — cheap deterministic reads).
            seat_output = _collect_one_analyst(
                conn, sym, region, anchor, ctx, contract, ctx_by_cell,
                stub=stub)
            if stub is not None or seat_output is not None:
                stats["llm_calls"] += 1
            if _is_transient_analyst_failure(seat_output):
                stats["analyst_failed_transient"] += 1
                continue
            proxy = _proxy_scalar(seat_output or {}, contract["output_mode"])
            _upsert_analyst(conn, sym, region, anchor, chash,
                            seat_output or {}, proxy)
            stats["analyst_collected"] += 1

        return stats
    except Exception as e:
        log.warning("collect failed: %s", e)
        return {**stats, "ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _collect_one_analyst(conn, sym, region, anchor, ctx, contract,
                         ctx_by_cell, *, stub=None) -> dict | None:
    """Build pack + claims for this cell, then run the variant analyst. Returns
    the seat output dict (never raises)."""
    from ..engines.quant_briefing import build_pack
    from ..engines.expectations.claim_typer import type_claims

    try:
        pack = build_pack(sym, region, blind=True, as_of=anchor, conn=conn)
    except Exception as e:
        log.debug("_collect_one_analyst(%s@%s) pack failed: %s", sym, anchor, e)
        return {"abstained": True, "abstain_reason": "pack_failed"}
    if not pack.get("ok"):
        return {"abstained": True, "abstain_reason": "pack_failed"}

    claims: list[dict] = []
    claims_by_id: dict = {}
    try:
        ct = type_claims(sym, region, conn=conn)
        claims = ct.get("claims") or []
        claims_by_id = {c["claim_id"]: c for c in claims if c.get("claim_id")}
    except Exception as e:
        log.debug("_collect_one_analyst(%s@%s) claims failed: %s", sym, anchor, e)

    peer_block = ""
    if contract["use_peer_context"]:
        peer_block = _peer_context_block(
            sym, anchor, region, contract["peer_k"], ctx_by_cell)

    return _run_variant_analyst(
        ctx, contract, claims, claims_by_id, pack,
        peer_block=peer_block, llm_stub=stub)


def _dry_run_stub(system: str, user: str, schema: dict, model: str) -> dict:
    """Deterministic fake LLM output (zero network). Shape depends on the schema
    handed in (mispricing vs notches)."""
    h = int(hashlib.sha256(user.encode("utf-8")).hexdigest(), 16)
    if "mispricing" in schema:
        return {"mispricing": (h % 11) - 5, "rationale": "dry-run stub"}
    # notches: emit a deterministic small notch on growth_y1
    delta = ((h % 5) - 2)  # -2..2
    notches = []
    if delta != 0:
        notches = [{"driver": "growth_y1", "delta_sigma": delta,
                    "direction": "up" if delta > 0 else "down",
                    "cited_claim_ids": []}]
    return {"notches": notches, "p_exceed": {}, "fundamental_path": [],
            "falsifiers": []}


def _print_collect_estimate(symbols, anchors, contract, chash, dry_run) -> None:
    n = len(symbols) * len(anchors)
    per_call = 0.0 if dry_run else 0.02  # rough $/analyst-call estimate
    print(f"[collect] contract_hash={chash[:12]} preset-knobs="
          f"{json.dumps({k: v for k, v in contract.items() if v != _DEFAULT_KNOBS.get(k)})}")
    print(f"[collect] cells={n} (up to {n} analyst LLM calls; already-collected "
          f"cells are skipped). dry_run={dry_run}")
    if not dry_run:
        print(f"[collect] rough cost estimate: ~${n * per_call:.2f} "
              f"(one analyst call per uncollected, usable cell)")


# ---------------------------------------------------------------------------
# collect-notch — cache the CURRENT persona-notch-seat layer, wholesale
# ---------------------------------------------------------------------------

def _notch_layer_proxy_scalar(seats_result: dict) -> float:
    """Sum of delta_sigma across ALL non-abstained LLM seats' notches — the
    notch-layer analog of _proxy_scalar's single-seat sum, just pooled across
    the several seats forecast_seats.run_seats_for_symbol returns. Deterministic
    seats are excluded (seat_kind != 'llm') so the proxy reflects only the LLM
    layer being screened, matching the analyst-arm proxy's intent."""
    seats = (seats_result or {}).get("seats") or []
    total = 0.0
    for s in seats:
        if not isinstance(s, dict) or s.get("seat_kind") != "llm":
            continue
        if s.get("abstained"):
            continue
        for n in (s.get("notches") or []):
            if not isinstance(n, dict):
                continue
            try:
                total += float(n.get("delta_sigma"))
            except (TypeError, ValueError):
                continue
    return total


def collect_notch_layer(symbols: list[str], anchors: list[str],
                        region: str = REGION_DEFAULT, conn=None, *,
                        dry_run: bool = False, seed: int = 12345,
                        verbose: bool = True) -> dict:
    """Cache the FULL current persona-notch-seat layer
    (forecast_seats.run_seats_for_symbol(run_llm=True) — the 4 LLM persona
    seats already live in prod) as its own comparator arm for the E1.1 screen.

    Mirrors collect()'s structure (idempotent/resumable, --dry-run support,
    cost-estimate print) but is NOT a knob-varied contract: every cell is
    stored under the SAME fixed NOTCH_LAYER_CONTRACT_HASH, and the cached
    seat_output_json holds the WHOLE {"seats": [...]} blob (not one seat) —
    kernel_confirm's composer detects this via the fixed hash.

    This is a genuine paid collect (real LLM calls, 4 persona seats per cell)
    unless dry_run=True, which stubs run_seats_for_symbol so ZERO network calls
    are made. Never raises."""
    from ..engines.expectations import forecast_seats as fs

    chash = NOTCH_LAYER_CONTRACT_HASH
    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()

    stats = {"ok": True, "contract_hash": chash, "n_cells": 0,
             "contexts_built": 0, "contexts_reused": 0,
             "notch_collected": 0, "notch_skipped": 0,
             "notch_failed_transient": 0,
             "non_invertible": 0, "llm_calls": 0}
    try:
        ensure_cache_tables(conn)

        symbols = [s.strip().upper() for s in symbols if s and s.strip()]
        anchors = [a.strip() for a in anchors if a and a.strip()]
        cells = [(s, a) for a in anchors for s in symbols]
        stats["n_cells"] = len(cells)

        if verbose:
            n = len(cells)
            print(f"[collect-notch] contract_hash={chash[:12]} "
                  f"(fixed — current production persona-notch-seat layer)")
            print(f"[collect-notch] cells={n} (up to {n} run_seats_for_symbol "
                  f"calls, each = up to 4 LLM persona-seat calls; "
                  f"already-collected cells are skipped). dry_run={dry_run}")
            if not dry_run:
                print(f"[collect-notch] rough cost estimate: ~${n * 0.10:.2f} "
                      f"(~$0.10/name for the 4-seat notch layer)")

        # Reuse the SAME contract-independent context table collect() uses —
        # context (inversion/spot/realized) is correct regardless of which
        # analyst layer consumes it.
        for (sym, anchor) in cells:
            ctx = _read_context(conn, sym, region, anchor)
            if ctx is not None:
                stats["contexts_reused"] += 1
            else:
                ctx = build_context(conn, sym, region, anchor, seed=seed)
                if ctx is None:
                    stats["non_invertible"] += 1
                    continue
                _upsert_context(conn, ctx)
                stats["contexts_built"] += 1

            if _analyst_exists(conn, sym, region, anchor, chash):
                stats["notch_skipped"] += 1
                continue

            if dry_run:
                seats_result = {
                    "ok": True, "symbol": sym, "region": region,
                    "seats": [{
                        "seat_id": "dry_run_notch", "seat_kind": "llm",
                        "abstained": False, "notches": [],
                    }],
                    "n_seats": 1, "n_abstained": 0,
                }
            else:
                try:
                    seats_result = fs.run_seats_for_symbol(
                        sym, region, conn=conn, as_of=anchor, run_llm=True)
                    stats["llm_calls"] += 1
                except Exception as e:
                    log.warning("collect_notch_layer(%s@%s) failed: %s",
                               sym, anchor, e)
                    seats_result = {"ok": False, "seats": [],
                                    "error": str(e)}

            if not dry_run and _is_transient_notch_failure(seats_result):
                stats["notch_failed_transient"] += 1
                continue
            proxy = _notch_layer_proxy_scalar(seats_result)
            _upsert_analyst(conn, sym, region, anchor, chash,
                            seats_result or {}, proxy)
            stats["notch_collected"] += 1

        return stats
    except Exception as e:
        log.warning("collect_notch_layer failed: %s", e)
        return {**stats, "ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def collect_analyst_pod(symbols: list[str], anchors: list[str],
                        region: str = REGION_DEFAULT, conn=None, *,
                        dry_run: bool = False, seed: int = 12345,
                        verbose: bool = True,
                        use_shared_substrate: bool = False,
                        spot_aware: bool = False) -> dict:
    """Cache the V3 A1/A2 cross-family analyst pod as the Step-IIa comparator.

    Stores the whole run_analyst_pod result in xe_iter_analyst under a fixed
    hash, just like collect_notch_layer stores the production persona-notch
    layer. kernel_confirm can then splice the cached LLM seats onto fresh
    deterministic seats and compare pod-vs-spine-vs-notch with zero new LLM
    calls.
    """
    from . import analyst_seat_v3 as a3

    if spot_aware and not use_shared_substrate:
        log.warning("spot-aware analyst pod requested without shared substrate; "
                    "enabling shared substrate for the separate diagnostic hash")
        use_shared_substrate = True
    if spot_aware:
        chash = ANALYST_POD_SUBSTRATE_SPOT_CONTRACT_HASH
    else:
        chash = (ANALYST_POD_SUBSTRATE_CONTRACT_HASH
                 if use_shared_substrate else ANALYST_POD_CONTRACT_HASH)
    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()

    stats = {"ok": True, "contract_hash": chash, "n_cells": 0,
             "contexts_built": 0, "contexts_reused": 0,
             "pod_collected": 0, "pod_skipped": 0,
             "pod_failed_transient": 0,
             "non_invertible": 0, "llm_calls": 0}
    try:
        ensure_cache_tables(conn)

        symbols = [s.strip().upper() for s in symbols if s and s.strip()]
        anchors = [a.strip() for a in anchors if a and a.strip()]
        cells = [(s, a) for a in anchors for s in symbols]
        stats["n_cells"] = len(cells)

        if verbose:
            n = len(cells)
            print(f"[collect-pod] contract_hash={chash[:12]} "
                  f"(fixed — V3 A1/A2 cross-family analyst pod; "
                  f"shared_substrate={use_shared_substrate}; "
                  f"spot_aware={spot_aware})")
            print(f"[collect-pod] cells={n} (up to {n} run_analyst_pod calls; "
                  f"already-collected cells are skipped). dry_run={dry_run}")
            if not dry_run:
                print(f"[collect-pod] rough cost estimate: ~${n * 0.05:.2f} "
                      f"(2 analyst LLM seats per usable cell)")

        for (sym, anchor) in cells:
            ctx = _read_context(conn, sym, region, anchor)
            if ctx is not None:
                stats["contexts_reused"] += 1
            else:
                ctx = build_context(conn, sym, region, anchor, seed=seed)
                if ctx is None:
                    stats["non_invertible"] += 1
                    continue
                _upsert_context(conn, ctx)
                stats["contexts_built"] += 1

            if _analyst_exists(conn, sym, region, anchor, chash):
                stats["pod_skipped"] += 1
                continue

            if dry_run:
                stats["pod_collected"] += 1
                continue
            else:
                try:
                    pod_result = a3.run_analyst_pod(
                        sym, region, conn=conn, as_of=anchor, run_llm=True,
                        seed=seed,
                        use_shared_substrate=use_shared_substrate,
                        spot_aware=spot_aware,
                        spot=ctx.get("spot") if isinstance(ctx, dict) else None)
                    stats["llm_calls"] += 1
                except Exception as e:
                    log.warning("collect_analyst_pod(%s@%s) failed: %s",
                                sym, anchor, e)
                    pod_result = {"ok": False, "seats": [], "error": str(e)}

            if not dry_run and _is_transient_notch_failure(pod_result):
                stats["pod_failed_transient"] += 1
                continue
            proxy = _notch_layer_proxy_scalar(pod_result)
            _upsert_analyst(conn, sym, region, anchor, chash,
                            pod_result or {}, proxy)
            stats["pod_collected"] += 1

        return stats
    except Exception as e:
        log.warning("collect_analyst_pod failed: %s", e)
        return {**stats, "ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# score — free, no LLM, no kernel
# ---------------------------------------------------------------------------

def _resolve_hash(conn, prefix: str, region: str) -> str | None:
    """Resolve a contract_hash PREFIX (collect prints the 12-char prefix) to the
    full stored hash. Returns the full hash on a unique match, else None
    (no match OR ambiguous). An exact full-length hash resolves to itself."""
    rows = conn.execute(text(
        "SELECT DISTINCT contract_hash FROM xe_iter_analyst "
        "WHERE region=:r AND contract_hash LIKE :p"
    ), {"r": region, "p": prefix + "%"}).fetchall()
    hashes = [str(r[0]) for r in rows]
    return hashes[0] if len(hashes) == 1 else None


def score(contract_hash_str: str, region: str = REGION_DEFAULT,
          conn=None) -> dict:
    """Read xe_iter_analyst joined to xe_iter_context; per anchor compute the
    Spearman rank-IC of proxy_scalar vs realized_365d over the cell universe;
    report per-anchor + pooled mean + a sign test across anchors. NO LLM,
    NO kernel. Never raises."""
    from .rank_ic_probe import _spearman

    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()
    out: dict = {"ok": True, "contract_hash": contract_hash_str,
                 "per_anchor": {}, "pooled_mean_ic": None,
                 "n_anchors_scored": 0, "sign_test": None}
    try:
        ensure_cache_tables(conn)
        full_hash = _resolve_hash(conn, contract_hash_str, region)
        if full_hash is None:
            out["ok"] = False
            out["reason"] = f"no_or_ambiguous_hash:{contract_hash_str}"
            return out
        out["contract_hash"] = full_hash
        rows = conn.execute(text("""
            SELECT a.anchor AS anchor, a.proxy_scalar AS proxy,
                   c.realized_365d AS realized
              FROM xe_iter_analyst a
              JOIN xe_iter_context c
                ON a.symbol=c.symbol AND a.region=c.region AND a.anchor=c.anchor
             WHERE a.contract_hash=:h AND a.region=:r
        """), {"h": full_hash, "r": region}).fetchall()

        by_anchor: dict[str, list[tuple]] = {}
        for row in rows:
            m = row._mapping
            if m["proxy"] is None or m["realized"] is None:
                continue
            by_anchor.setdefault(m["anchor"], []).append(
                (float(m["proxy"]), float(m["realized"])))

        ics: list[float] = []
        for anchor in sorted(by_anchor):
            pairs = by_anchor[anchor]
            x = [p for p, _ in pairs]
            y = [r for _, r in pairs]
            ic = _spearman(x, y)
            out["per_anchor"][anchor] = {"n": len(pairs), "rank_ic": ic}
            if ic is not None:
                ics.append(ic)

        if ics:
            out["pooled_mean_ic"] = sum(ics) / len(ics)
            out["n_anchors_scored"] = len(ics)
            pos = sum(1 for v in ics if v > 0)
            out["sign_test"] = {"n": len(ics), "positive": pos,
                                "negative": len(ics) - pos,
                                "frac_positive": pos / len(ics)}
        return out
    except Exception as e:
        log.warning("score failed: %s", e)
        return {**out, "ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def compare(contract_hashes: list[str], region: str = REGION_DEFAULT,
            conn=None) -> dict:
    """Side-by-side pooled proxy rank-IC per contract. Never raises."""
    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()
    out: dict = {"ok": True, "contracts": {}}
    try:
        for h in contract_hashes:
            s = score(h, region=region, conn=conn)
            out["contracts"][h] = {
                "pooled_mean_ic": s.get("pooled_mean_ic"),
                "n_anchors_scored": s.get("n_anchors_scored"),
                "sign_test": s.get("sign_test"),
            }
        # rank contracts best → worst by pooled IC
        ranked = sorted(
            out["contracts"].items(),
            key=lambda kv: (kv[1]["pooled_mean_ic"] is not None,
                            kv[1]["pooled_mean_ic"] or -1e9),
            reverse=True)
        out["ranking"] = [h for h, _ in ranked]
        return out
    except Exception as e:
        log.warning("compare failed: %s", e)
        return {**out, "ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m app.evals.rank_ic_iterate",
        description="Cheap contract-iteration harness "
                    "(collect / collect-notch / collect-analyst-pod / score / compare).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("collect", help="run the analyst for one contract variant")
    pc.add_argument("--symbols", required=True)
    pc.add_argument("--anchors", required=True)
    pc.add_argument("--contract", default="baseline",
                    help="preset name or JSON knob dict")
    pc.add_argument("--region", default=REGION_DEFAULT)
    pc.add_argument("--dry-run", action="store_true")
    pc.add_argument("--yes", action="store_true",
                    help="confirm the paid LLM run (required unless --dry-run)")
    pc.add_argument("--json", action="store_true")

    pcn = sub.add_parser("collect-notch",
                         help="cache the current production persona-notch-seat "
                              "layer as the E1.1 comparator arm")
    pcn.add_argument("--symbols", required=True)
    pcn.add_argument("--anchors", required=True)
    pcn.add_argument("--region", default=REGION_DEFAULT)
    pcn.add_argument("--dry-run", action="store_true")
    pcn.add_argument("--yes", action="store_true",
                     help="confirm the paid LLM run (required unless --dry-run)")
    pcn.add_argument("--json", action="store_true")

    pcp = sub.add_parser("collect-analyst-pod",
                         help="cache the V3 A1/A2 cross-family analyst pod "
                              "as the Step-IIa comparator arm")
    pcp.add_argument("--symbols", required=True)
    pcp.add_argument("--anchors", required=True)
    pcp.add_argument("--region", default=REGION_DEFAULT)
    pcp.add_argument("--dry-run", action="store_true")
    pcp.add_argument("--use-shared-substrate", action="store_true",
                     help="feed PIT macro/industry/value-chain substrate into "
                          "the analyst seats and store under a separate hash")
    pcp.add_argument("--spot-aware", action="store_true",
                     help="diagnostic only: reveal PIT anchor-date spot to the "
                          "analyst seats, store under a separate hash")
    pcp.add_argument("--yes", action="store_true",
                     help="confirm the paid LLM run (required unless --dry-run)")
    pcp.add_argument("--json", action="store_true")

    ps = sub.add_parser("score", help="free proxy rank-IC for one contract")
    ps.add_argument("--contract-hash", required=True)
    ps.add_argument("--region", default=REGION_DEFAULT)
    ps.add_argument("--json", action="store_true")

    pcmp = sub.add_parser("compare", help="side-by-side proxy rank-IC")
    pcmp.add_argument("--contract-hashes", required=True)
    pcmp.add_argument("--region", default=REGION_DEFAULT)
    pcmp.add_argument("--json", action="store_true")

    pb180 = sub.add_parser(
        "backfill-180d",
        help="free deterministic backfill of realized_180d on cached contexts")
    pb180.add_argument("--region", default=REGION_DEFAULT)
    pb180.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "collect":
        contract = resolve_contract(args.contract)
        if not args.dry_run and not args.yes:
            n = len(args.symbols.split(",")) * len(args.anchors.split(","))
            print(f"REFUSING paid collect without --yes: up to {n} LLM calls. "
                  f"Re-run with --yes (or use --dry-run).")
            return 2
        res = collect(
            args.symbols.split(","), args.anchors.split(","), contract,
            region=args.region, dry_run=args.dry_run)
        print(json.dumps(res, indent=2) if args.json else _fmt_collect(res))
        return 0 if res.get("ok") else 1

    if args.cmd == "collect-notch":
        if not args.dry_run and not args.yes:
            n = len(args.symbols.split(",")) * len(args.anchors.split(","))
            print(f"REFUSING paid collect-notch without --yes: up to {n} "
                  f"run_seats_for_symbol calls (each up to 4 LLM persona-seat "
                  f"calls). Re-run with --yes (or use --dry-run).")
            return 2
        res = collect_notch_layer(
            args.symbols.split(","), args.anchors.split(","),
            region=args.region, dry_run=args.dry_run)
        print(json.dumps(res, indent=2) if args.json else json.dumps(res))
        return 0 if res.get("ok") else 1

    if args.cmd == "collect-analyst-pod":
        if not args.dry_run and not args.yes:
            n = len(args.symbols.split(",")) * len(args.anchors.split(","))
            print(f"REFUSING paid collect-analyst-pod without --yes: up to {n} "
                  f"run_analyst_pod calls (each = 2 LLM analyst-seat calls). "
                  f"Re-run with --yes (or use --dry-run).")
            return 2
        res = collect_analyst_pod(
            args.symbols.split(","), args.anchors.split(","),
            region=args.region, dry_run=args.dry_run,
            use_shared_substrate=args.use_shared_substrate,
            spot_aware=args.spot_aware)
        print(json.dumps(res, indent=2) if args.json else json.dumps(res))
        return 0 if res.get("ok") else 1

    if args.cmd == "score":
        res = score(_as_hash(args.contract_hash), region=args.region)
        print(json.dumps(res, indent=2) if args.json else _fmt_score(res))
        return 0 if res.get("ok") else 1

    if args.cmd == "compare":
        toks = [_as_hash(t) for t in args.contract_hashes.split(",")]
        res = compare(toks, region=args.region)
        print(json.dumps(res, indent=2) if args.json else _fmt_compare(res))
        return 0 if res.get("ok") else 1

    if args.cmd == "backfill-180d":
        res = backfill_realized_180d(region=args.region)
        if args.json:
            print(json.dumps(res, indent=2, default=str))
        else:
            print("backfill-180d ok={ok} rows={n_rows} "
                  "backfilled={n_backfilled} still_missing={n_still_missing}"
                  .format(**res))
        return 0 if res.get("ok") else 1
    return 0


def _as_hash(token: str) -> str:
    """CLI convenience: a preset NAME (e.g. 'peers') → its full contract_hash;
    anything else is passed through as a hash prefix (score/_resolve_hash
    handles the prefix→full resolution)."""
    t = str(token).strip()
    if t in PRESETS:
        return contract_hash(resolve_contract(t))
    if t in {"notch", "notch-layer", "notch_layer"}:
        return NOTCH_LAYER_CONTRACT_HASH
    if t in {"analyst-pod", "analyst_pod", "v3-pod", "v3_pod"}:
        return ANALYST_POD_CONTRACT_HASH
    if t in {"analyst-pod-substrate", "analyst_pod_substrate",
             "v3-pod-substrate", "v3_pod_substrate"}:
        return ANALYST_POD_SUBSTRATE_CONTRACT_HASH
    if t in {"analyst-pod-substrate-spot", "analyst_pod_substrate_spot",
             "v3-pod-substrate-spot", "v3_pod_substrate_spot",
             "spot-aware-pod", "spot_aware_pod"}:
        return ANALYST_POD_SUBSTRATE_SPOT_CONTRACT_HASH
    return t


def _fmt_collect(r: dict) -> str:
    return (f"collect ok={r.get('ok')} contract={r.get('contract_hash','')[:12]} "
            f"cells={r.get('n_cells')} ctx_built={r.get('contexts_built')} "
            f"ctx_reused={r.get('contexts_reused')} "
            f"analyst_collected={r.get('analyst_collected')} "
            f"analyst_skipped={r.get('analyst_skipped')} "
            f"analyst_failed_transient={r.get('analyst_failed_transient')} "
            f"non_invertible={r.get('non_invertible')} "
            f"llm_calls={r.get('llm_calls')}")


def _fmt_score(r: dict) -> str:
    lines = [f"score contract={r.get('contract_hash','')[:12]} "
             f"pooled_mean_ic={r.get('pooled_mean_ic')} "
             f"anchors_scored={r.get('n_anchors_scored')} "
             f"sign_test={r.get('sign_test')}"]
    for a, d in (r.get("per_anchor") or {}).items():
        lines.append(f"  {a}: n={d['n']} rank_ic={d['rank_ic']}")
    return "\n".join(lines)


def _fmt_compare(r: dict) -> str:
    lines = ["compare (best → worst):"]
    for h in (r.get("ranking") or []):
        d = r["contracts"][h]
        lines.append(f"  {h[:12]}: pooled_ic={d['pooled_mean_ic']} "
                     f"anchors={d['n_anchors_scored']}")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(_main())
