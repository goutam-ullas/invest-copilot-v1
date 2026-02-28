# app/engines/knowledge_base.py
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------
KNOWLEDGE_BASE_ENABLED = os.getenv("KNOWLEDGE_BASE_ENABLED", "1").lower() in ("1", "true", "yes")
KNOWLEDGE_BASE_MAX_ENTRIES_PER_TYPE = int(os.getenv("KNOWLEDGE_BASE_MAX_ENTRIES_PER_TYPE", "5"))
KNOWLEDGE_BASE_LLM_UPDATES = os.getenv("KNOWLEDGE_BASE_LLM_UPDATES", "1").lower() in ("1", "true", "yes")

VALID_KNOWLEDGE_TYPES = frozenset({
    "mgmt_track_record",
    "earnings_pattern",
    "guidance_accuracy",
    "competitive_position",
    "capital_allocation",
    "key_risk",
    "industry_dynamic",
})

# Module-level import so tests can monkeypatch cleanly
try:
    from ..integrations.openai_llm import call_openai_json, LLMError
except ImportError:
    call_openai_json = None  # type: ignore[assignment]

    class LLMError(RuntimeError):  # type: ignore[no-redef]
        pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _today_str() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def _now_utc() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _json_loads_safe(val) -> object:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Core read functions
# ---------------------------------------------------------------------------

def get_knowledge(
    symbol: str,
    knowledge_types: list[str] | None = None,
) -> list[dict]:
    """
    Query company_knowledge for active (non-superseded, non-expired) entries.
    Optional filter by knowledge_types list.
    Order by confidence DESC, updated_at DESC.
    Returns list of dicts. Never raises.
    """
    if not KNOWLEDGE_BASE_ENABLED:
        return []
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    try:
        today = _today_str()
        eng = get_engine()
        with eng.connect() as conn:
            base_sql = """
                SELECT id, symbol, knowledge_type, content, confidence,
                       evidence_refs, valid_until, superseded, created_at, updated_at
                FROM company_knowledge
                WHERE symbol = :sym
                  AND (superseded = 0 OR superseded = false)
                  AND (valid_until IS NULL OR valid_until > :today)
            """
            params: dict = {"sym": sym, "today": today}

            if knowledge_types:
                placeholders = ", ".join(f":kt{i}" for i in range(len(knowledge_types)))
                base_sql += f" AND knowledge_type IN ({placeholders})"
                for i, kt in enumerate(knowledge_types):
                    params[f"kt{i}"] = kt

            base_sql += " ORDER BY confidence DESC, updated_at DESC"

            rows = conn.execute(text(base_sql), params).fetchall()
        result = []
        for row in rows:
            d = dict(row._mapping)
            d["evidence_refs"] = _json_loads_safe(d.get("evidence_refs"))
            result.append(d)
        return result
    except Exception as e:
        log.warning("get_knowledge(%s) failed: %s", symbol, e)
        return []


