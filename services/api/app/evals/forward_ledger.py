# app/evals/forward_ledger.py
"""Track 1 FORWARD LEDGER — the live arbiter for the single-regime, forward-only combined architecture.

WHY (drifting-swimming-hopcroft "COMBINED 2-LAYER ARCHITECTURE"): the assumption-formation LLM overlay (af)
+ the base 1B are validated on the 2024-25 cutoff-clean grid — orthogonal to the FULL deterministic spine
(QV + momentum + Layer-A) at ~0.10 IC — but single-regime, so DURABILITY IS FORWARD-ONLY. The designated
arbiter is not more backtest bites (p-hacking) but a live ledger: persist the PREDICTION components NOW,
score them at 365d as the anchors mature over 2026-27.

DESIGN (confirmed with founder 2026-07-22):
  - Persist ALL COMPONENTS per (symbol, anchor) — QV(val,qual) + momentum + Layer-A (deterministic spine) AND
    1B + af_ev/af_base/af_convex (LLM overlay) + the implied bar + spot + the LLM assumption packet. lambda is
    NEVER baked in -> any blend/weighting can be scored forward as the regime evolves.
  - Universe = easy_games (the same under-covered mid-cap $1-15B invertible cohort the backtest used) -> the
    forward result is directly comparable to the backtest.
  - Generator = the SAME cutoff-clean GPT-4o (gpt-4o-2024-08-06) path as the backtest, for consistency. The
    forward ledger is LEAK-PROOF BY CONSTRUCTION: at anchor=today the 365d return is genuinely unrealized, so
    no model (any cutoff) can leak it. Using the same model keeps the forward test a faithful continuation.

Self-bootstrapping research table (no formal migration — worker-side research artifact; the prod scheduler is
OFF so this runs manually/worker-loop). Never raises to the caller.

    python -m app.evals.forward_ledger snapshot          # persist today's prediction snapshot (GATED LLM spend)
    python -m app.evals.forward_ledger score             # score matured (>=365d) anchors (free)
    python -m app.evals.forward_ledger status            # ledger coverage summary (free)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine
from . import alpha_phase_a as pa
from . import assumption_formation as af
from . import easy_games_universe as eg
from . import evidence_pack as ep
from . import variant_expectations as ve

log = logging.getLogger(__name__)

LEDGER_MODEL_VERSION = "assumption_formation_ledger:v1"
FRONTIER_LEDGER_MODEL_VERSION = "assumption_formation_ledger:frontier_v1"  # parallel arm, Claude Opus reasoning
DEFAULT_UNIVERSE = "easy_games"


def _ensure_table(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    json_type = "TEXT" if is_sqlite else "JSONB"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS signal_forward_ledger (
          id            {pk},
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          anchor_date   TEXT NOT NULL,
          model_version TEXT NOT NULL,
          universe      TEXT,
          spot          REAL,
          implied_5y_cagr   REAL,
          terminal_margin   REAL,
          wacc          REAL,
          val           REAL,
          qual          REAL,
          mom           REAL,
          layer_a       REAL,
          sig_1b        REAL,
          sig_af_ev     REAL,
          sig_af_base   REAL,
          sig_af_convex REAL,
          packet_json   {json_type},
          realized_365d REAL,
          scored_at     {ts_type},
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_sfl_key "
        "ON signal_forward_ledger(symbol, region, anchor_date, model_version)"))
    # Additive columns for the pursued orthogonal threads (2026-07-23): the logprob log-odds tilt + the
    # adversarial bull/bear fair-value divergences (dispersion = bull_div - bear_div is derived at scoring)
    # + the deterministic seats tornado + sell-side (the equal-weight ensemble's remaining seats).
    for col in ("sig_logit REAL", "bull_div REAL", "bear_div REAL", "sig_tornado REAL", "sig_sellside REAL"):
        _safe_add_column(conn, "signal_forward_ledger", col)
    conn.commit()


def _safe_add_column(conn, table: str, col_def: str) -> None:
    """Idempotent ADD COLUMN. Postgres supports IF NOT EXISTS; SQLite errors on a dup -> nested-tx fallback."""
    try:
        with conn.begin_nested():
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col_def}"))
    except Exception:
        try:
            with conn.begin_nested():
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_def}"))
        except Exception:
            pass


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def persist_forward_snapshot(anchor: str | None = None, *, max_names: int = 100, region: str = "us",
                             universe: str = DEFAULT_UNIVERSE, progress: str = "/tmp/fl_snap.sum",
                             reasoning_model: str = "openai/gpt-4o",
                             model_version: str = LEDGER_MODEL_VERSION) -> dict:
    """GATED LLM spend. For each name in the `universe` cohort at `anchor` (default today), compute the full
    component set (spine + LLM) and upsert into the ledger. Returns coverage stats. Never raises.

    `reasoning_model` routes the LLM-REASONING calls (1B / assumption-formation / bull / bear) — pass a FRONTIER
    model (e.g. 'claude-opus-4-8') for the frontier ledger arm; `model_version` tags that parallel arm. The logit
    tilt stays on the OpenAI-direct path (Claude exposes no token logprobs) as the model-general floor. FRONTIER on
    the ledger is LEAK-SAFE (returns unrealized at anchor=today)."""
    anchor = anchor or _today()
    eng = get_engine()
    persisted = attempted = 0
    with eng.connect() as conn:
        _ensure_table(conn)
        try:
            names = eg.cohort(conn, anchor, pool=universe, source="docs", max_names=max_names)
        except Exception as e:
            log.warning("cohort failed @%s: %s", anchor, e)
            return {"ok": False, "error": f"cohort_failed: {e}", "anchor": anchor}
        for sym in names:
            try:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                kernel = af.build_pit_kernel(sym, conn, anchor, region=region)
                if kernel is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                pack = ep.build_pack(conn, sym, anchor)
                attempted += 1
                jb = ve.judge_variant(ev, imp, sym=sym, blind=False, pack=pack, model=reasoning_model)
                ja = af.form_assumptions(ev, imp, sym=sym, blind=False, pack=pack, model=reasoning_model)
                if not jb and not ja:
                    continue
                v, q = pa._qv_raw(conn, sym, anchor)
                mom = af._pit_momentum(conn, sym, anchor)
                la = af._pit_layer_a(conn, sym, anchor)
                from . import det_levers as dl
                tor = dl.tornado_span(conn, sym, anchor)
                sell = dl.sellside_momentum(conn, sym, anchor)
                asig = af.assumption_signals(ja, kernel) if ja else {}
                # Pursued orthogonal threads: logprob log-odds tilt (OpenAI-only) + adversarial bull/bear (frontier).
                from . import adversarial_arm as aa
                lp = aa.logprob_beat_tilt(ev, imp, sym=sym, blind=False, pack=pack)  # stays gpt-4o (logprobs)
                bear = aa.bear_challenge(ev, imp, sym=sym, pack=pack, model=reasoning_model)
                bull = aa.bull_champion(ev, imp, sym=sym, pack=pack, model=reasoning_model)
                advsig = aa._adv_signals(kernel, bear, bull, (lp["p_beat"] if lp else None)) if (bear and bull) else None
                row = {
                    "sym": sym, "reg": region, "anc": anchor, "mv": model_version, "uni": universe,
                    "spot": kernel["spot"], "ic5": imp.get("implied_5y_cagr"),
                    "tm": imp.get("terminal_margin"), "wacc": kernel.get("wacc"),
                    "val": v, "qual": q, "mom": mom, "la": la,
                    "s1b": ve._signal(jb) if jb else None,
                    "saev": asig.get("ev_div"), "sabase": asig.get("base_div"), "sacx": asig.get("convexity"),
                    "slogit": (lp["logit"] if lp else None),
                    "bulldiv": (advsig["bull_div"] if advsig else None),
                    "beardiv": (advsig["bear_div"] if advsig else None),
                    "stor": tor, "ssell": sell,
                    "pj": json.dumps({"assumptions": ja, "judge_1b": jb, "implied": imp,
                                      "bear": bear, "bull": bull, "p_beat": (lp["p_beat"] if lp else None)},
                                     default=str),
                }
                conn.execute(text(
                    "DELETE FROM signal_forward_ledger WHERE symbol=:sym AND region=:reg "
                    "AND anchor_date=:anc AND model_version=:mv"), row)
                is_sqlite = conn.engine.dialect.name == "sqlite"
                pj_expr = ":pj" if is_sqlite else "CAST(:pj AS JSONB)"
                conn.execute(text(f"""
                    INSERT INTO signal_forward_ledger
                      (symbol, region, anchor_date, model_version, universe, spot, implied_5y_cagr,
                       terminal_margin, wacc, val, qual, mom, layer_a, sig_1b, sig_af_ev, sig_af_base,
                       sig_af_convex, sig_logit, bull_div, bear_div, sig_tornado, sig_sellside, packet_json)
                    VALUES
                      (:sym,:reg,:anc,:mv,:uni,:spot,:ic5,:tm,:wacc,:val,:qual,:mom,:la,:s1b,:saev,
                       :sabase,:sacx,:slogit,:bulldiv,:beardiv,:stor,:ssell,{pj_expr})"""), row)
                conn.commit()
                persisted += 1
                if persisted % 10 == 0:
                    open(progress, "w").write(f"anchor={anchor} persisted={persisted}/{attempted}")
            except Exception as e:
                log.warning("ledger persist %s@%s failed: %s", sym, anchor, e)
                try:
                    conn.rollback()
                except Exception:
                    pass
    return {"ok": True, "anchor": anchor, "universe": universe, "attempted": attempted, "persisted": persisted}


def settle(*, horizon: int = 365, model_version: str | None = None) -> dict:
    """FREE (deterministic). Join the realized forward return onto every ledger row whose horizon has MATURED
    (anchor_date <= today - horizon) and persist it. This is SETTLEMENT — the step that turns a sealed
    prediction into a scored one.

    `model_version=None` settles EVERY arm. That default matters: settlement used to happen only as a side
    effect of scoring the v1 arm, so the Claude-Opus frontier arm accumulated sealed rows that were never
    settled and could never appear in a published record.

    Returns {ok, horizon, cutoff, arms: {mv: {matured, settled, already}}}. Never raises."""
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=horizon)).isoformat()
    arms: dict[str, dict] = {}
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            sql = ("SELECT id, symbol, anchor_date, model_version, realized_365d FROM signal_forward_ledger "
                   "WHERE anchor_date <= :cut")
            params: dict = {"cut": cutoff}
            if model_version:
                sql += " AND model_version = :mv"
                params["mv"] = model_version
            for r in conn.execute(text(sql), params).fetchall():
                d = dict(r._mapping)
                a = arms.setdefault(d["model_version"], {"matured": 0, "settled": 0, "already": 0})
                a["matured"] += 1
                if d.get("realized_365d") is not None:
                    a["already"] += 1
                    continue
                try:
                    rr = pa._fwd_return(conn, d["symbol"], d["anchor_date"], horizon)
                except Exception:
                    rr = None
                if rr is None:
                    continue
                conn.execute(text(
                    "UPDATE signal_forward_ledger SET realized_365d=:rr, scored_at=:ts WHERE id=:id"),
                    {"rr": rr, "ts": datetime.now(timezone.utc).isoformat(), "id": d["id"]})
                a["settled"] += 1
            conn.commit()
    except Exception as e:
        log.warning("settle failed: %s", e)
        return {"ok": False, "error": str(e), "horizon": horizon, "cutoff": cutoff, "arms": arms}
    return {"ok": True, "horizon": horizon, "cutoff": cutoff, "arms": arms}


def score_forward(*, horizon: int = 365, lam: float = 0.25, region: str = "us",
                  min_names_per_anchor: int = 15,
                  model_version: str = LEDGER_MODEL_VERSION) -> dict:
    """FREE (deterministic). For ledger anchors whose horizon has MATURED (anchor <= today - horizon), join the
    realized forward return and compute per-component orthogonal-to-QV IC + the combined (spine + lam*blend) IC,
    per-anchor then pooled. This is the LIVE arbiter of the forward-only signal. Settles first, so a caller who
    only ever runs `score` still gets its rows settled — and `model_version` selects the arm to score."""
    eng = get_engine()
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=horizon)).isoformat()
    settle(horizon=horizon, model_version=model_version)
    with eng.connect() as conn:
        _ensure_table(conn)
        matured = [dict(r._mapping) for r in conn.execute(text(
            "SELECT * FROM signal_forward_ledger WHERE model_version=:mv AND anchor_date <= :cut "
            "AND realized_365d IS NOT NULL"),
            {"mv": model_version, "cut": cutoff}).fetchall()]

    if len(matured) < min_names_per_anchor:
        return {"ok": True, "matured": len(matured), "note": "not_enough_matured_anchors_yet",
                "horizon": horizon, "as_of_cutoff": cutoff, "model_version": model_version}

    # build blend + combined per anchor, score components
    by_a: dict = {}
    for r in matured:
        by_a.setdefault(r["anchor_date"], []).append(r)

    def _ic(key_or_fn):
        xs, ys = [], []
        for a, grp in by_a.items():
            if len(grp) < 6:
                continue
            vals = [key_or_fn(g) for g in grp]
            zs = pa._z(vals)
            zv = pa._z([g["val"] for g in grp]); zq = pa._z([g["qual"] for g in grp])
            zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
            import numpy as np
            b = float(np.polyfit(zqv, zs, 1)[0]) if (len(grp) >= 6 and np.std(zqv) > 0) else 0.0
            for i, g in enumerate(grp):
                xs.append(zs[i] - b * zqv[i]); ys.append(g["realized_365d"])
        return round(pa._spearman(xs, ys) or 0, 4) if len(xs) >= 6 else None

    def _dispersion(g):
        bd, rd = g.get("bull_div"), g.get("bear_div")
        return (bd - rd) if (bd is not None and rd is not None) else 0.0

    # THE deployable object: the EQUAL-WEIGHT ensemble of collapsed orthogonal seats (validated architecture —
    # equal-weight beat IC/confidence weighting OOS). Seats: QV, momentum, forward-analytical (af⊕logit),
    # uncertainty (dispersion⊕tornado), street (sellside). Each z per anchor; ensemble = mean of the 5 seats.
    for a, grp in by_a.items():
        zval = pa._z([g.get("val") or 0.0 for g in grp]); zqual = pa._z([g.get("qual") or 0.0 for g in grp])
        zmom = pa._z([g.get("mom") or 0.0 for g in grp])
        zaf = pa._z([g.get("sig_af_ev") or 0.0 for g in grp]); zlg = pa._z([g.get("sig_logit") or 0.0 for g in grp])
        zdisp = pa._z([_dispersion(g) for g in grp]); ztor = pa._z([g.get("sig_tornado") or 0.0 for g in grp])
        zsell = pa._z([g.get("sig_sellside") or 0.0 for g in grp])
        for i, g in enumerate(grp):
            seat_qv = 0.5 * zval[i] + 0.5 * zqual[i]
            seat_mom = zmom[i]
            seat_fwd = (zaf[i] + zlg[i]) / 2.0
            seat_unc = (zdisp[i] + ztor[i]) / 2.0
            seat_street = zsell[i]
            g["_ensemble"] = (seat_qv + seat_mom + seat_fwd + seat_unc + seat_street) / 5.0
            g["_overlay"] = (zaf[i] + pa._z([gg.get("sig_1b") or 0.0 for gg in grp])[i] + zlg[i]) / 3.0

    def _raw_ic(key):
        xs, ys = [], []
        for a, grp in by_a.items():
            for g in grp:
                xs.append(g[key]); ys.append(g["realized_365d"])
        return round(pa._spearman(xs, ys) or 0, 4) if len(xs) >= 6 else None

    out = {
        "ok": True, "matured": len(matured), "anchors": len(by_a), "horizon": horizon,
        "model_version": model_version,
        "ensemble_ic": {"raw": _raw_ic("_ensemble"), "orth_to_qv": _ic(lambda g: g.get("_ensemble", 0.0))},
        "seat_orth_to_qv_ic": {
            "forward_analytical_af": _ic(lambda g: g.get("sig_af_ev") or 0.0),
            "logit": _ic(lambda g: g.get("sig_logit") or 0.0),
            "uncertainty_dispersion": _ic(_dispersion),
            "uncertainty_tornado": _ic(lambda g: g.get("sig_tornado") or 0.0),
            "momentum": _ic(lambda g: g.get("mom") or 0.0),
            "street_sellside": _ic(lambda g: g.get("sig_sellside") or 0.0),
            "sig_1b": _ic(lambda g: g.get("sig_1b") or 0.0),
            "layer_a": _ic(lambda g: g.get("layer_a") or 0.0),
            "llm_overlay_af1blogit": _ic(lambda g: g.get("_overlay", 0.0)),
        },
    }
    return out


def backfill_det_seats(region: str = "us") -> dict:
    """Cheap DETERMINISTIC backfill of sig_tornado + sig_sellside for existing ledger rows (no LLM) — so the
    equal-weight ensemble is scoreable once anchors mature. Never raises."""
    from . import det_levers as dl
    eng = get_engine()
    n = 0
    with eng.connect() as conn:
        _ensure_table(conn)
        rows = conn.execute(text(
            "SELECT id, symbol, anchor_date FROM signal_forward_ledger "
            "WHERE sig_tornado IS NULL OR sig_sellside IS NULL")).fetchall()
        for rid, sym, anc in rows:
            try:
                tor = dl.tornado_span(conn, sym, anc)
                sell = dl.sellside_momentum(conn, sym, anc)
                conn.execute(text("UPDATE signal_forward_ledger SET sig_tornado=:t, sig_sellside=:s WHERE id=:id"),
                             {"t": tor, "s": sell, "id": rid})
                n += 1
            except Exception:
                conn.rollback()
        conn.commit()
    return {"ok": True, "backfilled": n}


def status(region: str = "us", model_version: str | None = None) -> dict:
    """FREE. Ledger coverage: rows per anchor, matured vs pending — for EVERY arm by default (pass
    `model_version` to narrow). Reporting one hard-coded arm hid the frontier arm entirely."""
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=365)).isoformat()
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            sql = ("SELECT model_version, anchor_date, COUNT(*) AS n, "
                   "SUM(CASE WHEN realized_365d IS NOT NULL THEN 1 ELSE 0 END) AS scored "
                   "FROM signal_forward_ledger ")
            params: dict = {}
            if model_version:
                sql += "WHERE model_version=:mv "
                params["mv"] = model_version
            sql += "GROUP BY model_version, anchor_date ORDER BY model_version, anchor_date"
            rows = [dict(r._mapping) for r in conn.execute(text(sql), params).fetchall()]
    except Exception as e:
        log.warning("status failed: %s", e)
        return {"ok": False, "error": str(e), "arms": {}}

    arms: dict[str, dict] = {}
    for r in rows:
        a = arms.setdefault(r["model_version"], {"model_version": r["model_version"], "total_rows": 0, "anchors": []})
        a["total_rows"] += int(r["n"] or 0)
        a["anchors"].append({"anchor_date": r["anchor_date"], "n": int(r["n"] or 0),
                             "scored": int(r["scored"] or 0)})
    return {"ok": True, "matured_cutoff": cutoff,
            "total_rows": sum(a["total_rows"] for a in arms.values()),
            "arms": list(arms.values())}


# ---------------------------------------------------------------------------
# E1 — the ledger AS a public, auditable record.
#
# The credibility claim is "these predictions were sealed before the outcome
# existed." Publishing an IC number alone asks the reader to take that on faith.
# `anchor_digest` makes it checkable: it hashes the sealed prediction rows for an
# anchor, so the digest published at seal time can be recomputed later from the
# disclosed rows. A changed prediction changes the digest.
# ---------------------------------------------------------------------------

# Columns covered by the commitment digest — the PREDICTION only. Outcome columns
# (realized_365d, scored_at) are deliberately excluded so the digest is stable
# from seal time through settlement.
_DIGEST_COLUMNS = (
    "spot", "implied_5y_cagr", "terminal_margin", "wacc", "val", "qual", "mom", "layer_a",
    "sig_1b", "sig_af_ev", "sig_af_base", "sig_af_convex", "sig_logit",
    "bull_div", "bear_div", "sig_tornado", "sig_sellside",
)


def anchor_digest(anchor_date: str, model_version: str = LEDGER_MODEL_VERSION) -> dict:
    """SHA-256 commitment over the sealed predictions for one (anchor, arm).

    Deterministic: symbols sorted, floats fixed to 6dp, outcome columns excluded.
    Returns {ok, anchor_date, model_version, n, digest}. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            _ensure_table(conn)
            rows = conn.execute(text(
                "SELECT * FROM signal_forward_ledger WHERE anchor_date=:a AND model_version=:mv "
                "ORDER BY symbol"), {"a": anchor_date, "mv": model_version}).fetchall()
    except Exception as e:
        log.warning("anchor_digest(%s) failed: %s", anchor_date, e)
        return {"ok": False, "error": str(e), "anchor_date": anchor_date}

    h = hashlib.sha256()
    n = 0
    for r in rows:
        d = dict(r._mapping)
        parts = [str(d.get("symbol") or ""), str(d.get("region") or ""), anchor_date, model_version]
        for c in _DIGEST_COLUMNS:
            v = d.get(c)
            parts.append("" if v is None else f"{float(v):.6f}")
        h.update(("|".join(parts) + "\n").encode())
        n += 1
    return {"ok": True, "anchor_date": anchor_date, "model_version": model_version,
            "n": n, "digest": h.hexdigest() if n else None}


