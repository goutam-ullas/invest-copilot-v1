"""Earnings call transcript NLP — extract structured forward signals.

Flow: for each eligible symbol (event-driven after each earnings
release, or batched via scheduler), fetch transcripts through the
configured provider router (FMP Ultimate first by default), hand each to
Haiku with a structured prompt, write one row per quarter to
`earnings_transcript_signals`.

Produces five structured fields per transcript:
- `forward_guidance`: revenue/margin/capex direction + magnitude
- `qna_concerns`: what analysts pressed management on + response
  quality
- `secular_narrative`: management's forward-looking themes (with
  supporting quotes)
- `confidence_signals`: hedging / "I don't know" / deflection counts
- `raised_topics`: new topics vs. prior call

Flag gate: `TRANSCRIPTS_ENABLED=1` plus at least one configured transcript
provider key. Production should use FMP Ultimate via `FMP_API_KEY`.

Cost model: Haiku at ~$0.01 per transcript × 32 transcripts/mo = ~$0.30/mo
at steady state. Transcript data source cost is covered by FMP Ultimate.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text

log = logging.getLogger(__name__)

TRANSCRIPTS_ENABLED = os.getenv("TRANSCRIPTS_ENABLED", "0") == "1"
TRANSCRIPTS_MODEL = os.getenv("TRANSCRIPTS_MODEL", "claude-haiku-4-5")
# Transcripts run 10k-40k words; truncate the input at 80k chars for
# Haiku to keep each call bounded in cost. Prepared remarks + Q&A both
# fit comfortably under this for the vast majority of calls.
TRANSCRIPTS_MAX_INPUT_CHARS = int(os.getenv("TRANSCRIPTS_MAX_INPUT_CHARS", "80000"))

TRANSCRIPT_MODEL_VERSION = "transcript_v1"


_SYSTEM_PROMPT = """You extract structured forward-looking signals from a public-company
earnings call transcript. Your output feeds a DCF-calibration pipeline
that is challenged from BOTH sides (a bear critic AND a bull champion),
so your extraction must be symmetric — surface concerns AND endorsements,
headwinds AND tailwinds. Every signal must be traceable to something
management or an analyst actually said on this call.

Produce six structured fields:

1. forward_guidance (object) — quantified forward guidance issued on
   the call. Keys:
   - revenue_direction: "raised" | "maintained" | "lowered" | "not_given"
   - margin_direction: same values
   - capex_direction: same values
   - revenue_range: {low, high, unit} or null
   - margin_range: {low, high, unit} or null
   - guidance_horizon: "Q" | "FY" | "multi_year" | "not_given"
   - key_guidance_quote: <=200 chars, the most important forward statement

2. qna_concerns (list) — 3-5 of the sharpest concerns analysts raised
   in Q&A. Each: {topic, analyst_concern, management_response,
   response_quality: "direct" | "deflected" | "partial" | "defensive"}

3. analyst_endorsements (list) — 2-3 strongest supportive commentary
   or validating pushback FROM analysts (e.g., "several analysts
   endorsed the AI platform thesis", "Morgan Stanley called the
   margin trajectory conservative", "multiple analysts probed UPSIDE
   scenarios rather than downside"). Each: {topic, endorsement_summary,
   conviction_signal: "strong" | "moderate" | "tentative"}. Symmetric
   counterpart to qna_concerns. If Q&A is adversarial on every topic,
   return an empty list rather than invent endorsements.

4. secular_narrative (list) — 2-4 forward-looking themes management
   actively pushed. Each: {theme, thesis (1-2 sentences), supporting_quote
   (<=200 chars), time_horizon: "1-2yr" | "3-5yr" | "long_term"}.
   Examples: AI platform investment, vertical integration, new
   geography expansion, product-mix shift.

