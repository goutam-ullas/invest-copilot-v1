from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Tunables — all from env vars with safe defaults
SHORT_BOOK_ENABLED = os.getenv("SHORT_BOOK_ENABLED", "1").lower() in ("1", "true", "yes")
SHORT_BOOK_TOP_N = int(os.getenv("SHORT_BOOK_TOP_N", "10"))
SHORT_BOOK_RISK_BUDGET_PCT = float(os.getenv("SHORT_BOOK_RISK_BUDGET_PCT", "0.20"))
SHORT_MIN_MARKET_CAP = float(os.getenv("SHORT_MIN_MARKET_CAP", "500000000"))
ANALYST_SHORT_ENABLED = os.getenv("ANALYST_SHORT_ENABLED", "1").lower() in ("1", "true", "yes")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_float(v: object) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _json_dumps(obj: object) -> str:
    return json.dumps(obj) if obj is not None else "null"


def get_short_candidates(
    region: str = "us",
    top_n: int | None = None,
    min_market_cap: float | None = None,
    conn=None,
) -> list[dict]:
    """
    Read the latest screen_results, compute an inverted short score, enrich with
    forensic flags, filter by market cap, and return the top-N short candidates.

    Short score = -(score_growth + score_momentum + score_quality + score_value) + score_risk
    Beneish flag adds +0.5; Piotroski F ≤ 2 adds +0.3; accruals_ratio > 0.10 adds +0.2.

    Returns a list of dicts.  Never raises.
    """
    cap_threshold = float(min_market_cap if min_market_cap is not None else SHORT_MIN_MARKET_CAP)
    n = int(top_n if top_n is not None else SHORT_BOOK_TOP_N)

    try:
        engine = get_engine()

        def _run(c) -> list[dict]:
            # Latest run_ts per symbol in region
            rows = c.execute(
                text("""
                    SELECT sr.*
                    FROM screen_results sr
                    JOIN (
                        SELECT symbol, MAX(run_ts) AS max_ts
                        FROM screen_results
                        WHERE region = :region
                        GROUP BY symbol
                    ) latest ON sr.symbol = latest.symbol AND sr.run_ts = latest.max_ts
                    WHERE sr.region = :region
                """),
                {"region": region},
            ).mappings().all()

            if not rows:
                return []

            # Build forensic lookup {symbol: {beneish_flag, piotroski_f, accruals_ratio}}
            forensic_map: dict[str, dict] = {}
            try:
                symbols = [str(r["symbol"]) for r in rows if r.get("symbol")]
                if symbols:
                    binds = ", ".join(f":s{i}" for i in range(len(symbols)))
                    params: dict = {f"s{i}": s for i, s in enumerate(symbols)}
                    f_rows = c.execute(
                        text(f"""
                            SELECT symbol, beneish_flag, piotroski_f, accruals_ratio
                            FROM forensic_signals
                            WHERE symbol IN ({binds})
                        """),
                        params,
                    ).mappings().all()
                    for fr in f_rows:
                        sym = str(fr["symbol"])
                        forensic_map[sym] = dict(fr)
            except Exception as fe:
                log.warning("get_short_candidates: forensic lookup failed: %s", fe)

            candidates: list[dict] = []
            for r in rows:
                sym = str(r.get("symbol") or "").upper().strip()
                if not sym:
                    continue

                # Market cap filter
                mktcap = _to_float(r.get("market_cap"))
                if mktcap is None or mktcap <= cap_threshold:
                    continue

                # Compute short score (invert factor scores)
                sg = _to_float(r.get("score_growth")) or 0.0
                sm = _to_float(r.get("score_momentum")) or 0.0
                sq = _to_float(r.get("score_quality")) or 0.0
                sv = _to_float(r.get("score_value")) or 0.0
                sr = _to_float(r.get("score_risk")) or 0.0

                short_score = -(sg + sm + sq + sv) + sr

                # Forensic boost
                forensic = forensic_map.get(sym, {})
                if forensic.get("beneish_flag"):
                    short_score += 0.5
                pf = _to_float(forensic.get("piotroski_f"))
                if pf is not None and pf <= 2:
                    short_score += 0.3
                accruals = _to_float(forensic.get("accruals_ratio"))
                if accruals is not None and accruals > 0.10:
                    short_score += 0.2

                candidates.append({
                    "symbol": sym,
                    "short_score": round(short_score, 4),
                    "score_growth": sg,
                    "score_momentum": sm,
                    "score_quality": sq,
                    "score_value": sv,
                    "score_risk": sr,
                    "market_cap": mktcap,
                    "sector": r.get("sector"),
                    "name": r.get("name"),
                    "price": _to_float(r.get("price")),
                    "region": region,
                    "beneish_flag": bool(forensic.get("beneish_flag")),
                    "piotroski_f": pf,
                    "accruals_ratio": accruals,
                })

            # Sort by short_score descending (highest = best short)
            candidates.sort(key=lambda x: x["short_score"], reverse=True)
            return candidates[:n]

        if conn is not None:
            return _run(conn)
        with engine.connect() as c:
            return _run(c)

    except Exception as e:
        log.exception("get_short_candidates failed: %s", e)
        return []


