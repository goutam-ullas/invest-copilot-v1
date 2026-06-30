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
THESIS_MANAGER_ENABLED = os.getenv("THESIS_MANAGER_ENABLED", "1").lower() in ("1", "true", "yes")
THESIS_LLM_MODEL = os.getenv("THESIS_LLM_MODEL", "")

# Module-level import so tests can monkeypatch cleanly
try:
    from ..integrations.openai_llm import call_openai_json, LLMError
except ImportError:
    call_openai_json = None  # type: ignore[assignment]

    class LLMError(RuntimeError):  # type: ignore[no-redef]
        pass


# ---------------------------------------------------------------------------
# Schema hint for LLM
# ---------------------------------------------------------------------------
_THESIS_JSON_SCHEMA = {
    "thesis_statement": "string (1-2 sentence summary of the investment case)",
    "bull_case": {
        "narrative": "string",
        "key_assumptions": ["string", "string"],
        "probability": 0.30,
    },
    "base_case": {
        "narrative": "string",
        "key_assumptions": ["string", "string"],
        "probability": 0.55,
    },
    "bear_case": {
        "narrative": "string",
        "key_assumptions": ["string", "string"],
        "probability": 0.15,
    },
    "thesis_breakers": ["string", "string", "string"],
    "monitoring_signals": ["string", "string"],
    "key_risks": ["string", "string"],
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


def _validate_thesis_json(thesis_json: dict) -> bool:
    """Validate required keys and probability sum (must be 1.0 ± 0.05)."""
    required = {
        "thesis_statement", "bull_case", "base_case", "bear_case",
        "thesis_breakers", "monitoring_signals", "key_risks",
    }
    if not required.issubset(thesis_json.keys()):
        return False

    prob_sum = 0.0
    for case in ("bull_case", "base_case", "bear_case"):
        case_dict = thesis_json.get(case) or {}
        if not isinstance(case_dict, dict):
            return False
        if not all(k in case_dict for k in ("narrative", "key_assumptions", "probability")):
            return False
        prob_sum += float(case_dict.get("probability") or 0.0)

    return abs(prob_sum - 1.0) <= 0.05


def _normalize_probabilities(thesis_json: dict) -> None:
    """In-place: rescale bull/base/bear probabilities to sum to 1.0."""
    total = sum(
        float((thesis_json.get(c) or {}).get("probability") or 0.0)
        for c in ("bull_case", "base_case", "bear_case")
    )
    if total <= 0:
        return
    for c in ("bull_case", "base_case", "bear_case"):
        if isinstance(thesis_json.get(c), dict):
            thesis_json[c]["probability"] = round(
                float(thesis_json[c].get("probability", 0)) / total, 3
            )


# ---------------------------------------------------------------------------
# Core DB functions
# ---------------------------------------------------------------------------

def get_current_thesis(symbol: str, user_id: str, conn) -> dict | None:
    """
    Return the latest active thesis_versions row for (symbol, user_id), or None.
    Deserializes thesis_json before returning.
    """
    sym = (symbol or "").upper().strip()
    try:
        row = conn.execute(
            text("""
                SELECT id, symbol, user_id, region, version_number, view, conviction,
                       entry_price, thesis_json, status, created_at,
                       superseded_at, superseded_by_version
                FROM thesis_versions
                WHERE symbol = :sym AND user_id = :uid AND status = 'active'
                ORDER BY version_number DESC
                LIMIT 1
            """),
            {"sym": sym, "uid": user_id},
        ).fetchone()
        if row is None:
            return None
        result = dict(row._mapping)
        result["thesis_json"] = _json_loads_safe(result.get("thesis_json"))
        return result
    except Exception as e:
        log.warning("get_current_thesis(%s, %s) failed: %s", sym, user_id, e)
        return None


# ---------------------------------------------------------------------------
# Thesis creation
# ---------------------------------------------------------------------------

def _build_thesis_prompt(symbol: str, analyst_output: dict, forward_model_output: dict | None) -> str:
    """Build the user-facing LLM prompt for thesis creation."""
    view = analyst_output.get("view", "HOLD")
    conviction = analyst_output.get("conviction", 50)
    upside_pct = analyst_output.get("upside_pct")
    why_now = analyst_output.get("why_now", "")
    key_risks = analyst_output.get("key_risks", "")
    target_range = analyst_output.get("target_range") or {}

    upside_str = f"{float(upside_pct):.1%}" if upside_pct is not None else "unknown"

    lines = [
        f"Symbol: {symbol}",
        f"Analyst view: {view} (conviction: {conviction}/100)",
        f"Estimated upside: {upside_str}",
    ]
    if why_now:
        lines.append(f"Why now: {why_now}")
    if key_risks:
        lines.append(f"Key risks: {key_risks}")
    if target_range:
        lines.append(f"Target range data: {json.dumps(target_range)}")

    if forward_model_output:
        scenarios = _json_loads_safe(forward_model_output.get("scenario_json")) or {}
        iv_json = _json_loads_safe(forward_model_output.get("intrinsic_value_json")) or {}
        if scenarios:
            lines.append("\nForward model scenarios:")
            for sc_name, sc_data in scenarios.items():
                if isinstance(sc_data, dict):
                    lines.append(
                        f"  {sc_name}: revenue_cagr={sc_data.get('revenue_cagr', 'N/A')}, "
                        f"implied_price={sc_data.get('implied_price', 'N/A')}"
                    )
        if iv_json:
            lines.append(
                f"  Intrinsic values: base={iv_json.get('base_iv')}, "
                f"bull={iv_json.get('bull_iv')}, bear={iv_json.get('bear_iv')}"
            )

    lines.append(
        "\nWrite a structured investment thesis for this stock. "
        "Ensure bull+base+bear probabilities sum to exactly 1.0. "
        "Include 2-4 key_assumptions per case, 3-4 thesis_breakers, "
        "2-4 monitoring_signals, and 2-4 key_risks."
    )
    return "\n".join(lines)


def create_thesis(
    symbol: str,
    user_id: str,
    analyst_output: dict,
    forward_model_output: dict | None,
    conn,
) -> dict:
    """
    Create version-1 thesis for (symbol, user_id).
    Calls LLM, validates response, persists to thesis_versions.
    Returns the stored thesis dict, or {"ok": False, "error": ...} on failure.
    Never raises.
    """
    sym = (symbol or "").upper().strip()

    if call_openai_json is None:
        return {"ok": False, "error": "LLM integration not available"}

    system_prompt = "You are a buy-side equity analyst. Write a structured investment thesis."
    user_prompt = _build_thesis_prompt(sym, analyst_output, forward_model_output)

    try:
        thesis_json = call_openai_json(
            system_prompt,
            user_prompt,
            _THESIS_JSON_SCHEMA,
            use_case="narrative_composer",
        )
    except LLMError as e:
        log.warning("create_thesis(%s): LLM error: %s", sym, e)
        return {"ok": False, "error": f"LLM error: {e}"}
    except Exception as e:
        log.warning("create_thesis(%s): unexpected LLM error: %s", sym, e)
        return {"ok": False, "error": str(e)}

    if not isinstance(thesis_json, dict):
        log.warning("create_thesis(%s): LLM returned non-dict: %r", sym, type(thesis_json))
        return {"ok": False, "error": "LLM returned invalid structure"}

    if not _validate_thesis_json(thesis_json):
        log.warning("create_thesis(%s): thesis JSON failed validation — attempting normalization", sym)
        _normalize_probabilities(thesis_json)
        if not _validate_thesis_json(thesis_json):
            log.warning("create_thesis(%s): normalization failed, skipping", sym)
            return {"ok": False, "error": "thesis JSON invalid after normalization"}

    # Guard: don't create if one already exists
    existing = get_current_thesis(sym, user_id, conn)
    if existing:
        return existing

    now = _now_utc()
    conn.execute(
        text("""
            INSERT INTO thesis_versions
              (symbol, user_id, region, version_number, view, conviction,
               entry_price, thesis_json, status, created_at)
            VALUES
              (:sym, :uid, :region, 1, :view, :conviction,
               :entry_price, :thesis_json, 'active', :now)
        """),
        {
            "sym": sym,
            "uid": user_id,
            "region": "us",
            "view": analyst_output.get("view"),
            "conviction": int(analyst_output.get("conviction") or 0),
            "entry_price": analyst_output.get("entry_price"),
            "thesis_json": json.dumps(thesis_json),
            "now": now,
        },
    )
    conn.commit()

    result = get_current_thesis(sym, user_id, conn)
    return result or {"ok": True, "thesis_json": thesis_json}


# ---------------------------------------------------------------------------
# Assumption / breaker checking
# ---------------------------------------------------------------------------

def _check_assumptions_against_data(
    assumptions: list[str],
    new_analyst_output: dict,
) -> tuple[list[str], list[str]]:
    """
    Deterministic check of each assumption against new analyst output.
    Uses revenue_trend / profitability_fcf signals if available; falls back
    to conviction + upside proxy for ambiguous cases.
    Returns (confirmed_list, challenged_list).
    """
    confirmed: list[str] = []
    challenged: list[str] = []

    view = (new_analyst_output.get("view") or "").upper()
    conviction = int(new_analyst_output.get("conviction") or 0)
    upside_pct = float(new_analyst_output.get("upside_pct") or 0.0)
    checklist = new_analyst_output.get("checklist") or {}
    signals = checklist.get("signals") or {}

    revenue_trend = (signals.get("revenue_trend") or "").lower()
    profitability = (signals.get("profitability_fcf") or "").lower()

    for assumption in assumptions:
        low = assumption.lower()
        determined = False

        # Revenue / growth assumptions
        if any(kw in low for kw in ("revenue", "sales", "growth", "accelerat")):
            if revenue_trend == "positive" or (view == "BUY" and conviction >= 60):
                confirmed.append(assumption)
                determined = True
            elif revenue_trend == "negative" or view == "SELL":
                challenged.append(assumption)
                determined = True

        # Margin / profitability assumptions
        elif any(kw in low for kw in ("margin", "profitability", "ebitda", "profit")):
            if profitability == "positive" or (view == "BUY" and conviction >= 65):
                confirmed.append(assumption)
                determined = True
            elif profitability == "negative" or (view == "SELL" and conviction < 30):
                challenged.append(assumption)
                determined = True

        if not determined:
            # Generic fallback: use overall view + upside
            if view == "BUY" and upside_pct > 0.05:
                confirmed.append(assumption)
            elif view == "SELL" or upside_pct < -0.05:
                challenged.append(assumption)

    return confirmed, challenged


def _check_thesis_breakers(
    breakers: list[str],
    new_analyst_output: dict,
) -> list[str]:
    """
    Check each breaker condition against new analyst data.
    Returns list of triggered breaker strings (empty if none triggered).
    """
    triggered: list[str] = []

    view = (new_analyst_output.get("view") or "").upper()
    conviction = int(new_analyst_output.get("conviction") or 0)
    upside_pct = float(new_analyst_output.get("upside_pct") or 0.0)

    for breaker in breakers:
        low = breaker.lower()

        # Revenue deceleration / decline breakers
        if any(kw in low for kw in ("revenue", "growth", "sales")) and any(
            kw in low for kw in ("below", "decelerat", "decline", "withdraw")
        ):
            if view == "SELL" or (conviction < 30 and upside_pct < -0.05):
                triggered.append(breaker)

        # Margin deterioration breakers
        elif any(kw in low for kw in ("margin", "gross margin", "profitability")) and any(
            kw in low for kw in ("below", "drop", "compress", "deteriorat")
        ):
            if view == "SELL" or conviction < 25:
                triggered.append(breaker)

        # Guidance withdrawal breakers
        elif any(kw in low for kw in ("guidance", "withdraw", "management")):
            if view == "SELL" and conviction < 30:
                triggered.append(breaker)

        # Generic low-conviction SELL triggers remaining breakers
        elif view == "SELL" and conviction < 20:
            triggered.append(breaker)

    return triggered


# ---------------------------------------------------------------------------
# Thesis update
# ---------------------------------------------------------------------------

def update_thesis(
    symbol: str,
    user_id: str,
    new_analyst_output: dict,
    trigger_event: str,
    conn,
) -> dict:
    """
    Update the active thesis for (symbol, user_id) based on new analyst output.
    Steps:
      1. Get current thesis (return early if none)
      2. Check assumptions → (confirmed, challenged)
      3. Check thesis_breakers → triggered
      4. Determine update_type
      5. Write thesis_updates record
      6. Handle thesis_broken / version_updated side effects
    Returns update dict with update_type and signal lists.
    """
    sym = (symbol or "").upper().strip()

    current = get_current_thesis(sym, user_id, conn)
    if not current:
        return {"ok": False, "error": "No active thesis found", "update_type": "no_change"}

    thesis_json = current.get("thesis_json") or {}
    thesis_id = current.get("id")

    # Gather all assumptions from all cases + monitoring_signals
    all_assumptions: list[str] = []
    for case in ("bull_case", "base_case", "bear_case"):
        case_dict = thesis_json.get(case) or {}
        all_assumptions.extend(case_dict.get("key_assumptions") or [])
    all_assumptions.extend(thesis_json.get("monitoring_signals") or [])

    breakers = thesis_json.get("thesis_breakers") or []

    confirmed, challenged = _check_assumptions_against_data(all_assumptions, new_analyst_output)
    triggered_breakers = _check_thesis_breakers(breakers, new_analyst_output)

    # Determine update_type
    prev_conviction = int(current.get("conviction") or 0)
    prev_view = (current.get("view") or "").upper()
    new_conviction = int(new_analyst_output.get("conviction") or 0)
    new_view = (new_analyst_output.get("view") or "").upper()

    if triggered_breakers:
        update_type = "thesis_broken"
    elif abs(new_conviction - prev_conviction) > 15 or (
        new_view and prev_view and new_view != prev_view
    ):
        update_type = "version_updated"
    elif confirmed:
        update_type = "confirm"
    elif challenged:
        update_type = "challenge"
    else:
        update_type = "no_change"

    now = _now_utc()

    # Write thesis_updates record
    conn.execute(
        text("""
            INSERT INTO thesis_updates
              (thesis_id, symbol, user_id, trigger_event, update_type,
               confirmed_signals, challenged_signals, details, created_at)
            VALUES
              (:thesis_id, :sym, :uid, :trigger_event, :update_type,
               :confirmed, :challenged, :details, :now)
        """),
        {
            "thesis_id": thesis_id,
            "sym": sym,
            "uid": user_id,
            "trigger_event": trigger_event,
            "update_type": update_type,
            "confirmed": json.dumps(confirmed),
            "challenged": json.dumps(challenged),
            "details": f"triggered_breakers={triggered_breakers}" if triggered_breakers else None,
            "now": now,
        },
    )

    # Side effects per update_type
    if update_type == "thesis_broken":
        conn.execute(
            text("UPDATE thesis_versions SET status = 'under_review' WHERE id = :id"),
            {"id": thesis_id},
        )

    elif update_type == "version_updated":
        # Compute next version number
        row = conn.execute(
            text("""
                SELECT COALESCE(MAX(version_number), 0) FROM thesis_versions
                WHERE symbol = :sym AND user_id = :uid
            """),
            {"sym": sym, "uid": user_id},
        ).fetchone()
        next_version = int(row[0]) + 1 if row else 2

        # Archive old version
        conn.execute(
            text("""
                UPDATE thesis_versions
                SET status = 'archived', superseded_at = :now, superseded_by_version = :next_v
                WHERE id = :id
            """),
            {"now": now, "next_v": next_version, "id": thesis_id},
        )

        # Insert new version with updated view/conviction, same thesis_json
        conn.execute(
            text("""
                INSERT INTO thesis_versions
                  (symbol, user_id, region, version_number, view, conviction,
                   entry_price, thesis_json, status, created_at)
                VALUES
                  (:sym, :uid, :region, :version_num, :view, :conviction,
                   :entry_price, :thesis_json, 'active', :now)
            """),
            {
                "sym": sym,
                "uid": user_id,
                "region": current.get("region", "us"),
                "version_num": next_version,
                "view": new_view or prev_view,
                "conviction": new_conviction,
                "entry_price": current.get("entry_price"),
                "thesis_json": json.dumps(thesis_json),
                "now": now,
            },
        )

    conn.commit()

    return {
        "ok": True,
        "update_type": update_type,
        "confirmed": confirmed,
        "challenged": challenged,
        "triggered_breakers": triggered_breakers,
        "thesis_id": thesis_id,
    }


# ---------------------------------------------------------------------------
# Public fetch functions
# ---------------------------------------------------------------------------

def fetch_thesis(symbol: str, user_id: str) -> dict | None:
    """
    Return current active thesis for (symbol, user_id), or None.
    Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym or not user_id:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            return get_current_thesis(sym, user_id, conn)
    except Exception as e:
        log.warning("fetch_thesis(%s, %s) failed: %s", sym, user_id, e)
        return None


def get_thesis_history(symbol: str, user_id: str) -> list[dict]:
    """
    Return all thesis_versions for (symbol, user_id) with nested updates,
    ordered by created_at DESC. Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym or not user_id:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            versions = conn.execute(
                text("""
                    SELECT id, symbol, user_id, region, version_number, view, conviction,
                           entry_price, thesis_json, status, created_at,
                           superseded_at, superseded_by_version
                    FROM thesis_versions
                    WHERE symbol = :sym AND user_id = :uid
                    ORDER BY created_at DESC
                """),
                {"sym": sym, "uid": user_id},
            ).fetchall()

            history = []
            for v in versions:
                v_dict = dict(v._mapping)
                v_dict["thesis_json"] = _json_loads_safe(v_dict.get("thesis_json"))

                updates = conn.execute(
                    text("""
                        SELECT id, thesis_id, symbol, user_id, trigger_event, update_type,
                               confirmed_signals, challenged_signals, details, created_at
                        FROM thesis_updates
                        WHERE thesis_id = :tid
                        ORDER BY created_at DESC
                    """),
                    {"tid": v_dict["id"]},
                ).fetchall()

                v_dict["updates"] = []
                for u in updates:
                    u_dict = dict(u._mapping)
                    u_dict["confirmed_signals"] = _json_loads_safe(u_dict.get("confirmed_signals"))
                    u_dict["challenged_signals"] = _json_loads_safe(u_dict.get("challenged_signals"))
                    v_dict["updates"].append(u_dict)

                history.append(v_dict)

            return history
    except Exception as e:
        log.warning("get_thesis_history(%s, %s) failed: %s", sym, user_id, e)
        return []
