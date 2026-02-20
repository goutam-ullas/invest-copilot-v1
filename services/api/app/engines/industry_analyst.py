from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import bindparam, text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import require_table


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _table_has_column(table: str, column: str) -> bool:
    engine = get_engine()
    with engine.connect() as conn:
        try:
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
        except Exception:
            return False


def _ensure_tables() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS industry_analyst_runs (
                  run_ts TIMESTAMPTZ PRIMARY KEY,
                  user_id TEXT NOT NULL,
                  region TEXT NOT NULL DEFAULT 'us',
                  status TEXT NOT NULL,
                  source_screener_run_ts TIMESTAMPTZ NULL,
                  source_analyst_run_ts TIMESTAMPTZ NULL,
                  industries_total INTEGER NOT NULL DEFAULT 0,
                  industries_written INTEGER NOT NULL DEFAULT 0,
                  error TEXT NULL,
                  breakdown_json JSONB NULL,
                  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                  completed_at TIMESTAMPTZ NULL,
                  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS industry_analyst_insights (
                  run_ts TIMESTAMPTZ NOT NULL,
                  user_id TEXT NOT NULL,
                  region TEXT NOT NULL DEFAULT 'us',
                  sector TEXT NULL,
                  industry TEXT NULL,
                  symbols_count INTEGER NOT NULL DEFAULT 0,
                  avg_score DOUBLE PRECISION NULL,
                  avg_conviction DOUBLE PRECISION NULL,
                  avg_upside_pct DOUBLE PRECISION NULL,
                  positive_ratio DOUBLE PRECISION NULL,
                  negative_ratio DOUBLE PRECISION NULL,
                  stance TEXT NOT NULL,
                  summary TEXT NOT NULL,
                  top_symbols_json JSONB NULL,
                  metrics_json JSONB NULL,
                  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                  PRIMARY KEY (run_ts, user_id, region, industry, sector)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_industry_analyst_insights_latest
                ON industry_analyst_insights (region, user_id, run_ts DESC)
                """
            )
        )


def _latest_run_ts(table: str, *, region: str, user_id: str) -> datetime | None:
    has_region = _table_has_column(table, "region")
    has_user = _table_has_column(table, "user_id")
    where = []
    params: dict[str, Any] = {}
    if has_region:
        where.append("region = :region")
        params["region"] = region
    if has_user:
        where.append("user_id = :user_id")
        params["user_id"] = user_id
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    sql = f"SELECT MAX(run_ts) AS run_ts FROM {table} {where_sql}"
    with get_engine().connect() as conn:
        row = conn.execute(text(sql), params).mappings().first()
    return row.get("run_ts") if row and row.get("run_ts") else None


def _load_screen_rows(
    *,
    run_ts: datetime,
    region: str,
    user_id: str,
    top_n: int,
) -> list[dict[str, Any]]:
    has_region = _table_has_column("screen_results", "region")
    has_user = _table_has_column("screen_results", "user_id")
    has_industry = _table_has_column("screen_results", "industry")
    where = ["run_ts = :run_ts"]
    params: dict[str, Any] = {"run_ts": run_ts, "lim": int(top_n)}
    if has_region:
        where.append("region = :region")
        params["region"] = region
    if has_user:
        where.append("user_id = :user_id")
        params["user_id"] = user_id
    industry_expr = "industry" if has_industry else "NULL AS industry"
    sql = text(
        f"""
        SELECT symbol, sector, {industry_expr}, score_total
        FROM screen_results
        WHERE {' AND '.join(where)}
        ORDER BY score_total DESC NULLS LAST, symbol ASC
        LIMIT :lim
        """
    )
    with get_engine().connect() as conn:
        rows = conn.execute(sql, params).mappings().all()
    return [dict(r) for r in rows if r.get("symbol")]


def _load_analyst_rows_by_symbol(
    *,
    run_ts: datetime,
    symbols: list[str],
    region: str,
    user_id: str,
) -> dict[str, dict[str, Any]]:
    if not symbols:
        return {}
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    where = ["run_ts = :run_ts", "symbol IN :syms"]
    params: dict[str, Any] = {"run_ts": run_ts, "syms": symbols}
    if has_region:
        where.append("region = :region")
        params["region"] = region
    if has_user:
        where.append("user_id = :user_id")
        params["user_id"] = user_id
    sql = text(
        f"""
        SELECT symbol, analyst_view, conviction, upside_pct
        FROM analyst_rankings
        WHERE {' AND '.join(where)}
        """
    ).bindparams(bindparam("syms", expanding=True))
    with get_engine().connect() as conn:
        rows = conn.execute(sql, params).mappings().all()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        sym = str(row.get("symbol") or "").upper().strip()
        if sym:
            out[sym] = dict(row)
    return out


def _to_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return float(sum(values) / len(values))


def _build_industry_summary(group: dict[str, Any]) -> str:
    stance = str(group.get("stance") or "mixed").upper()
    label = str(group.get("industry") or group.get("sector") or "Unknown")
    symbols_count = int(group.get("symbols_count") or 0)
    avg_score = group.get("avg_score")
    avg_conviction = group.get("avg_conviction")
    positive_ratio = group.get("positive_ratio")
    negative_ratio = group.get("negative_ratio")
    parts = [f"{label}: {stance} setup across {symbols_count} symbols."]
    if avg_score is not None:
        parts.append(f"Avg screener score {avg_score:.1f}.")
    if avg_conviction is not None:
        parts.append(f"Avg analyst conviction {avg_conviction:.1f}.")
    if positive_ratio is not None and negative_ratio is not None:
        parts.append(f"POS {positive_ratio*100:.0f}% vs NEG {negative_ratio*100:.0f}%.")
    return " ".join(parts)


def run_industry_analyst_latest(
    *,
    region: str | None = None,
    user_id: str | None = None,
    top_n: int | None = 500,
    min_symbols_per_industry: int = 3,
) -> dict[str, Any]:
    require_table("screen_results")
    require_table("analyst_rankings")
    _ensure_tables()

    reg = (region or "us").strip().lower() or "us"
    uid = normalize_user_id(user_id or "default")
    lim = max(20, min(int(top_n or 500), 5000))
    min_syms = max(1, min(int(min_symbols_per_industry or 3), 20))

    screener_run_ts = _latest_run_ts("screen_results", region=reg, user_id=uid)
    analyst_run_ts = _latest_run_ts("analyst_rankings", region=reg, user_id=uid)
    if not screener_run_ts:
        return {"ok": False, "error": "no_screen_results_for_region"}
    if not analyst_run_ts:
        return {"ok": False, "error": "no_analyst_rankings_for_region"}

    run_ts = _now_utc()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO industry_analyst_runs (
                  run_ts, user_id, region, status, source_screener_run_ts, source_analyst_run_ts,
                  industries_total, industries_written, error, breakdown_json, started_at, updated_at
                ) VALUES (
                  :run_ts, :user_id, :region, 'running', :screener_run_ts, :analyst_run_ts,
                  0, 0, NULL, CAST(:breakdown_json AS jsonb), now(), now()
                )
                """
            ),
            {
                "run_ts": run_ts,
                "user_id": uid,
                "region": reg,
                "screener_run_ts": screener_run_ts,
                "analyst_run_ts": analyst_run_ts,
                "breakdown_json": json.dumps({}, ensure_ascii=True),
            },
        )

    try:
        screen_rows = _load_screen_rows(run_ts=screener_run_ts, region=reg, user_id=uid, top_n=lim)
        symbols = [str(r.get("symbol") or "").upper().strip() for r in screen_rows if r.get("symbol")]
        analyst_by_symbol = _load_analyst_rows_by_symbol(
            run_ts=analyst_run_ts,
            symbols=symbols,
            region=reg,
            user_id=uid,
        )

        grouped: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "sector": None,
                "industry": None,
                "symbols": [],
                "scores": [],
                "convictions": [],
                "upsides": [],
                "pos": 0,
                "neg": 0,
            }
        )

        for row in screen_rows:
            symbol = str(row.get("symbol") or "").upper().strip()
            if not symbol:
                continue
            sector = str(row.get("sector") or "Unknown").strip() or "Unknown"
            industry_raw = str(row.get("industry") or "").strip()
            industry = industry_raw or None
            key = f"industry::{industry}" if industry else f"sector::{sector}"

            g = grouped[key]
            g["sector"] = sector
            g["industry"] = industry
            g["symbols"].append(symbol)
            score = _to_float(row.get("score_total"))
            if score is not None:
                g["scores"].append(score)

            a = analyst_by_symbol.get(symbol) or {}
            conviction = _to_float(a.get("conviction"))
            if conviction is not None:
                g["convictions"].append(conviction)
            upside = _to_float(a.get("upside_pct"))
            if upside is not None:
                g["upsides"].append(upside)
            view = str(a.get("analyst_view") or "").upper()
            if view == "POSITIVE":
                g["pos"] += 1
            elif view == "NEGATIVE":
                g["neg"] += 1

        insights: list[dict[str, Any]] = []
        for _, g in grouped.items():
            symbols_list = [s for s in g["symbols"] if s]
            if len(symbols_list) < min_syms:
                continue
            symbols_count = len(symbols_list)
            avg_score = _avg(g["scores"])
            avg_conviction = _avg(g["convictions"])
            avg_upside = _avg(g["upsides"])
            positive_ratio = (g["pos"] / symbols_count) if symbols_count else 0.0
            negative_ratio = (g["neg"] / symbols_count) if symbols_count else 0.0

            if positive_ratio >= 0.45 and negative_ratio <= 0.20:
                stance = "positive"
            elif negative_ratio >= 0.35:
                stance = "negative"
            else:
                stance = "mixed"

            top_symbols = symbols_list[:8]
            insight = {
                "sector": g["sector"],
                "industry": g["industry"] or "",
                "symbols_count": symbols_count,
                "avg_score": avg_score,
                "avg_conviction": avg_conviction,
                "avg_upside_pct": avg_upside,
                "positive_ratio": positive_ratio,
                "negative_ratio": negative_ratio,
                "stance": stance,
                "top_symbols_json": top_symbols,
            }
            insight["summary"] = _build_industry_summary(insight)
            insights.append(insight)

        insights.sort(
            key=lambda r: (
                2 if str(r.get("stance")) == "positive" else (0 if str(r.get("stance")) == "negative" else 1),
                float(r.get("avg_score") or 0.0),
                float(r.get("avg_conviction") or 0.0),
            ),
            reverse=True,
        )

        with get_engine().begin() as conn:
            conn.execute(
                text("DELETE FROM industry_analyst_insights WHERE run_ts = :run_ts AND user_id = :user_id AND region = :region"),
                {"run_ts": run_ts, "user_id": uid, "region": reg},
            )
            for r in insights:
                conn.execute(
                    text(
                        """
                        INSERT INTO industry_analyst_insights (
                          run_ts, user_id, region, sector, industry, symbols_count,
                          avg_score, avg_conviction, avg_upside_pct, positive_ratio, negative_ratio,
                          stance, summary, top_symbols_json, metrics_json, created_at
                        ) VALUES (
                          :run_ts, :user_id, :region, :sector, :industry, :symbols_count,
                          :avg_score, :avg_conviction, :avg_upside_pct, :positive_ratio, :negative_ratio,
                          :stance, :summary, CAST(:top_symbols_json AS jsonb), CAST(:metrics_json AS jsonb), now()
                        )
                        """
                    ),
                    {
                        "run_ts": run_ts,
                        "user_id": uid,
                        "region": reg,
                        "sector": str(r.get("sector") or "Unknown"),
                        "industry": str(r.get("industry") or ""),
                        "symbols_count": int(r.get("symbols_count") or 0),
                        "avg_score": r.get("avg_score"),
                        "avg_conviction": r.get("avg_conviction"),
                        "avg_upside_pct": r.get("avg_upside_pct"),
                        "positive_ratio": r.get("positive_ratio"),
                        "negative_ratio": r.get("negative_ratio"),
                        "stance": r.get("stance"),
                        "summary": r.get("summary"),
                        "top_symbols_json": json.dumps(r.get("top_symbols_json") or [], ensure_ascii=True),
                        "metrics_json": json.dumps(
                            {
                                "source_screener_run_ts": str(screener_run_ts),
                                "source_analyst_run_ts": str(analyst_run_ts),
                            },
                            ensure_ascii=True,
                        ),
                    },
                )
            breakdown = {
                "top_n": lim,
                "min_symbols_per_industry": min_syms,
                "symbols_considered": len(symbols),
                "industries_total": len(grouped),
                "industries_written": len(insights),
                "source_screener_run_ts": str(screener_run_ts),
                "source_analyst_run_ts": str(analyst_run_ts),
            }
            conn.execute(
                text(
                    """
                    UPDATE industry_analyst_runs
                    SET status='complete',
                        industries_total=:industries_total,
                        industries_written=:industries_written,
                        error=NULL,
                        breakdown_json=CAST(:breakdown_json AS jsonb),
                        completed_at=now(),
                        updated_at=now()
                    WHERE run_ts=:run_ts
                    """
                ),
                {
                    "run_ts": run_ts,
                    "industries_total": int(len(grouped)),
                    "industries_written": int(len(insights)),
                    "breakdown_json": json.dumps(breakdown, ensure_ascii=True),
                },
            )
        return {
            "ok": True,
            "run_ts": run_ts.isoformat(),
            "region": reg,
            "user_id": uid,
            "status": "complete",
            "industries_total": len(grouped),
            "industries_written": len(insights),
            "source_screener_run_ts": str(screener_run_ts),
            "source_analyst_run_ts": str(analyst_run_ts),
        }
    except Exception as e:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE industry_analyst_runs
                    SET status='failed',
                        error=:error,
                        completed_at=now(),
                        updated_at=now()
                    WHERE run_ts=:run_ts
                    """
                ),
                {"run_ts": run_ts, "error": str(e)},
            )
        raise


def get_latest_industry_analyst_meta(
    *,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any] | None:
    _ensure_tables()
    reg = (region or "us").strip().lower() or "us"
    uid = normalize_user_id(user_id or "default")
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT run_ts, user_id, region, status, source_screener_run_ts, source_analyst_run_ts,
                       industries_total, industries_written, error, breakdown_json,
                       started_at, completed_at, updated_at
                FROM industry_analyst_runs
                WHERE region=:region AND user_id=:user_id
                ORDER BY run_ts DESC
                LIMIT 1
                """
            ),
            {"region": reg, "user_id": uid},
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    bj = out.get("breakdown_json")
    if isinstance(bj, str):
        try:
            out["breakdown_json"] = json.loads(bj)
        except Exception:
            out["breakdown_json"] = {}
    elif not isinstance(bj, dict):
        out["breakdown_json"] = {}
    return out