5. confidence_signals (object):
   - hedging_count: int (count of "we think", "we believe", "likely", "should")
   - dont_know_count: int (count of "I don't know", "not yet clear",
     "we'll see", "too early to tell")
   - deflection_count: int (count of questions punted to next call /
     IR / no answer given)
   - conviction_count: int (count of unhedged, specific commitments
     e.g. "we WILL deliver", "we've already signed", "capacity is locked").
     Symmetric to hedging_count — measures management's willingness to
     stake claims rather than hedge.
   - tone: "confident" | "cautious" | "defensive" | "balanced"

6. raised_topics (list) — 3-6 topic strings first raised on THIS
   call (not present in prior calls). Concrete phrases only, not
   categories. E.g., "Project Stargate", "GLP-1 headwinds",
   "FCC Order 2077". Pulled from prepared remarks AND Q&A.

Also produce a summary: 2-3 sentence synthesis for the DCF
calibrator.

Rules:
- Pull from the transcript, not your world knowledge. If the call
  doesn't mention a topic, don't invent one.
- Management responses matter as much as their questions — "direct"
  answers increase confidence, "deflected" answers decrease it.
- If guidance wasn't given, say "not_given" rather than guessing.
- Boilerplate doesn't count — "we're excited about the future" is
  not a secular narrative.