def generate_short_ideas(
    user_id: str = "system",
    account_id: str = "system_us",
    region: str = "us",
    conn=None,
) -> dict:
    """
    Generate short-sell recommendations using the inverted screener.
    Candidates with action='SELL' are upserted into user_recommendations.
    Returns {"ok": True, "count": N, "recommendations": [...]}.  Never raises.
    """
    if not SHORT_BOOK_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        candidates = get_short_candidates(region=region, top_n=SHORT_BOOK_TOP_N, conn=conn)
        if not candidates:
            return {"ok": True, "count": 0, "recommendations": []}

        run_id = uuid.uuid4().hex
        now = _now_iso()
        recs: list[dict] = []

        def _upsert(c, rec: dict) -> None:
            c.execute(
                text("""
                    INSERT INTO user_recommendations (
                        recommendation_id, run_id, user_id, region, symbol, action,
                        confidence, thesis, status, created_at, updated_at
                    ) VALUES (
                        :recommendation_id, :run_id, :user_id, :region, :symbol, :action,
                        :confidence, :thesis, :status, :created_at, :updated_at
                    )
                    ON CONFLICT (run_id, user_id, region, symbol) DO UPDATE SET
                        action = EXCLUDED.action,
                        confidence = EXCLUDED.confidence,
                        thesis = EXCLUDED.thesis,
                        status = EXCLUDED.status,
                        updated_at = EXCLUDED.updated_at
                """),
                rec,
            )

        for cand in candidates:
            sym = cand["symbol"]
            # Confidence based on short_score magnitude (clamp 0.55–0.75)
            raw_conf = min(0.75, max(0.55, 0.60 + cand["short_score"] * 0.02))
            short_rationale = _build_short_rationale(cand)
            rec = {
                "recommendation_id": uuid.uuid4().hex,
                "run_id": run_id,
                "user_id": user_id,
                "region": region,
                "symbol": sym,
                "action": "SELL",
                "confidence": round(raw_conf, 4),
                "thesis": short_rationale,
                "status": "draft",
                "created_at": now,
                "updated_at": now,
                # Extra fields returned to caller (not stored in basic upsert)
                "is_short": True,
                "short_rationale": short_rationale,
                "short_score": cand["short_score"],
                "beneish_flag": cand.get("beneish_flag", False),
                "piotroski_f": cand.get("piotroski_f"),
            }
            recs.append(rec)

        # Upsert into user_recommendations (best-effort — table may not exist in all envs)
        try:
            engine = get_engine()

            def _do_upsert(c) -> None:
                for rec in recs:
                    db_rec = {
                        k: rec[k]
                        for k in (
                            "recommendation_id", "run_id", "user_id", "region",
                            "symbol", "action", "confidence", "thesis",
                            "status", "created_at", "updated_at",
                        )
                    }
                    _upsert(c, db_rec)

            if conn is not None:
                _do_upsert(conn)
                conn.commit()
            else:
                with engine.begin() as c:
                    _do_upsert(c)
        except Exception as db_err:
            log.warning("generate_short_ideas: upsert failed (non-fatal): %s", db_err)

        return {"ok": True, "count": len(recs), "recommendations": recs}

    except Exception as e:
        log.exception("generate_short_ideas failed: %s", e)
        return {"ok": False, "error": str(e)}


def _build_short_rationale(cand: dict) -> str:
    parts: list[str] = []
    if cand.get("beneish_flag"):
        parts.append("Beneish M-score flags earnings manipulation risk")
    pf = cand.get("piotroski_f")
    if pf is not None and pf <= 2:
        parts.append(f"Piotroski F-score {pf} signals weak fundamentals")
    if (cand.get("score_quality") or 0.0) < -0.3:
        parts.append("below-median quality score")
    if (cand.get("score_momentum") or 0.0) < -0.3:
        parts.append("negative price momentum")
    if (cand.get("score_growth") or 0.0) < -0.3:
        parts.append("deteriorating growth")
    accruals = cand.get("accruals_ratio")
    if accruals is not None and accruals > 0.10:
        parts.append(f"high accruals ratio ({accruals:.2f})")
    if not parts:
        parts.append("multiple deteriorating fundamental factors")
    return f"Short thesis for {cand['symbol']}: " + "; ".join(parts) + "."