def public_record(*, horizon: int = 365, model_version: str | None = None) -> dict:
    """The E1 product object: a publishable, auditable summary of the forward ledger.

    Deliberately honest about maturity — an arm whose anchors have not matured
    reports `status: "sealed"` with zero performance numbers rather than an
    in-sample stand-in. Scored numbers appear only once real anchors settle.
    Never raises; a failure returns ok=False with an empty record."""
    st = status(model_version=model_version)
    if not st.get("ok"):
        return {"ok": False, "error": st.get("error"), "horizon": horizon, "arms": []}

    today = datetime.now(timezone.utc).date()
    cutoff = (today - timedelta(days=horizon)).isoformat()
    arms = []
    for arm in st.get("arms", []):
        mv = arm["model_version"]
        anchors = []
        for a in arm.get("anchors", []):
            matured = a["anchor_date"] <= cutoff
            dig = anchor_digest(a["anchor_date"], mv)
            anchors.append({
                "anchor_date": a["anchor_date"],
                "sealed_predictions": a["n"],
                "settled": a["scored"],
                "matures_on": (datetime.fromisoformat(a["anchor_date"]).date()
                               + timedelta(days=horizon)).isoformat(),
                "status": "settled" if (matured and a["scored"]) else ("matured" if matured else "sealed"),
                "commitment_digest": dig.get("digest"),
            })
        scored = score_forward(horizon=horizon, model_version=mv) if any(
            x["status"] == "settled" for x in anchors) else None
        arms.append({
            "model_version": mv,
            "reasoning_model": ("claude-opus-4-8" if "frontier" in mv else "gpt-4o-2024-08-06"),
            "total_sealed": arm["total_rows"],
            "anchors": anchors,
            "performance": scored if (scored and scored.get("ensemble_ic")) else None,
            "performance_note": None if (scored and scored.get("ensemble_ic"))
            else "No anchor has matured to the scoring horizon yet — no performance is claimed.",
        })

    return {
        "ok": True,
        "horizon_days": horizon,
        "as_of": today.isoformat(),
        "maturity_cutoff": cutoff,
        "universe": DEFAULT_UNIVERSE,
        "arms": arms,
        "methodology": {
            "leak_proof": "Predictions are sealed at the anchor date, when the forward return does not yet "
                          "exist. No model of any training cutoff can have seen the outcome.",
            "commitment": "Each anchor publishes a SHA-256 digest over its sealed prediction rows "
                          "(outcome columns excluded), so the record can be re-derived and checked later.",
            "metric": "Spearman rank IC of the equal-weight seat ensemble against the realized forward "
                      "return, orthogonalized to a 50/50 value+quality composite.",
            "no_survivorship": "The universe is fixed at the anchor date; names are never dropped after "
                               "the fact.",
        },
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"
    if mode == "snapshot":
        anchor = sys.argv[2] if len(sys.argv) > 2 else None
        print(json.dumps(persist_forward_snapshot(anchor=anchor), indent=2, default=str))
    elif mode == "score":
        mv = sys.argv[2] if len(sys.argv) > 2 else LEDGER_MODEL_VERSION
        print(json.dumps(score_forward(model_version=mv), indent=2, default=str))
    elif mode == "settle":
        print(json.dumps(settle(), indent=2, default=str))
    elif mode == "record":
        print(json.dumps(public_record(), indent=2, default=str))
    elif mode == "digest":
        print(json.dumps(anchor_digest(sys.argv[2]), indent=2, default=str))
    elif mode == "backfill_seats":
        print(json.dumps(backfill_det_seats(), indent=2, default=str))
    else:
        print(json.dumps(status(), indent=2, default=str))
