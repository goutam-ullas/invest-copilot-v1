from fastapi import APIRouter, Depends
from sqlalchemy import text
from datetime import datetime, timezone

from ..core.auth import require_api_key
from ..db import get_engine

router = APIRouter(prefix="/health", tags=["health"])

@router.get("")
def health_root():
    return {
        "ok": True,
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "service": "invest-copilot-api",
    }

@router.get("/db", dependencies=[Depends(require_api_key)])
def debug_db():
    engine = get_engine()
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT
              current_database() AS db,
              current_schema() AS schema,
              current_setting('search_path') AS search_path
        """)).mappings().one()

        tables = conn.execute(text("""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN ('screen_results','universe_us','universe_india')
            ORDER BY table_name
        """)).mappings().all()

    return {"connection": dict(row), "public_tables_found": [dict(t) for t in tables]}