"""


_SCHEMA_HINT = {
    "forward_guidance": "object with revenue_direction, margin_direction, capex_direction, revenue_range, margin_range, guidance_horizon, key_guidance_quote",
    "qna_concerns": "list of {topic, analyst_concern, management_response, response_quality}",
    "analyst_endorsements": "list of {topic, endorsement_summary, conviction_signal}",
    "secular_narrative": "list of {theme, thesis, supporting_quote, time_horizon}",
    "confidence_signals": "object with hedging_count, dont_know_count, deflection_count, conviction_count, tone",
    "raised_topics": "list of strings",
    "summary": "2-3 sentence synthesis for DCF calibration",
}


def _quarter_label(year: int, quarter: int) -> str:
    """Canonical quarter label for the (symbol, quarter_label) PK."""
    return f"{int(year)}Q{int(quarter)}"


def _content_hash(transcript: str) -> str:
    """Hash of the input used for idempotency + prompt-iteration
    detection. When the prompt changes we can re-run extraction on
    the same raw hash to compare outputs."""
    return hashlib.sha256(transcript.encode("utf-8", errors="ignore")).hexdigest()[:32]


def _normalize_response(raw: dict[str, Any]) -> dict[str, Any]:
    """Coerce Haiku output into a stable, downstream-safe shape.
    Tolerates string-encoded lists/objects from schema_hint
    serialization and missing keys."""
    def _parse_json(v: Any, default: Any) -> Any:
        if isinstance(v, (dict, list)):
            return v
        if isinstance(v, str):
            try:
                return json.loads(v)
            except json.JSONDecodeError:
                return default
        return default

    forward_guidance = _parse_json(raw.get("forward_guidance"), {})
    if not isinstance(forward_guidance, dict):
        forward_guidance = {}

    qna_concerns = _parse_json(raw.get("qna_concerns"), [])
    if not isinstance(qna_concerns, list):
        qna_concerns = []

    # Symmetric counterpart to qna_concerns — supportive analyst commentary.
    endorsements = _parse_json(raw.get("analyst_endorsements"), [])
    if not isinstance(endorsements, list):
        endorsements = []

    secular = _parse_json(raw.get("secular_narrative"), [])
    if not isinstance(secular, list):
        secular = []

    conf = _parse_json(raw.get("confidence_signals"), {})
    if not isinstance(conf, dict):
        conf = {}

    raised = _parse_json(raw.get("raised_topics"), [])
    if not isinstance(raised, list):
        raised = []
    # Coerce to strings, cap length
    raised = [str(t)[:200] for t in raised if t][:6]

    summary = str(raw.get("summary") or "").strip()[:2000]

    return {
        "forward_guidance": forward_guidance,
        "qna_concerns": qna_concerns[:5],
        "analyst_endorsements": endorsements[:3],
        "secular_narrative": secular[:4],
        "confidence_signals": conf,
        "raised_topics": raised,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _write_signals_row(
    conn,
    symbol: str,
    quarter_label: str,
    call_date: datetime | None,
    raw_hash: str,
    signals: dict[str, Any],
) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"

    def _dumps_obj(v: Any) -> str:
        """Serialize an object-typed field — default to {} when absent."""
        return json.dumps(v if isinstance(v, dict) else {}, default=str)

    def _dumps_list(v: Any) -> str:
        """Serialize a list-typed field — default to [] when absent.
        Note: `v or []` collapses empty lists to dicts when combined
        with json.dumps (since `{} or []` returns `{}`), so we must
        check type explicitly."""
        return json.dumps(v if isinstance(v, list) else [], default=str)

    payload = {
        "symbol": symbol.strip().upper(),
        "quarter_label": quarter_label,
        "call_date": call_date,
        "forward_guidance": _dumps_obj(signals.get("forward_guidance")),
        "qna_concerns": _dumps_list(signals.get("qna_concerns")),
        "analyst_endorsements": _dumps_list(signals.get("analyst_endorsements")),
        "secular_narrative": _dumps_list(signals.get("secular_narrative")),
        "confidence_signals": _dumps_obj(signals.get("confidence_signals")),
        "raised_topics": _dumps_list(signals.get("raised_topics")),
        "summary": (signals.get("summary") or "")[:2000],
        "raw_transcript_hash": raw_hash,
        "model_version": TRANSCRIPT_MODEL_VERSION,
    }

    if is_sqlite:
        conn.execute(text("""
            INSERT OR REPLACE INTO earnings_transcript_signals
              (symbol, quarter_label, call_date,
               forward_guidance, qna_concerns, analyst_endorsements,
               secular_narrative, confidence_signals, raised_topics,
               summary, raw_transcript_hash, model_version)
            VALUES
              (:symbol, :quarter_label, :call_date,
               :forward_guidance, :qna_concerns, :analyst_endorsements,
               :secular_narrative, :confidence_signals, :raised_topics,
               :summary, :raw_transcript_hash, :model_version)
        """), payload)
    else:
        conn.execute(text("""
            INSERT INTO earnings_transcript_signals
              (symbol, quarter_label, call_date,
               forward_guidance, qna_concerns, analyst_endorsements,
               secular_narrative, confidence_signals, raised_topics,
               summary, raw_transcript_hash, model_version)
            VALUES
              (:symbol, :quarter_label, :call_date,
               CAST(:forward_guidance AS jsonb),
               CAST(:qna_concerns AS jsonb),
               CAST(:analyst_endorsements AS jsonb),
               CAST(:secular_narrative AS jsonb),
               CAST(:confidence_signals AS jsonb),
               CAST(:raised_topics AS jsonb),
               :summary, :raw_transcript_hash, :model_version)
            ON CONFLICT (symbol, quarter_label) DO UPDATE SET
               call_date = EXCLUDED.call_date,
               forward_guidance = EXCLUDED.forward_guidance,
               qna_concerns = EXCLUDED.qna_concerns,
               analyst_endorsements = EXCLUDED.analyst_endorsements,
               secular_narrative = EXCLUDED.secular_narrative,
               confidence_signals = EXCLUDED.confidence_signals,
               raised_topics = EXCLUDED.raised_topics,
               summary = EXCLUDED.summary,
               raw_transcript_hash = EXCLUDED.raw_transcript_hash,
               model_version = EXCLUDED.model_version,
               extracted_at = now()
        """), payload)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_transcript_signals(
    symbol: str,
    year: int | None = None,
    quarter: int | None = None,
) -> dict[str, Any]:
    """Fetch ONE transcript (latest if year/quarter omitted) and
    extract structured signals. Writes the row. Returns summary dict
    so the scheduler can log outcomes.
    """
    from ..db import get_engine

    sym = symbol.strip().upper()

    if not TRANSCRIPTS_ENABLED:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "flag_off"}

    try:
        from ..providers.transcripts import get_earnings_transcript
    except Exception as e:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": f"provider_import:{e}"}

    t = get_earnings_transcript(sym, year=year, quarter=quarter)
    if not t:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "no_transcript"}

    raw_text = str(t.get("transcript") or "")
    if len(raw_text) < 500:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "transcript_too_short"}

    yr = int(t.get("year") or 0)
    q = int(t.get("quarter") or 0)
    if not yr or not q:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "missing_quarter_meta"}
    ql = _quarter_label(yr, q)

    call_date_raw = t.get("date") or t.get("timestamp")
    call_date: datetime | None = None
    if call_date_raw:
        try:
            # Providers usually return ISO-8601 for `date`; some fallbacks may
            # return epoch seconds as `timestamp`.
            if isinstance(call_date_raw, (int, float)):
                call_date = datetime.fromtimestamp(float(call_date_raw), tz=timezone.utc)
            else:
                call_date = datetime.fromisoformat(str(call_date_raw).replace("Z", "+00:00"))
        except Exception:
            call_date = None

    raw_hash = _content_hash(raw_text)

    # Truncate input and call Haiku
    input_text = raw_text[:TRANSCRIPTS_MAX_INPUT_CHARS]
    prompt = (
        f"Extract structured forward signals from this earnings call "
        f"for {sym} (fiscal {ql}).\n\n"
        "BEGIN TRANSCRIPT:\n"
        f"{input_text}\n"
        "END TRANSCRIPT."
    )

    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "transcript_extraction",
            system=_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_SCHEMA_HINT,
            model=TRANSCRIPTS_MODEL,
        )
    except Exception as e:
        log.warning("transcript_extraction(%s %s) LLM error: %s", sym, ql, e)
        return {"ok": False, "symbol": sym, "persisted": False, "reason": f"llm_error:{e}"}

    signals = _normalize_response(raw)

    try:
        eng = get_engine()
        with eng.begin() as conn:
            _write_signals_row(conn, sym, ql, call_date, raw_hash, signals)
        persisted = True
    except Exception as e:
        log.warning("transcript_extraction(%s %s) persist failed: %s", sym, ql, e)
        persisted = False

    return {
        "ok": True,
        "symbol": sym,
        "quarter_label": ql,
        "persisted": persisted,
        "signals": signals,
    }


def get_latest_transcript_signals(symbol: str) -> Optional[dict[str, Any]]:
    """Read the most recent transcript-extracted signals for a symbol.

    Used by `assumptions_researcher._gather_context` and
    `analyst_tools.adversarial_challenge`. Returns None if nothing
    is extracted yet.
    """
    from ..db import get_engine

    sym = symbol.strip().upper()
    eng = get_engine()

    # Prefer the latest row that ALSO has rich content (qna/secular/topics/
    # endorsements/summary). Haiku occasionally returns only forward_guidance
    # for some transcripts; if the latest row is content-thin, fall back to
    # the next-latest row that has content. Order: has_content DESC,
    # call_date DESC.
    try:
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT forward_guidance, qna_concerns, secular_narrative,
                       confidence_signals, raised_topics, summary,
                       quarter_label, call_date, analyst_endorsements
                FROM earnings_transcript_signals
                WHERE symbol = :sym
                ORDER BY
                  CASE WHEN
                    jsonb_array_length(COALESCE(qna_concerns, '[]'::jsonb)) > 0
                    OR jsonb_array_length(COALESCE(secular_narrative, '[]'::jsonb)) > 0
                    OR jsonb_array_length(COALESCE(raised_topics, '[]'::jsonb)) > 0
                    OR jsonb_array_length(COALESCE(analyst_endorsements, '[]'::jsonb)) > 0
                    OR LENGTH(COALESCE(summary, '')) > 0
                  THEN 1 ELSE 0 END DESC,
                  call_date DESC NULLS LAST, quarter_label DESC
                LIMIT 1
            """), {"sym": sym}).fetchone()
    except Exception as e:
        log.debug("get_latest_transcript_signals(%s) read failed: %s", sym, e)
        return None

    if not row:
        return None

    def _parse(v: Any, default: Any) -> Any:
        if v is None:
            return default
        if isinstance(v, (dict, list)):
            return v
        try:
            return json.loads(v) if isinstance(v, str) else default
        except json.JSONDecodeError:
            return default

    return {
        "forward_guidance": _parse(row[0], {}),
        "qna_concerns": _parse(row[1], []),
        "secular_narrative": _parse(row[2], []),
        "confidence_signals": _parse(row[3], {}),
        "raised_topics": _parse(row[4], []),
        "summary": str(row[5] or ""),
        "quarter_label": str(row[6] or ""),
        "call_date": row[7].isoformat() if hasattr(row[7], "isoformat") else (str(row[7]) if row[7] else None),
        "analyst_endorsements": _parse(row[8], []),
    }


