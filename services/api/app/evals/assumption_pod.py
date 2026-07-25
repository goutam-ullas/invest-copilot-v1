# app/evals/assumption_pod.py
"""ASSUMPTION-VALUE-GAP pod (Track 1) — the LLM forms its OWN growth/margin/durability assumptions, a PIT DCF
re-prices the name, and the EV divergence (fair_value/spot - 1) is the signal. The one LLM-authored pod.

Validated ORTHOGONAL to the base holistic read (orth-IC 0.108, corr 0.14 — see the Track-1 research, commits
bf794df1/f40152aa): the DCF conversion of the LLM's assumptions is load-bearing (the raw gap is null). This pod
just wires that persisted signal (`v4_assumption_packets.priced_json.implied_return`) into the pod harness.

FIREWALL: an LLM knows the future of 2024-25, so a historical backtest is only clean on CUTOFF-clean packets
(the gpt-4o ~Oct-2023-cutoff variant). Beyond that it is FORWARD-ONLY — sealed, the ledger arbitrates. Unlike the
deterministic pods there is NO clean deep backtest; its edge is the forward track + the prior Track-1 validation.

GATED SPEND: this pod READS existing packets (ZERO new LLM cost). EXPANDING coverage (more symbols/anchors) needs
gated gpt-4o generation via the v4 assumption pipeline (smoke -> 1-anchor -> confirm before full) — a separate
step; today the packets cover ~27 names.

SIGNAL (per anchor, from the packet): implied_return = mean_price/spot - 1 (undervalued = long). Cross-sectional
book. model_version 'assumption_value_gap:v1', book_type 'assumption_value_gap'. NEVER trades or moves money.

    python -m app.evals.assumption_pod backtest    # cutoff-clean packets only (firewall) — thin, forward-only after
    python -m app.evals.assumption_pod snapshot      # persist + seal today's assumption book from latest packets
"""
from __future__ import annotations

import json
import logging
from datetime import date

from sqlalchemy import text

log = logging.getLogger(__name__)

ASSUMPTION_MODEL_VERSION = "assumption_value_gap:v1"
ASSUMPTION_HORIZON_DAYS = 365
# The live source (broad, calibrated, to 2025) vs the FIREWALL-clean source (gpt-4o cutoff) for any backtest.
SOURCE_MV_LIVE = "assumption_priced_targets_v4_street_pod_rank_tilt_balanced_calibrated_fullgrid:v1"
SOURCE_MV_CUTOFF = "assumption_priced_targets_v4_sota_a2_gpt4o_cutoff:v1"


def _implied_return(priced_json) -> float | None:
    try:
        d = json.loads(priced_json) if isinstance(priced_json, str) else priced_json
        if not isinstance(d, dict) or not d.get("ok", True):
            return None
        ir = d.get("implied_return")
        if ir is not None:
            return float(ir)
        mp, spot = d.get("mean_price"), d.get("spot")
        if mp and spot and float(spot) > 0:
            return float(mp) / float(spot) - 1.0
    except Exception:
        return None
    return None


def assumption_scores(conn, anchor: str, *, source_mv: str = SOURCE_MV_LIVE) -> dict:
    """{symbol: implied_return} from the latest packet per symbol with anchor_date <= anchor. PIT by construction
    (the packet was priced at its anchor). Never raises."""
    try:
        rows = conn.execute(text(
            "SELECT symbol, priced_json, anchor_date FROM v4_assumption_packets "
            "WHERE model_version=:mv AND anchor_date <= :a ORDER BY symbol, anchor_date DESC"),
            {"mv": source_mv, "a": anchor}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    out, seen = {}, set()
    for sym, pj, _ad in rows:
        if sym in seen:
            continue
        seen.add(sym)
        ir = _implied_return(pj)
        if ir is not None:
            out[sym] = ir
    return out


def backtest(*, use_db: bool = True, source_mv: str = SOURCE_MV_CUTOFF) -> dict:
    """FIREWALL-clean backtest on the gpt-4o-cutoff packets only. THIN (~27 names, ~2 annual cutoff anchors) ->
    underpowered by construction; the real evidence is the Track-1 orth-IC 0.108 + the forward ledger. Reports
    per-anchor IC. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from ..db import get_engine
    h = ASSUMPTION_HORIZON_DAYS
    with get_engine().connect() as conn:
        anchors = [r[0] for r in conn.execute(text(
            "SELECT DISTINCT anchor_date FROM v4_assumption_packets WHERE model_version=:mv ORDER BY anchor_date"),
            {"mv": source_mv}).fetchall()]
        per_anchor = []
        for a in anchors:
            a = str(a)[:10]
            scores = assumption_scores(conn, a, source_mv=source_mv)
            rets = {}
            for sym in scores:
                fr = pa._fwd_return(conn, sym, a, h)
                if fr is not None:
                    rets[sym] = fr
            common = [s for s in scores if s in rets]
            if len(common) < 8:
                continue
            ic = pa._spearman(pa._z([scores[s] for s in common]), [rets[s] for s in common])
            per_anchor.append({"anchor": a, "n": len(common), "ic": (round(ic, 4) if ic is not None else None)})
    ics = [p["ic"] for p in per_anchor if p["ic"] is not None]
    return {"test": "assumption_pod", "ok": len(ics) > 0, "source_mv": source_mv,
            "n_anchors": len(per_anchor), "per_anchor": per_anchor,
            "mean_ic": (round(sum(ics) / len(ics), 4) if ics else None),
            "caveats": ["LLM-authored -> FIREWALL: clean only on gpt-4o-cutoff packets; forward-only after.",
                        "THIN (~27 names, few cutoff anchors) -> underpowered. Real evidence: Track-1 orth-IC "
                        "0.108 (commits bf794df1/f40152aa) + the forward ledger.",
                        "Expanding coverage needs GATED gpt-4o generation (smoke->1-anchor->confirm before full)."]}


def persist_assumption_book(anchor: str | None = None, *, model_version: str | None = None,
                            source_mv: str = SOURCE_MV_LIVE, book_type: str = "assumption_value_gap",
                            region: str = "us", **book_kwargs) -> dict:
    """FREE (reads existing packets — no LLM). Build + persist + SEAL the assumption-value-gap book at `anchor`.
    Own model_version 'assumption_value_gap:v1'. FORWARD-only track (leak-safe; return unrealized at seal).
    Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import qv_capacity as qc
    model_version = model_version or ASSUMPTION_MODEL_VERSION
    anchor = anchor or date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            scores = assumption_scores(conn, anchor, source_mv=source_mv)
            if len(scores) < 6:
                return {"ok": False, "error": "too_few_packets", "n": len(scores), "anchor": anchor,
                        "hint": "generate more v4_assumption_packets (gated gpt-4o spend)"}
            sectors = fl._fetch_sectors(conn, list(scores))
            try:
                adv = qc._adv(conn, anchor)
            except Exception:
                conn.rollback(); adv = {}
            prev = fl._prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, adv=adv, prev=prev,
                                      book_type=book_kwargs.pop("shape", "ls"), **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_assumption_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_active": len(scores), "n_positions": len(weights), "source_mv": source_mv, "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"ASSUMPTION POD: no clean anchors ({o.get('n_anchors')})"
    return "\n".join([
        f"ASSUMPTION POD (value-gap, cutoff-clean): anchors={o['n_anchors']} mean_IC={o['mean_ic']}",
        "  per-anchor: " + ", ".join(f"{p['anchor']}:ic={p['ic']}(n{p['n']})" for p in o["per_anchor"]),
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_assumption_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
