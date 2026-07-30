# app/engines/verdict_seal.py
"""Commit each published verdict, write-once, on the day it is published.

The quant book's forward ledger has a property the per-symbol product lacks: a
prediction is hashed and timestamped before its outcome exists, so nobody can
quietly revise the call and claim to have been right. Everything in the review's
skill measurement — hit rate, Brier, benchmark-relative excess — is only as
credible as the guarantee that the verdict being scored is the verdict that was
shown. Today that guarantee rests on `analyst_research` not having been edited.

This applies the same discipline to verdicts, reusing the existing write-once
commitment store (`ledger_seal_commitments`, via forward_ledger) rather than
inventing a second one. Scope is the SYMBOL, so the unit of proof matches the
unit a user cares about: "the call you were shown on your holding, on that date,
is the call being scored."

What is sealed is the DECISION — view, conviction, the target triple, implied
upside, and the spot it was struck against — plus a hash of the thesis text, so
the reasoning cannot be rewritten either without the digest moving. Outcome
fields are deliberately excluded so a digest stays stable from seal through
settlement (the same rule the signal ledger uses).

A hygiene gate refuses to seal a verdict that is not a real distribution: a base
target sitting on its own bound, or bounds that coincide, is a clamp artifact
rather than a forecast, and write-once means a bad seal is permanent. Sealing is
the wrong place to be forgiving.

Deterministic, zero LLM, never raises.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MODEL_VERSION = "verdict_seal:v1"
VERDICT_LEDGER = "verdict"

VERDICT_SEAL_ENABLED = os.getenv("VERDICT_SEAL_ENABLED", "1").lower() in ("1", "true", "yes")
# Rule-based ETF verdicts carry no target distribution to seal.
_EXCLUDED_MODEL_VERSIONS = ("etf_verdict_v1", "etf_verdict_rule_v1")
# Relative tolerance for calling two target bounds "the same number".
_DEGENERATE_TOL = float(os.getenv("VERDICT_SEAL_DEGENERATE_TOL", "1e-6"))


def _f(v: Any) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        return f if f == f else None  # reject NaN
    except (TypeError, ValueError):
        return None


def _loads(v: Any) -> dict:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            return {}
    return v if isinstance(v, dict) else {}


def _targets(target_range: Any) -> tuple[float | None, float | None, float | None]:
    """(low, base, high) from either persisted shape — lead-analyst/hybrid rows use
    target_low/target_base/target_high, expectations-engine rows use low/base/high."""
    tr = _loads(target_range)
    if not tr:
        return (None, None, None)
    low = _f(tr.get("target_low")) if tr.get("target_low") is not None else _f(tr.get("low"))
    base = _f(tr.get("target_base")) if tr.get("target_base") is not None else _f(tr.get("base"))
    high = _f(tr.get("target_high")) if tr.get("target_high") is not None else _f(tr.get("high"))
    return (low, base, high)


def _close(a: float, b: float) -> bool:
    scale = max(abs(a), abs(b), 1e-9)
    return abs(a - b) / scale <= _DEGENERATE_TOL


def sealability(row: dict) -> tuple[bool, str]:
    """Should this verdict be committed? Returns (ok, reason).

    A write-once record is permanent, so anything that is not a genuine forecast
    is refused rather than enshrined.
    """
    if row.get("model_version") in _EXCLUDED_MODEL_VERSIONS:
        return False, "excluded_model_version"
    if not row.get("view"):
        return False, "no_view"
    spot = _f(row.get("spot"))
    if spot is None or spot <= 0:
        return False, "no_spot"

    low, base, high = row.get("low"), row.get("base"), row.get("high")
    if base is None or base <= 0:
        return False, "no_base_target"
    # A base sitting exactly on a bound, or coincident bounds, is a clamp or a
    # collapsed distribution — not a view about the future.
    if low is not None and _close(low, base):
        return False, "degenerate_base_equals_low"
    if high is not None and _close(high, base):
        return False, "degenerate_base_equals_high"
    if low is not None and high is not None and _close(low, high):
        return False, "degenerate_collapsed_range"
    if low is not None and high is not None and not (low <= base <= high):
        return False, "base_outside_bounds"
    return True, "ok"


def verdict_digest(row: dict) -> str:
    """SHA-256 over the decision only, in a fixed field order.

    Numbers are rounded before hashing so an insignificant float reserialization
    does not read as tampering; the thesis is included as its own hash so prose
    edits are detectable without embedding the text.
    """
    thesis = row.get("thesis") or ""
    thesis_sha = hashlib.sha256(str(thesis).encode("utf-8")).hexdigest() if thesis else ""

    def r(v, nd=6):
        f = _f(v)
        return "" if f is None else f"{round(f, nd):.6f}"

    payload = "|".join([
        str(row.get("symbol") or ""),
        str(row.get("region") or "us"),
        str(row.get("model_version") or ""),
        str(row.get("run_ts") or ""),
        str(row.get("view") or ""),
        r(row.get("conviction"), 4),
        r(row.get("low"), 4), r(row.get("base"), 4), r(row.get("high"), 4),
        r(row.get("upside_pct"), 6),
        r(row.get("spot"), 4),
        thesis_sha,
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _fetch_latest(conn, region: str, symbols: list[str] | None = None) -> list[dict]:
    filt = ""
    params: dict[str, Any] = {"reg": region}
    if symbols:
        filt = " AND symbol = ANY(:syms)"
        params["syms"] = [s.upper() for s in symbols]
    try:
        rows = conn.execute(text(f"""
            SELECT DISTINCT ON (symbol)
                   symbol, region, model_version, run_ts, view, conviction,
                   target_range, price_snapshot, upside_pct, thesis
            FROM analyst_research
            WHERE region = :reg{filt}
            ORDER BY symbol, run_ts DESC
        """), params).fetchall()
    except Exception:
        # SQLite: no DISTINCT ON / ANY
        sym_filt = ""
        p2: dict[str, Any] = {"reg": region}
        if symbols:
            marks = ",".join(f":s{i}" for i in range(len(symbols)))
            sym_filt = f" AND a.symbol IN ({marks})"
            for i, s in enumerate(symbols):
                p2[f"s{i}"] = s.upper()
        rows = conn.execute(text(f"""
            SELECT a.symbol, a.region, a.model_version, a.run_ts, a.view, a.conviction,
                   a.target_range, a.price_snapshot, a.upside_pct, a.thesis
            FROM analyst_research a
            JOIN (SELECT symbol, MAX(run_ts) mx FROM analyst_research
                  WHERE region = :reg GROUP BY symbol) m
              ON m.symbol = a.symbol AND m.mx = a.run_ts
            WHERE a.region = :reg{sym_filt}
        """), p2).fetchall()

    out = []
    for (symbol, reg, mv, run_ts, view, conviction, tr, ps, upside, thesis) in rows:
        low, base, high = _targets(tr)
        out.append({
            "symbol": symbol, "region": reg or region, "model_version": mv,
            "run_ts": str(run_ts), "view": view, "conviction": conviction,
            "low": low, "base": base, "high": high,
            "upside_pct": _f(upside), "spot": _f(_loads(ps).get("price")),
            "thesis": thesis,
        })
    return out


def seal_published_verdicts(
    region: str = "us", symbols: list[str] | None = None, dry_run: bool = False
) -> dict:
    """Commit the freshest verdict per symbol, write-once, keyed by publish date.

    Idempotent: re-running re-derives each digest and compares it to the stored
    commitment. A digest that no longer matches is reported as drift — the
    original commitment is never overwritten.
    """
    if not VERDICT_SEAL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "verdict_seal_disabled"}

    try:
        from ..evals.forward_ledger import _record_commitment, _get_commitment
    except Exception as e:
        return {"ok": False, "error": f"commitment store unavailable: {e}"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = _fetch_latest(conn, region, symbols)

            sealed, refused, drifted, already = [], [], [], []
            for row in rows:
                ok, reason = sealability(row)
                if not ok:
                    refused.append({"symbol": row["symbol"], "reason": reason,
                                    "model_version": row["model_version"]})
                    continue
                digest = verdict_digest(row)
                anchor = str(row["run_ts"])[:10]
                if dry_run:
                    prior = _get_commitment(conn, VERDICT_LEDGER, anchor,
                                            row["model_version"] or "", row["symbol"])
                    (already if prior else sealed).append({
                        "symbol": row["symbol"], "anchor": anchor, "digest": digest[:16]})
                    continue

                res = _record_commitment(conn, VERDICT_LEDGER, anchor,
                                         row["model_version"] or "", row["symbol"],
                                         digest, 1)
                entry = {"symbol": row["symbol"], "anchor": anchor,
                         "digest": (res.get("committed_digest") or digest)[:16]}
                if res.get("first_seal"):
                    sealed.append(entry)
                elif res.get("verified") is False:
                    drifted.append(entry)
                else:
                    already.append(entry)

            return {
                "ok": True, "region": region, "dry_run": dry_run,
                "n_candidates": len(rows),
                "n_sealed": len(sealed), "n_already_sealed": len(already),
                "n_refused": len(refused), "n_drifted": len(drifted),
                "sealed": sealed[:50], "already_sealed": already[:20],
                "refused": refused[:50], "drifted": drifted[:50],
            }
    except Exception as e:
        log.exception("seal_published_verdicts failed: %s", e)
        return {"ok": False, "error": str(e)}


def verify_verdict_seal(symbol: str, region: str = "us") -> dict:
    """Re-derive the digest for a symbol's currently-published verdict and compare
    it to what was committed. This is the check a sceptical reader runs."""
    try:
        from ..evals.forward_ledger import _get_commitment
    except Exception as e:
        return {"ok": False, "error": f"commitment store unavailable: {e}"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = _fetch_latest(conn, region, [symbol])
            if not rows:
                return {"ok": True, "symbol": symbol.upper(), "sealed": False,
                        "reason": "no_published_verdict"}
            row = rows[0]
            anchor = str(row["run_ts"])[:10]
            prior = _get_commitment(conn, VERDICT_LEDGER, anchor,
                                    row["model_version"] or "", row["symbol"])
            if not prior:
                ok, reason = sealability(row)
                return {"ok": True, "symbol": row["symbol"], "sealed": False,
                        "anchor": anchor, "sealable": ok, "reason": reason}
            current = verdict_digest(row)
            return {
                "ok": True, "symbol": row["symbol"], "sealed": True, "anchor": anchor,
                "model_version": row["model_version"],
                "committed_digest": prior["committed_digest"],
                "committed_at": str(prior.get("committed_at") or ""),
                "recomputed_digest": current,
                "verified": prior["committed_digest"] == current,
                "view": row["view"], "conviction": row["conviction"],
                "target_base": row["base"], "spot": row["spot"],
            }
    except Exception as e:
        log.warning("verify_verdict_seal(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e)}


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(seal_published_verdicts(dry_run=True), indent=2))
