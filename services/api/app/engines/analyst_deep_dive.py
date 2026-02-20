from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..integrations import object_store

log = logging.getLogger(__name__)

DEEP_DEFAULT_TOP_N = int(os.getenv("ANALYST_DEEP_DIVE_TOP_N", "20"))
DEEP_MAX_DOCS = int(os.getenv("ANALYST_DEEP_DIVE_MAX_DOCS", "8"))
DEEP_DOC_MAX_CHARS = int(os.getenv("ANALYST_DEEP_DIVE_DOC_MAX_CHARS", "25000"))
DEEP_TOTAL_CHARS_BUDGET = int(os.getenv("ANALYST_DEEP_DIVE_TOTAL_CHARS_BUDGET", "120000"))
DEEP_FACTS_MAX_ROWS = int(os.getenv("ANALYST_DEEP_DIVE_FACTS_MAX_ROWS", "3000"))
DEEP_USE_OBJECT_STORE = os.getenv("ANALYST_DEEP_DIVE_USE_OBJECT_STORE", "1").strip().lower() in {"1", "true", "yes"}
DEEP_CHANGED_ONLY_DEFAULT = os.getenv("ANALYST_DEEP_DIVE_CHANGED_ONLY", "1").strip().lower() in {"1", "true", "yes"}
DEEP_MAX_SYMBOLS = int(os.getenv("ANALYST_DEEP_DIVE_MAX_SYMBOLS", "40"))
DEEP_RUNTIME_BUDGET_SECONDS = int(os.getenv("ANALYST_DEEP_DIVE_RUNTIME_BUDGET_SECONDS", "240"))
DEEP_CHANGE_MIN_SCORE_DELTA = float(os.getenv("ANALYST_DEEP_DIVE_CHANGE_MIN_SCORE_DELTA", "0.75"))
DEEP_CHANGE_MIN_RANK_DELTA = int(os.getenv("ANALYST_DEEP_DIVE_CHANGE_MIN_RANK_DELTA", "3"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_dumps(v: Any) -> str:
    return json.dumps(v, default=str)


def _json_loads(v: Any, default: Any) -> Any:
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return default
        try:
            return json.loads(s)
        except Exception:
            return default
    return default


def _table_has_column(table: str, column: str) -> bool:
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            rows = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
            return any(str(r.get("name") or "").lower() == column.lower() for r in rows)
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:t
                  AND column_name=:c
                LIMIT 1
                """
            ),
            {"t": table, "c": column},
        ).first()
        return bool(row)


def _ensure_deep_dive_table() -> None:
    eng = get_engine()
    with eng.begin() as conn:
        if eng.dialect.name == "sqlite":
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS analyst_deep_insights (
                      insight_id TEXT PRIMARY KEY,
                      user_id TEXT NOT NULL,
                      region TEXT NOT NULL,
                      symbol TEXT NOT NULL,
                      status TEXT NOT NULL,
                      run_ref TEXT NULL,
                      summary_text TEXT NULL,
                      insight_json TEXT NULL,
                      evidence_json TEXT NULL,
                      docs_used INTEGER NOT NULL DEFAULT 0,
                      facts_rows INTEGER NOT NULL DEFAULT 0,
                      error TEXT NULL,
                      created_at TEXT NOT NULL,
                      updated_at TEXT NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS ux_analyst_deep_insights_scope_symbol
                    ON analyst_deep_insights (user_id, region, symbol)
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE INDEX IF NOT EXISTS ix_analyst_deep_insights_updated
                    ON analyst_deep_insights (updated_at DESC)
                    """
                )
            )
            return

        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS analyst_deep_insights (
                  insight_id TEXT PRIMARY KEY,
                  user_id TEXT NOT NULL,
                  region TEXT NOT NULL,
                  symbol TEXT NOT NULL,
                  status TEXT NOT NULL,
                  run_ref TEXT NULL,
                  summary_text TEXT NULL,
                  insight_json JSONB NULL,
                  evidence_json JSONB NULL,
                  docs_used INTEGER NOT NULL DEFAULT 0,
                  facts_rows INTEGER NOT NULL DEFAULT 0,
                  error TEXT NULL,
                  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS ux_analyst_deep_insights_scope_symbol
                ON analyst_deep_insights (user_id, region, symbol)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_analyst_deep_insights_updated
                ON analyst_deep_insights (updated_at DESC)
                """
            )
        )


def _load_ranked_symbols(*, top_n: int, region: str, user_id: str) -> list[str]:
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    params: dict[str, Any] = {"lim": int(max(1, top_n)), "uid": user_id, "region": region}
    with get_engine().connect() as conn:
        sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings"
        where: list[str] = []
        if has_region:
            where.append("region = :region")
        if has_user:
            where.append("user_id = :uid")
        if where:
            sql += " WHERE " + " AND ".join(where)
        latest = conn.execute(text(sql), params).mappings().first()
        if not latest or not latest.get("run_ts"):
            return []
        rt = latest.get("run_ts")
        rows = conn.execute(
            text(
                """
                SELECT symbol
                FROM analyst_rankings
                WHERE run_ts = :rt
                  {region_clause}
                  {user_clause}
                ORDER BY rank ASC
                LIMIT :lim
                """.format(
                    region_clause="AND region = :region" if has_region else "",
                    user_clause="AND user_id = :uid" if has_user else "",
                )
            ),
            {"rt": rt, **params},
        ).mappings().all()
    return [str(r.get("symbol") or "").upper().strip() for r in rows if (r.get("symbol") or "").strip()]


def _load_changed_symbols(*, top_n: int, region: str, user_id: str) -> list[str]:
    """
    Return latest-ranked symbols that changed meaningfully vs previous run
    in the same (user, region) scope.
    """
    lim = max(1, int(top_n))
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    params: dict[str, Any] = {"lim": lim, "uid": user_id, "region": region}

    with get_engine().connect() as conn:
        sql = "SELECT DISTINCT run_ts FROM analyst_rankings"
        where: list[str] = []
        if has_region:
            where.append("region = :region")
        if has_user:
            where.append("user_id = :uid")
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY run_ts DESC LIMIT 2"
        run_rows = conn.execute(text(sql), params).all()
        if not run_rows:
            return []
        latest_rt = run_rows[0][0]
        prev_rt = run_rows[1][0] if len(run_rows) > 1 else None

        latest_rows = conn.execute(
            text(
                """
                SELECT symbol, rank, analyst_score, analyst_view
                FROM analyst_rankings
                WHERE run_ts = :rt
                  {region_clause}
                  {user_clause}
                ORDER BY rank ASC
                LIMIT :lim
                """.format(
                    region_clause="AND region = :region" if has_region else "",
                    user_clause="AND user_id = :uid" if has_user else "",
                )
            ),
            {"rt": latest_rt, **params},
        ).mappings().all()
        if not latest_rows:
            return []

        prev_rows: list[dict[str, Any]] = []
        if prev_rt is not None:
            prev_rows = conn.execute(
                text(
                    """
                    SELECT symbol, rank, analyst_score, analyst_view
                    FROM analyst_rankings
                    WHERE run_ts = :rt
                      {region_clause}
                      {user_clause}
                    """.format(
                        region_clause="AND region = :region" if has_region else "",
                        user_clause="AND user_id = :uid" if has_user else "",
                    )
                ),
                {"rt": prev_rt, **params},
            ).mappings().all()

    prev_by_symbol: dict[str, dict[str, Any]] = {
        str(r.get("symbol") or "").upper().strip(): dict(r)
        for r in prev_rows
        if str(r.get("symbol") or "").strip()
    }

    changed: list[str] = []
    for r in latest_rows:
        sym = str(r.get("symbol") or "").upper().strip()
        if not sym:
            continue
        prev = prev_by_symbol.get(sym)
        if not prev:
            changed.append(sym)
            continue

        rank_now = int(r.get("rank") or 0)
        rank_prev = int(prev.get("rank") or 0)
        score_now = _to_float(r.get("analyst_score"))
        score_prev = _to_float(prev.get("analyst_score"))
        view_now = str(r.get("analyst_view") or "").strip().lower()
        view_prev = str(prev.get("analyst_view") or "").strip().lower()

        rank_delta = abs(rank_now - rank_prev) if rank_now and rank_prev else 0
        score_delta = abs((score_now or 0.0) - (score_prev or 0.0))
        view_changed = bool(view_now and view_prev and view_now != view_prev)

        if view_changed or rank_delta >= DEEP_CHANGE_MIN_RANK_DELTA or score_delta >= DEEP_CHANGE_MIN_SCORE_DELTA:
            changed.append(sym)

    return list(dict.fromkeys(changed))


def _fetch_docs(symbol: str, *, max_docs: int) -> list[dict[str, Any]]:
    lim = max(1, min(int(max_docs), 25))
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT symbol, doc_hash, doc_type, title, source_url, published_at, ingested_at, content, metadata_json
                FROM company_docs
                WHERE symbol = :sym
                ORDER BY COALESCE(published_at, ingested_at) DESC
                LIMIT :lim
                """
            ),
            {"sym": symbol, "lim": lim},
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["metadata_json"] = _json_loads(d.get("metadata_json"), {})
        out.append(d)
    return out