def format_for_context(knowledge_rows: list[dict]) -> str:
    """
    Pure function. Format knowledge entries as a compact string for LLM injection.
    Returns empty string if no rows.
    """
    if not knowledge_rows:
        return ""

    lines = ["=== Company Knowledge ==="]
    by_type: dict[str, list[dict]] = {}
    for row in knowledge_rows:
        by_type.setdefault(row["knowledge_type"], []).append(row)

    for ktype, rows in by_type.items():
        lines.append(f"\n{ktype.replace('_', ' ').title()}:")
        for row in rows[:3]:  # cap at 3 per type to limit tokens
            conf = float(row.get("confidence") or 0.7)
            conf_str = f" [confidence: {conf:.0%}]" if conf < 0.9 else ""
            lines.append(f"  - {row['content']}{conf_str}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core write functions
# ---------------------------------------------------------------------------

def upsert_knowledge(
    symbol: str,
    knowledge_type: str,
    content: str,
    confidence: float = 0.7,
    evidence_refs: dict | None = None,
    valid_until: str | None = None,
    conn=None,
) -> dict:
    """
    Insert or update a knowledge entry.

    If an active entry with same (symbol, knowledge_type) exists:
    - If content is similar (substring match): update confidence and updated_at → 'updated'
    - If content differs significantly: supersede old entry, insert new → 'superseded'
    If no existing active entry: insert new → 'created'

    Returns {"ok": True, "action": "created"|"updated"|"superseded"}.
    Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym or not content:
        return {"ok": False, "error": "missing symbol or content"}
    if knowledge_type not in VALID_KNOWLEDGE_TYPES:
        log.warning("upsert_knowledge: unknown type %s", knowledge_type)

    def _do(conn) -> dict:
        today = _today_str()
        now = _now_utc()
        is_sqlite = conn.engine.dialect.name == "sqlite"
        refs_json = json.dumps(evidence_refs) if evidence_refs else None

        # Find existing active entry for (symbol, knowledge_type)
        existing = conn.execute(text("""
            SELECT id, content FROM company_knowledge
            WHERE symbol = :sym
              AND knowledge_type = :kt
              AND (superseded = 0 OR superseded = false)
              AND (valid_until IS NULL OR valid_until > :today)
            ORDER BY updated_at DESC
            LIMIT 1
        """), {"sym": sym, "kt": knowledge_type, "today": today}).fetchone()

        if existing is None:
            # Insert new entry
            if is_sqlite:
                conn.execute(text("""
                    INSERT INTO company_knowledge
                      (symbol, knowledge_type, content, confidence, evidence_refs, valid_until,
                       superseded, created_at, updated_at)
                    VALUES (:sym, :kt, :content, :conf, :refs, :vu, 0, :now, :now)
                """), {
                    "sym": sym, "kt": knowledge_type, "content": content,
                    "conf": confidence, "refs": refs_json, "vu": valid_until, "now": now,
                })
            else:
                conn.execute(text("""
                    INSERT INTO company_knowledge
                      (symbol, knowledge_type, content, confidence, evidence_refs, valid_until,
                       superseded, created_at, updated_at)
                    VALUES (:sym, :kt, :content, :conf, :refs, :vu, false, now(), now())
                """), {
                    "sym": sym, "kt": knowledge_type, "content": content,
                    "conf": confidence, "refs": refs_json, "vu": valid_until,
                })
            return {"ok": True, "action": "created"}

        existing_id = existing[0]
        existing_content = str(existing[1] or "")

        # Similarity check: substring match (simple heuristic)
        content_lower = content.lower()
        existing_lower = existing_content.lower()
        is_similar = (content_lower in existing_lower or existing_lower in content_lower)

        if is_similar:
            # Update confidence and updated_at only
            if is_sqlite:
                conn.execute(text("""
                    UPDATE company_knowledge
                    SET confidence = :conf, updated_at = :now
                    WHERE id = :eid
                """), {"conf": confidence, "now": now, "eid": existing_id})
            else:
                conn.execute(text("""
                    UPDATE company_knowledge
                    SET confidence = :conf, updated_at = now()
                    WHERE id = :eid
                """), {"conf": confidence, "eid": existing_id})
            return {"ok": True, "action": "updated"}
        else:
            # Supersede old, insert new
            if is_sqlite:
                conn.execute(text("""
                    UPDATE company_knowledge SET superseded = 1, updated_at = :now
                    WHERE id = :eid
                """), {"now": now, "eid": existing_id})
                conn.execute(text("""
                    INSERT INTO company_knowledge
                      (symbol, knowledge_type, content, confidence, evidence_refs, valid_until,
                       superseded, created_at, updated_at)
                    VALUES (:sym, :kt, :content, :conf, :refs, :vu, 0, :now, :now)
                """), {
                    "sym": sym, "kt": knowledge_type, "content": content,
                    "conf": confidence, "refs": refs_json, "vu": valid_until, "now": now,
                })
            else:
                conn.execute(text("""
                    UPDATE company_knowledge SET superseded = true, updated_at = now()
                    WHERE id = :eid
                """), {"eid": existing_id})
                conn.execute(text("""
                    INSERT INTO company_knowledge
                      (symbol, knowledge_type, content, confidence, evidence_refs, valid_until,
                       superseded, created_at, updated_at)
                    VALUES (:sym, :kt, :content, :conf, :refs, :vu, false, now(), now())
                """), {
                    "sym": sym, "kt": knowledge_type, "content": content,
                    "conf": confidence, "refs": refs_json, "vu": valid_until,
                })
            return {"ok": True, "action": "superseded"}

    try:
        if conn is not None:
            return _do(conn)
        eng = get_engine()
        with eng.connect() as c:
            result = _do(c)
            c.commit()
        return result
    except Exception as e:
        log.warning("upsert_knowledge(%s, %s) failed: %s", sym, knowledge_type, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Earnings-driven knowledge update
# ---------------------------------------------------------------------------

def update_from_earnings(
    symbol: str,
    earnings_review_json: dict,
    conn,
) -> dict:
    """
    Called after each earnings review (from earnings_engine.py Phase 4A).
    Extracts and persists guidance_accuracy entries, and an earnings_pattern
    entry if enough history exists (LLM call).
    Returns {"ok": True, "entries_written": N}. Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "error": "missing symbol"}
    try:
        entries_written = 0

        actual_eps = earnings_review_json.get("actual_eps")
        estimated_eps = earnings_review_json.get("estimated_eps")
        guidance_delta = earnings_review_json.get("guidance_delta", "unknown")
        surprise_pct = earnings_review_json.get("eps_surprise_pct")
        period = earnings_review_json.get("period", "Q")

        # earnings_engine stores eps_surprise_pct as percentage scale (e.g., 25.0 = 25%)
        if surprise_pct is not None:
            surprise_pct = float(surprise_pct)
        surprise_pct_pct = surprise_pct  # in percentage units

        # 1. Guidance accuracy entry (hard data, high confidence)
        # Only write if surprise is meaningful: >5% beat or miss
        if surprise_pct_pct is not None and abs(surprise_pct_pct) > 5.0:
            if surprise_pct_pct > 0:
                beat_miss = f"beat by {surprise_pct_pct:.1f}%"
            else:
                beat_miss = f"missed by {abs(surprise_pct_pct):.1f}%"
            content = f"{period}: EPS {beat_miss} vs consensus. Guidance {guidance_delta}."
            evidence_refs = {
                "source": "earnings_review",
                "actual_eps": actual_eps,
                "guidance_delta": guidance_delta,
            }
            result = upsert_knowledge(
                sym, "guidance_accuracy", content,
                confidence=0.95,
                evidence_refs=evidence_refs,
                conn=conn,
            )
            if result.get("ok"):
                entries_written += 1

        # 2. Earnings pattern via LLM (if 3+ earnings events exist)
        if KNOWLEDGE_BASE_LLM_UPDATES and call_openai_json is not None:
            try:
                history_rows = conn.execute(text("""
                    SELECT review_json FROM earnings_events
                    WHERE symbol = :sym AND review_json IS NOT NULL
                    ORDER BY report_date DESC
                    LIMIT 4
                """), {"sym": sym}).fetchall()

                if len(history_rows) >= 3:
                    history_texts = []
                    for hr in history_rows:
                        rj = _json_loads_safe(hr[0]) or {}
                        if isinstance(rj, dict):
                            history_texts.append(
                                f"EPS {rj.get('eps_beat_miss','?')}, "
                                f"guidance {rj.get('guidance_delta','?')}, "
                                f"impact {rj.get('thesis_impact_reasoning','?')}"
                            )

                    if history_texts:
                        system = (
                            "You are a buy-side equity analyst. Summarize earnings quality "
                            "and management communication style in one sentence based on the "
                            "provided history. Be specific and quantitative if possible."
                        )
                        user = (
                            f"Earnings history for {sym} (most recent first):\n"
                            + "\n".join(f"- {t}" for t in history_texts)
                            + "\n\nReturn JSON: {\"pattern\": \"one sentence summary\"}"
                        )
                        llm_out = call_openai_json(system, user, {"pattern": "string"})
                        pattern = str(llm_out.get("pattern") or "").strip()
                        if pattern:
                            result = upsert_knowledge(
                                sym, "earnings_pattern", pattern,
                                confidence=0.75,
                                evidence_refs={"source": "earnings_llm_summary", "n_quarters": len(history_rows)},
                                conn=conn,
                            )
                            if result.get("ok"):
                                entries_written += 1
            except Exception as e:
                log.warning("update_from_earnings: LLM pattern extraction failed for %s: %s", sym, e)

        return {"ok": True, "entries_written": entries_written}

    except Exception as e:
        log.warning("update_from_earnings(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Analyst-driven knowledge update
# ---------------------------------------------------------------------------

def update_from_analyst(
    symbol: str,
    analyst_output: dict,
    conn,
) -> dict:
    """
    Called after each analyst run for active_coverage symbols.
    Extracts key_risk and competitive_position insights from analyst output.
    Returns {"ok": True, "entries_written": N}. Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "error": "missing symbol"}
    try:
        entries_written = 0

        # 1. Primary risk from analyst_output
        primary_risk = str(analyst_output.get("primary_risk") or "").strip()
        if primary_risk:
            result = upsert_knowledge(
                sym, "key_risk", primary_risk,
                confidence=0.6,
                evidence_refs={"source": "analyst_run"},
                conn=conn,
            )
            if result.get("ok"):
                entries_written += 1

        # 2. Bear risk from debate output (Phase 7A)
        debate = analyst_output.get("debate") or {}
        if isinstance(debate, dict):
            bear = debate.get("bear") or {}
            if isinstance(bear, dict):
                bear_risks = bear.get("key_risks") or []
                if bear_risks and isinstance(bear_risks, list):
                    top_bear = str(bear_risks[0]).strip()
                    if top_bear:
                        result = upsert_knowledge(
                            sym, "key_risk", top_bear,
                            confidence=0.65,
                            evidence_refs={"source": "debate_bear"},
                            conn=conn,
                        )
                        if result.get("ok"):
                            entries_written += 1

        # 3. Competitive position via LLM (only if competitive mention present)
        if KNOWLEDGE_BASE_LLM_UPDATES and call_openai_json is not None:
            net_thesis = str(analyst_output.get("net_thesis") or analyst_output.get("thesis") or "")
            if "competi" in net_thesis.lower() and len(net_thesis) > 50:
                try:
                    system = (
                        "You are a buy-side equity analyst. Extract one concise sentence about "
                        "competitive position from the analyst note. If no competitive insight "
                        "is present, return null."
                    )
                    user = (
                        f"Analyst note for {sym}:\n{net_thesis[:2000]}\n\n"
                        'Return JSON: {"competitive_position": "one sentence or null"}'
                    )
                    llm_out = call_openai_json(
                        system, user,
                        {"competitive_position": "string or null"},
                    )
                    comp_pos = llm_out.get("competitive_position")
                    if comp_pos and str(comp_pos).strip().lower() not in ("null", "none", ""):
                        result = upsert_knowledge(
                            sym, "competitive_position", str(comp_pos).strip(),
                            confidence=0.65,
                            evidence_refs={"source": "analyst_llm"},
                            conn=conn,
                        )
                        if result.get("ok"):
                            entries_written += 1
                except Exception as e:
                    log.warning(
                        "update_from_analyst: competitive_position LLM failed for %s: %s", sym, e
                    )

        return {"ok": True, "entries_written": entries_written}

    except Exception as e:
        log.warning("update_from_analyst(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Expiry and summary
# ---------------------------------------------------------------------------

def expire_stale_knowledge(symbol: str, conn) -> int:
    """
    Mark superseded=1 for entries where valid_until < today.
    Returns count of expired entries. Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return 0
    try:
        today = _today_str()
        is_sqlite = conn.engine.dialect.name == "sqlite"
        now = _now_utc()

        if is_sqlite:
            result = conn.execute(text("""
                UPDATE company_knowledge
                SET superseded = 1, updated_at = :now
                WHERE symbol = :sym
                  AND valid_until IS NOT NULL
                  AND valid_until < :today
                  AND (superseded = 0 OR superseded = false)
            """), {"sym": sym, "today": today, "now": now})
        else:
            result = conn.execute(text("""
                UPDATE company_knowledge
                SET superseded = true, updated_at = now()
                WHERE symbol = :sym
                  AND valid_until IS NOT NULL
                  AND valid_until < :today
                  AND NOT superseded
            """), {"sym": sym, "today": today})

        return result.rowcount if hasattr(result, "rowcount") else 0
    except Exception as e:
        log.warning("expire_stale_knowledge(%s) failed: %s", symbol, e)
        return 0


def get_knowledge_summary(symbol: str) -> dict:
    """
    Return count of active entries by type, total entries, most recently updated.
    Used by routes for a quick knowledge status check. Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"symbol": sym, "total_active": 0, "by_type": {}, "last_updated": None}
    try:
        today = _today_str()
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT knowledge_type, COUNT(*) as cnt, MAX(updated_at) as last_upd
                FROM company_knowledge
                WHERE symbol = :sym
                  AND (superseded = 0 OR superseded = false)
                  AND (valid_until IS NULL OR valid_until > :today)
                GROUP BY knowledge_type
            """), {"sym": sym, "today": today}).fetchall()

        by_type: dict[str, int] = {}
        total = 0
        last_updated = None
        for row in rows:
            ktype = row[0]
            cnt = int(row[1])
            upd = str(row[2]) if row[2] else None
            by_type[ktype] = cnt
            total += cnt
            if upd and (last_updated is None or upd > last_updated):
                last_updated = upd

        return {
            "symbol": sym,
            "total_active": total,
            "by_type": by_type,
            "last_updated": last_updated,
        }
    except Exception as e:
        log.warning("get_knowledge_summary(%s) failed: %s", symbol, e)
        return {"symbol": sym, "total_active": 0, "by_type": {}, "last_updated": None}