def list_latest_industry_insights(
    *,
    region: str | None = None,
    user_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    _ensure_tables()
    reg = (region or "us").strip().lower() or "us"
    uid = normalize_user_id(user_id or "default")
    lim = max(1, min(int(limit or 50), 500))
    meta = get_latest_industry_analyst_meta(region=reg, user_id=uid)
    if not meta or not meta.get("run_ts"):
        return []
    rt = meta.get("run_ts")
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT run_ts, user_id, region, sector, industry, symbols_count, avg_score, avg_conviction,
                       avg_upside_pct, positive_ratio, negative_ratio, stance, summary,
                       top_symbols_json, metrics_json, created_at
                FROM industry_analyst_insights
                WHERE run_ts=:run_ts AND region=:region AND user_id=:user_id
                ORDER BY symbols_count DESC, avg_score DESC NULLS LAST
                LIMIT :lim
                """
            ),
            {"run_ts": rt, "region": reg, "user_id": uid, "lim": lim},
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for row in rows:
        rec = dict(row)
        if str(rec.get("industry") or "") == "":
            rec["industry"] = None
        for key in ("top_symbols_json", "metrics_json"):
            val = rec.get(key)
            if isinstance(val, str):
                try:
                    rec[key] = json.loads(val)
                except Exception:
                    rec[key] = [] if key == "top_symbols_json" else {}
            elif key == "top_symbols_json" and not isinstance(val, list):
                rec[key] = []
            elif key == "metrics_json" and not isinstance(val, dict):
                rec[key] = {}
        out.append(rec)
    return out