def _fetch_facts(symbol: str, *, max_rows: int) -> list[dict[str, Any]]:
    lim = max(50, min(int(max_rows), 20000))
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT concept, unit, value, period_end, filed, fy, fp, form
                FROM company_facts
                WHERE symbol = :sym
                ORDER BY COALESCE(filed, period_end) DESC
                LIMIT :lim
                """
            ),
            {"sym": symbol, "lim": lim},
        ).mappings().all()
    return [dict(r) for r in rows]


def _extract_doc_text(doc: dict[str, Any]) -> str:
    db_text = str(doc.get("content") or "")
    md = doc.get("metadata_json") if isinstance(doc.get("metadata_json"), dict) else {}
    if not (DEEP_USE_OBJECT_STORE and object_store.object_store_enabled()):
        return db_text
    try:
        os_meta = md.get("object_store") if isinstance(md, dict) else None
        text_ref = os_meta.get("text") if isinstance(os_meta, dict) else None
        if isinstance(text_ref, dict):
            payload = object_store.get_gzip_text(
                key=text_ref.get("key"),
                uri=text_ref.get("uri"),
                bucket=text_ref.get("bucket"),
            )
            if payload:
                return payload
    except Exception as e:
        log.warning("Deep dive object-store read failed symbol=%s hash=%s err=%s", doc.get("symbol"), doc.get("doc_hash"), e)
    return db_text


def _to_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None


def _latest_concept_value(rows: list[dict[str, Any]], concepts: list[str]) -> float | None:
    cset = {c.lower() for c in concepts}
    for r in rows:
        c = str(r.get("concept") or "").lower().strip()
        if c in cset:
            vv = _to_float(r.get("value"))
            if vv is not None:
                return vv
    return None


def _latest_two_concept_values(rows: list[dict[str, Any]], concepts: list[str]) -> tuple[float | None, float | None]:
    cset = {c.lower() for c in concepts}
    vals: list[float] = []
    for r in rows:
        c = str(r.get("concept") or "").lower().strip()
        if c in cset:
            vv = _to_float(r.get("value"))
            if vv is not None:
                vals.append(vv)
            if len(vals) >= 2:
                break
    if not vals:
        return (None, None)
    if len(vals) == 1:
        return (vals[0], None)
    return (vals[0], vals[1])


def _pct_delta(new_v: float | None, old_v: float | None) -> float | None:
    if new_v is None or old_v is None:
        return None
    if abs(old_v) < 1e-9:
        return None
    return ((new_v - old_v) / abs(old_v)) * 100.0


def _format_num(v: float | None) -> str:
    if v is None:
        return "n/a"
    av = abs(v)
    if av >= 1_000_000_000:
        return f"{v / 1_000_000_000:.2f}B"
    if av >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if av >= 1_000:
        return f"{v / 1_000:.1f}K"
    return f"{v:.2f}"


def _doc_risk_hits(text: str) -> list[str]:
    s = (text or "").lower()
    hits: list[str] = []
    patterns = [
        ("going concern", r"\bgoing concern\b"),
        ("material weakness", r"\bmaterial weakness\b"),
        ("debt covenant", r"\bcovenant\b"),
        ("restructuring", r"\brestructuring\b"),
        ("impairment", r"\bimpairment\b"),
    ]
    for label, pat in patterns:
        if re.search(pat, s):
            hits.append(label)
    return hits


def _build_insight(symbol: str, docs: list[dict[str, Any]], facts: list[dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    budget = max(10_000, DEEP_TOTAL_CHARS_BUDGET)
    per_doc = max(2_000, DEEP_DOC_MAX_CHARS)
    consumed = 0
    evidence_docs: list[dict[str, Any]] = []
    risk_hits: set[str] = set()

    for d in docs:
        if consumed >= budget:
            break
        txt = _extract_doc_text(d)
        if not txt:
            continue
        clipped = txt[:per_doc]
        consumed += len(clipped)
        risk_hits.update(_doc_risk_hits(clipped))
        evidence_docs.append(
            {
                "doc_hash": d.get("doc_hash"),
                "doc_type": d.get("doc_type"),
                "title": d.get("title"),
                "published_at": d.get("published_at"),
                "source_url": d.get("source_url"),
                "chars_used": len(clipped),
            }
        )

    rev_new, rev_old = _latest_two_concept_values(
        facts,
        ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"],
    )
    ni_new, ni_old = _latest_two_concept_values(
        facts,
        ["NetIncomeLoss", "ProfitLoss"],
    )
    cfo_latest = _latest_concept_value(
        facts,
        ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    )
    equity_latest = _latest_concept_value(
        facts,
        ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    )

    rev_delta = _pct_delta(rev_new, rev_old)
    ni_delta = _pct_delta(ni_new, ni_old)

    quality_signals: list[str] = []
    if rev_delta is not None:
        quality_signals.append(
            f"Revenue trend: {rev_delta:+.1f}% vs prior reported period (latest { _format_num(rev_new) })."
        )
    if ni_delta is not None:
        quality_signals.append(
            f"Net income trend: {ni_delta:+.1f}% vs prior reported period (latest { _format_num(ni_new) })."
        )
    if cfo_latest is not None:
        quality_signals.append(f"Latest operating cash flow: {_format_num(cfo_latest)}.")
    if equity_latest is not None:
        quality_signals.append(f"Latest book equity: {_format_num(equity_latest)}.")

    risk_flags: list[str] = []
    if ni_new is not None and ni_new < 0:
        risk_flags.append("Latest reported net income is negative.")
    if cfo_latest is not None and cfo_latest < 0:
        risk_flags.append("Latest operating cash flow is negative.")
    if equity_latest is not None and equity_latest < 0:
        risk_flags.append("Latest reported equity is negative.")
    for h in sorted(risk_hits):
        risk_flags.append(f"Filing text mentions: {h}.")
    if not docs:
        risk_flags.append("No filing narrative available in latest sample.")
    if not facts:
        risk_flags.append("No structured facts available in latest sample.")

    summary_parts = [
        f"{symbol} deep-dive uses {len(evidence_docs)} filing documents and {len(facts)} fact rows.",
    ]
    if quality_signals:
        summary_parts.append(quality_signals[0])
    if len(quality_signals) > 1:
        summary_parts.append(quality_signals[1])
    if risk_flags:
        summary_parts.append(f"Key risk: {risk_flags[0]}")
    summary = " ".join(summary_parts)

    insight = {
        "symbol": symbol,
        "generated_at": _now_iso(),
        "summary": summary,
        "quality_signals": quality_signals,
        "risk_flags": risk_flags,
        "methodology": [
            "Structured fact trend checks (revenue, earnings, cash flow, equity).",
            "Narrative risk scan across latest filing text.",
            "Deterministic scoring and evidence-linked summary output.",
        ],
    }
    evidence = {
        "docs": evidence_docs,
        "facts_rows": len(facts),
        "facts_sampled_concepts": sorted({str(r.get("concept") or "") for r in facts if r.get("concept")})[:80],
    }
    return summary, insight, evidence


def _upsert_insight(
    *,
    user_id: str,
    region: str,
    symbol: str,
    run_ref: str | None,
    status: str,
    summary_text: str | None,
    insight_json: dict[str, Any] | None,
    evidence_json: dict[str, Any] | None,
    docs_used: int,
    facts_rows: int,
    error: str | None,
) -> None:
    _ensure_deep_dive_table()
    now_iso = _now_iso()
    insight_id = uuid.uuid4().hex
    eng = get_engine()
    with eng.begin() as conn:
        if eng.dialect.name == "sqlite":
            conn.execute(
                text(
                    """
                    INSERT INTO analyst_deep_insights (
                      insight_id, user_id, region, symbol, status, run_ref, summary_text,
                      insight_json, evidence_json, docs_used, facts_rows, error, created_at, updated_at
                    )
                    VALUES (
                      :insight_id, :user_id, :region, :symbol, :status, :run_ref, :summary_text,
                      :insight_json, :evidence_json, :docs_used, :facts_rows, :error, :created_at, :updated_at
                    )
                    ON CONFLICT(user_id, region, symbol) DO UPDATE SET
                      insight_id=excluded.insight_id,
                      status=excluded.status,
                      run_ref=excluded.run_ref,
                      summary_text=excluded.summary_text,
                      insight_json=excluded.insight_json,
                      evidence_json=excluded.evidence_json,
                      docs_used=excluded.docs_used,
                      facts_rows=excluded.facts_rows,
                      error=excluded.error,
                      updated_at=excluded.updated_at
                    """
                ),
                {
                    "insight_id": insight_id,
                    "user_id": user_id,
                    "region": region,
                    "symbol": symbol,
                    "status": status,
                    "run_ref": run_ref,
                    "summary_text": summary_text,
                    "insight_json": _json_dumps(insight_json or {}),
                    "evidence_json": _json_dumps(evidence_json or {}),
                    "docs_used": int(docs_used),
                    "facts_rows": int(facts_rows),
                    "error": (error or None),
                    "created_at": now_iso,
                    "updated_at": now_iso,
                },
            )
            return

        conn.execute(
            text(
                """
                INSERT INTO analyst_deep_insights (
                  insight_id, user_id, region, symbol, status, run_ref, summary_text,
                  insight_json, evidence_json, docs_used, facts_rows, error, created_at, updated_at
                )
                VALUES (
                  :insight_id, :user_id, :region, :symbol, :status, :run_ref, :summary_text,
                  CAST(:insight_json AS jsonb), CAST(:evidence_json AS jsonb), :docs_used, :facts_rows, :error, now(), now()
                )
                ON CONFLICT(user_id, region, symbol) DO UPDATE SET
                  insight_id=EXCLUDED.insight_id,
                  status=EXCLUDED.status,
                  run_ref=EXCLUDED.run_ref,
                  summary_text=EXCLUDED.summary_text,
                  insight_json=EXCLUDED.insight_json,
                  evidence_json=EXCLUDED.evidence_json,
                  docs_used=EXCLUDED.docs_used,
                  facts_rows=EXCLUDED.facts_rows,
                  error=EXCLUDED.error,
                  updated_at=now()
                """
            ),
            {
                "insight_id": insight_id,
                "user_id": user_id,
                "region": region,
                "symbol": symbol,
                "status": status,
                "run_ref": run_ref,
                "summary_text": summary_text,
                "insight_json": _json_dumps(insight_json or {}),
                "evidence_json": _json_dumps(evidence_json or {}),
                "docs_used": int(docs_used),
                "facts_rows": int(facts_rows),
                "error": (error or None),
            },
        )


def run_analyst_deep_dive(
    *,
    user_id: str | None,
    region: str | None,
    symbols: list[str] | None = None,
    top_n: int | None = None,
    run_ref: str | None = None,
    changed_only: bool | None = None,
    max_symbols: int | None = None,
    runtime_budget_seconds: int | None = None,
) -> dict[str, Any]:
    _ensure_deep_dive_table()
    uid = normalize_user_id(user_id)
    reg = (region or "us").strip().lower() or "us"

    requested = [str(s or "").upper().strip() for s in (symbols or []) if str(s or "").strip()]
    use_changed_only = DEEP_CHANGED_ONLY_DEFAULT if changed_only is None else bool(changed_only)
    top_n_eff = max(1, int(top_n or DEEP_DEFAULT_TOP_N))
    max_symbols_eff = int(max_symbols if max_symbols is not None else DEEP_MAX_SYMBOLS)
    runtime_budget_eff = int(runtime_budget_seconds if runtime_budget_seconds is not None else DEEP_RUNTIME_BUDGET_SECONDS)
    runtime_budget_eff = max(0, runtime_budget_eff)

    if requested:
        syms = list(dict.fromkeys(requested))
    else:
        if use_changed_only:
            syms = _load_changed_symbols(top_n=top_n_eff, region=reg, user_id=uid)
            if not syms:
                # Cold-start or no meaningful movement: fall back to top ranked.
                syms = _load_ranked_symbols(top_n=top_n_eff, region=reg, user_id=uid)
        else:
            syms = _load_ranked_symbols(top_n=top_n_eff, region=reg, user_id=uid)

    if max_symbols_eff > 0:
        syms = syms[: max(1, max_symbols_eff)]

    if not syms:
        return {
            "ok": True,
            "status": "complete",
            "region": reg,
            "user_id": uid,
            "changed_only": use_changed_only,
            "max_symbols": max_symbols_eff,
            "runtime_budget_seconds": runtime_budget_eff,
            "symbols_total": 0,
            "symbols_selected": 0,
            "processed": 0,
            "errors": 0,
            "skipped_budget": 0,
            "run_ref": run_ref,
        }

    processed = 0
    errors = 0
    skipped_budget = 0
    max_docs = max(1, min(int(DEEP_MAX_DOCS), 25))
    started = time.monotonic()
    for sym in syms:
        if runtime_budget_eff > 0 and (time.monotonic() - started) >= float(runtime_budget_eff):
            skipped_budget += 1
            continue
        try:
            docs = _fetch_docs(sym, max_docs=max_docs)
            facts = _fetch_facts(sym, max_rows=DEEP_FACTS_MAX_ROWS)
            summary, insight, evidence = _build_insight(sym, docs, facts)
            _upsert_insight(
                user_id=uid,
                region=reg,
                symbol=sym,
                run_ref=run_ref,
                status="complete",
                summary_text=summary,
                insight_json=insight,
                evidence_json=evidence,
                docs_used=len(evidence.get("docs") or []),
                facts_rows=int(evidence.get("facts_rows") or 0),
                error=None,
            )
            processed += 1
        except Exception as e:
            errors += 1
            log.exception("Deep dive failed symbol=%s err=%s", sym, e)
            _upsert_insight(
                user_id=uid,
                region=reg,
                symbol=sym,
                run_ref=run_ref,
                status="error",
                summary_text=None,
                insight_json={"symbol": sym, "error": str(e)},
                evidence_json={},
                docs_used=0,
                facts_rows=0,
                error=str(e)[:500],
            )

    return {
        "ok": True,
        "status": "complete",
        "region": reg,
        "user_id": uid,
        "changed_only": use_changed_only,
        "max_symbols": max_symbols_eff,
        "runtime_budget_seconds": runtime_budget_eff,
        "symbols_total": len(syms),
        "symbols_selected": len(syms),
        "processed": processed,
        "errors": errors,
        "skipped_budget": skipped_budget,
        "run_ref": run_ref,
    }


def get_latest_deep_insight(
    *,
    symbol: str,
    user_id: str | None,
    region: str | None,
) -> dict[str, Any] | None:
    _ensure_deep_dive_table()
    sym = (symbol or "").upper().strip()
    if not sym:
        return None
    uid = normalize_user_id(user_id)
    reg = (region or "us").strip().lower() or "us"
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_deep_insights
                WHERE user_id = :uid
                  AND region = :region
                  AND symbol = :sym
                LIMIT 1
                """
            ),
            {"uid": uid, "region": reg, "sym": sym},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    out["insight_json"] = _json_loads(out.get("insight_json"), {})
    out["evidence_json"] = _json_loads(out.get("evidence_json"), {})
    return out


def list_latest_deep_insights(
    *,
    user_id: str | None,
    region: str | None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    _ensure_deep_dive_table()
    uid = normalize_user_id(user_id)
    reg = (region or "us").strip().lower() or "us"
    lim = max(1, min(int(limit), 200))
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_deep_insights
                WHERE user_id = :uid
                  AND region = :region
                ORDER BY updated_at DESC
                LIMIT :lim
                """
            ),
            {"uid": uid, "region": reg, "lim": lim},
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["insight_json"] = _json_loads(d.get("insight_json"), {})
        d["evidence_json"] = _json_loads(d.get("evidence_json"), {})
        out.append(d)
    return out
