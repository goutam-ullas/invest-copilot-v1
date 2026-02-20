from __future__ import annotations

from sqlalchemy import text
from ..db import get_engine
from ..integrations.openai_client import get_openai_client
from ..core.user_scope import normalize_user_id

SYSTEM = """You are Invest Copilot.
You produce practical, risk-aware investment analysis.
Be explicit about assumptions and data freshness.
If data is missing, say what is missing and propose next steps.
No financial guarantees.
"""


def _table_has_column(table: str, column: str) -> bool:
    engine = get_engine()
    with engine.connect() as conn:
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


def _fetch_latest_screen_results(
    limit: int = 25,
    region: str | None = None,
    user_id: str | None = None,
) -> dict:
    engine = get_engine()
    has_region = _table_has_column("screen_results", "region")
    has_user = _table_has_column("screen_results", "user_id")
    where_latest: list[str] = []
    where_rows: list[str] = []
    if region and has_region:
        where_latest.append("region = :region")
        where_rows.append("sr.region = :region")
    if has_user:
        where_latest.append("user_id = :user_id")
        where_rows.append("sr.user_id = :user_id")
    where_latest_sql = ("WHERE " + " AND ".join(where_latest)) if where_latest else ""
    where_rows_sql = ("WHERE " + " AND ".join(where_rows)) if where_rows else ""
    params: dict[str, object] = {
        "limit": int(limit),
        "region": region,
        "user_id": normalize_user_id(user_id),
    }
    sql = text(
        f"""
        WITH latest AS (
            SELECT MAX(run_ts) AS run_ts
            FROM screen_results
            {where_latest_sql}
        )
        SELECT sr.*
        FROM screen_results sr
        JOIN latest ON sr.run_ts = latest.run_ts
        {where_rows_sql}
        ORDER BY sr.score_total DESC
        LIMIT :limit
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, params).mappings().all()

    run_ts = rows[0]["run_ts"].isoformat() if rows else None
    return {"run_ts": run_ts, "rows": [dict(r) for r in rows]}

def ask_advisor(question: str, top_n: int = 10, region: str | None = "us", user_id: str | None = None) -> dict:
    context = _fetch_latest_screen_results(
        limit=max(10, top_n),
        region=region,
        user_id=user_id,
    )

    client = get_openai_client()

    # Responses API (simple non-streaming)
    resp = client.responses.create(
        model="gpt-5-mini",
        input=[
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": (
                    f"User question:\n{question}\n\n"
                    f"Latest screener context (top rows):\n{context}\n\n"
                    "Answer the user. If you reference specific symbols from context, mention them."
                ),
            },
        ],
    )

    # Most SDKs expose a convenience text field (varies by version),
    # but this pattern is safe:
    answer_text = getattr(resp, "output_text", None) or str(resp)

    return {
        "ok": True,
        "answer": answer_text,
        "context": {
            "run_ts": context["run_ts"],
            "top_symbols": [r["symbol"] for r in context["rows"][: min(top_n, len(context["rows"]))]],
            "citations": [],
        },
    }