# ---------------------------------------------------------------------------
# Phase 6.1f — Multi-quarter guidance trajectory
# ---------------------------------------------------------------------------

def get_guidance_trajectory(
    symbol: str,
    n_quarters: int = 4,
) -> dict[str, Any]:
    """Read up to `n_quarters` of historical forward_guidance.revenue_direction
    from earnings_transcript_signals (newest first) and summarize the
    trajectory pattern.

    Output:
        {
          "directions": ["raised", "raised", "maintained", "lowered"],
          "n_quarters": <int>,        # how many had a usable direction
          "pattern": "durable_raise"  # | "durable_cut" | "mixed" | "insufficient",
          "consecutive_raises": <int>,
          "consecutive_cuts": <int>,
        }

    The `pattern` field drives the assumption_researcher rule:
      - durable_raise:  ≥3 of last 4 are raised, OR all 4 are raised/maintained
                        with zero cuts. → +50 bps base growth additive bonus.
      - durable_cut:    mirror — ≥3 of last 4 are lowered, OR all 4
                        lowered/maintained with zero raises. → -50 bps.
      - mixed:          neither pattern triggers; per-quarter rule still applies.
      - insufficient:   <2 quarters with usable direction → no trajectory rule.

    Safe no-op shape returned on any DB error.
    """
    from ..db import get_engine

    sym = symbol.strip().upper()
    eng = get_engine()
    empty = {
        "directions": [],
        "n_quarters": 0,
        "pattern": "insufficient",
        "consecutive_raises": 0,
        "consecutive_cuts": 0,
    }

    try:
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT forward_guidance, quarter_label, call_date
                FROM earnings_transcript_signals
                WHERE symbol = :sym
                ORDER BY call_date DESC NULLS LAST, quarter_label DESC
                LIMIT :lim
            """), {"sym": sym, "lim": int(n_quarters)}).fetchall()
    except Exception as e:
        log.debug("get_guidance_trajectory(%s) read failed: %s", sym, e)
        return empty

    if not rows:
        return empty

    directions: list[str] = []
    for r in rows:
        fg = r[0]
        if isinstance(fg, str):
            try:
                fg = json.loads(fg)
            except json.JSONDecodeError:
                fg = None
        if not isinstance(fg, dict):
            continue
        d = fg.get("revenue_direction")
        if d in ("raised", "maintained", "lowered"):
            directions.append(d)

    if len(directions) < 2:
        return {
            "directions": directions,
            "n_quarters": len(directions),
            "pattern": "insufficient",
            "consecutive_raises": 0,
            "consecutive_cuts": 0,
        }

    # Consecutive runs at the head (most recent first)
    consec_raises = 0
    consec_cuts = 0
    for d in directions:
        if d == "raised":
            consec_raises += 1
        else:
            break
    for d in directions:
        if d == "lowered":
            consec_cuts += 1
        else:
            break

    n_raised = sum(1 for d in directions if d == "raised")
    n_lowered = sum(1 for d in directions if d == "lowered")

    pattern: str
    if n_raised >= 3 or (n_raised >= 1 and n_lowered == 0 and len(directions) >= 4):
        pattern = "durable_raise"
    elif n_lowered >= 3 or (n_lowered >= 1 and n_raised == 0 and len(directions) >= 4):
        pattern = "durable_cut"
    else:
        pattern = "mixed"

    return {
        "directions": directions,
        "n_quarters": len(directions),
        "pattern": pattern,
        "consecutive_raises": consec_raises,
        "consecutive_cuts": consec_cuts,
    }


def run_transcript_refresh(
    symbols: list[str] | None = None,
    limit: int = 120,
    region: str = "us",
    n_quarters: int = 1,
) -> dict[str, Any]:
    """Batch-refresh transcripts. Scheduler entry point.

    If `symbols` is None, selects eligible symbols (via
    analysis_eligibility) up to `limit`. For each symbol, fetches the
    latest `n_quarters` transcripts and runs extraction on any that
    don't already have a matching row.

    n_quarters=1 by default since post-earnings we only need the new
    one. Backfill flows can pass n_quarters=4 to seed history.
    """
    from ..db import get_engine

    if not TRANSCRIPTS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "flag_off"}

    from ..providers import transcripts as transcript_provider
    if not transcript_provider.has_configured_provider():
        return {"ok": True, "skipped": True, "reason": "no_transcript_provider"}

    eng = get_engine()
    if symbols:
        targets = [s.strip().upper() for s in symbols if s.strip()][:limit]
    else:
        try:
            from .analysis_eligibility import get_analysis_eligible_symbols
            targets = list(get_analysis_eligible_symbols(region=region))[:limit]
        except Exception as e:
            log.warning("run_transcript_refresh: eligibility lookup failed: %s", e)
            targets = []

    counts = {
        "ok": 0, "no_transcript": 0, "transcript_too_short": 0,
        "llm_error": 0, "persist_error": 0, "skipped_cached": 0,
    }
    for sym in targets:
        try:
            # Decide if we already have the latest quarter.
            latest = transcript_provider.get_earnings_transcript(sym)
            if not latest:
                counts["no_transcript"] += 1
                continue

            yr = int(latest.get("year") or 0)
            q = int(latest.get("quarter") or 0)
            if not yr or not q:
                counts["no_transcript"] += 1
                continue
            ql = _quarter_label(yr, q)

            # Skip if already extracted.
            with eng.connect() as conn:
                exists = conn.execute(text("""
                    SELECT 1 FROM earnings_transcript_signals
                    WHERE symbol = :sym AND quarter_label = :ql
                    LIMIT 1
                """), {"sym": sym, "ql": ql}).fetchone()
            if exists:
                counts["skipped_cached"] += 1
                continue

            # Extract (use the transcript we already fetched).
            raw_text = str(latest.get("transcript") or "")
            if len(raw_text) < 500:
                counts["transcript_too_short"] += 1
                continue

            # Route through extract_transcript_signals for a single
            # code path; it will re-fetch the same transcript (cache
            # hit at the HTTP layer). Simpler than factoring a private
            # helper.
            r = extract_transcript_signals(sym, year=yr, quarter=q)
            if r.get("ok") and r.get("persisted"):
                counts["ok"] += 1
            elif r.get("reason") == "no_transcript":
                counts["no_transcript"] += 1
            elif r.get("reason") == "transcript_too_short":
                counts["transcript_too_short"] += 1
            elif r.get("ok") and not r.get("persisted"):
                counts["persist_error"] += 1
            else:
                counts["llm_error"] += 1
        except Exception as e:
            log.warning("run_transcript_refresh(%s) crashed: %s", sym, e)
            counts["llm_error"] += 1

    return {"ok": True, "n_targets": len(targets), **counts}
