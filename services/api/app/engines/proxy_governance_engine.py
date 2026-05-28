from __future__ import annotations

"""
Proxy governance engine (Tier B2.b — SELF-REPORTED governance signal).

Reads the most recent annual DEF 14A for each covered symbol, extracts
structured governance + executive-comp + voting-record + anti-takeover
signals via a single Haiku tool-use call, persists them into
`proxy_governance`. Read paths surface a `### GOVERNANCE (DEF 14A, FY{Y})`
briefing block for the Lead Analyst.

Why: governance issues are tail-risk indicators that don't show up in
financials. Multiple fraud blowups (NKLA / LCID-early / FTX-adjacent /
some recent SPAC issuers) had governance red flags visible in proxies
months before fundamentals turned. The LA otherwise only sees this via
Item 1A risk-factor language, which is filed AFTER the proxy.

Default OFF (`PROXY_GOVERNANCE_ENABLED`) until coverage / quality is
validated. All entry points return {"ok": bool, ...} / dict | None and
never raise.

Cost model: ~$0.05 per symbol on Haiku 4.5 (proxy text capped at 120K
chars; one tool-use call). Universe-wide one-time backfill of ~180
active+watching symbols ≈ $9. Weekly refresh of new filings ≈ $1-2/wk.
"""

import json
import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PROXY_GOVERNANCE_ENABLED = os.getenv("PROXY_GOVERNANCE_ENABLED", "0").lower() in (
    "1", "true", "yes"
)
PROXY_GOVERNANCE_MODEL = os.getenv(
    "PROXY_GOVERNANCE_MODEL", "claude-haiku-4-5"
)
PROXY_GOVERNANCE_MODEL_VERSION = "proxy_governance:v1"

# Briefing look-back. DEF 14A files annually; we surface the most recent
# row regardless of age but mark the FY in the header. Operators can
# tune via env if a stale row should drop.
PROXY_GOVERNANCE_BRIEFING_MAX_AGE_DAYS = int(
    os.getenv("PROXY_GOVERNANCE_BRIEFING_MAX_AGE_DAYS", "540")  # ~18mo
)


# ── Haiku prompt + tool schema ─────────────────────────────────────────


_SYSTEM_PROMPT = """You are a governance analyst reading a public company's DEF 14A proxy statement. Extract the following structured fields by reading the proxy carefully. Return ONLY the structured payload via the `submit_governance_extraction` tool.

Be conservative: when a field can't be reliably read from the text, return null. When listing items (shareholder_proposals / anti_takeover_provisions / red_flags), include only items you can quote / paraphrase directly from the document.

Field guidance:
- board_size: total number of directors as of the proxy
- board_independence_pct: % of directors classified as independent (0-100)
- avg_director_tenure_years: simple mean tenure in years, when disclosed
- ceo_chair_combined: true when one person holds both roles
- lead_independent_director_present: true when a Lead Independent Director is named (regardless of ceo_chair_combined)
- ceo_pay_total_usd: total CEO compensation per the summary comp table; null if not disclosed
- ceo_pay_ratio: ratio of CEO pay to median employee pay (per Dodd-Frank §953(b))
- say_on_pay_opposition_pct: % AGAINST + abstain at the prior annual meeting's advisory vote
- auditor_ratification_opposition_pct: % AGAINST + abstain on the auditor ratification vote
- related_party_transactions_count: number of distinct related-party transactions disclosed in the proxy
- shareholder_proposals: list of {topic, sponsor, board_recommendation: FOR|AGAINST|null, outcome: PASSED|FAILED|null}
- anti_takeover_provisions: short list of strings naming structural provisions (poison_pill, staggered_board, supermajority_voting, dual_class_stock, advance_notice_bylaws, no_action_by_written_consent, exclusive_forum, fair_price)
- red_flags: list of {category, severity, note}; categories include excessive_pay, low_independence, related_party_concentration, vote_failure, audit_dispute, dual_class_governance, founder_control, classified_board. severity is LOW|MEDIUM|HIGH. note is ≤200 chars.
- summary: 2-3 sentence plain-English governance read for the LA, ≤400 chars.
"""

_TOOL_SCHEMA = {
    "name": "submit_governance_extraction",
    "description": "Submit the structured governance signals extracted from the DEF 14A.",
    "input_schema": {
        "type": "object",
        "properties": {
            "board_size": {"type": ["integer", "null"]},
            "board_independence_pct": {"type": ["number", "null"]},
            "avg_director_tenure_years": {"type": ["number", "null"]},
            "ceo_chair_combined": {"type": ["boolean", "null"]},
            "lead_independent_director_present": {"type": ["boolean", "null"]},
            "ceo_pay_total_usd": {"type": ["number", "null"]},
            "ceo_pay_ratio": {"type": ["number", "null"]},
            "say_on_pay_opposition_pct": {"type": ["number", "null"]},
            "auditor_ratification_opposition_pct": {"type": ["number", "null"]},
            "related_party_transactions_count": {"type": ["integer", "null"]},
            "shareholder_proposals": {"type": "array"},
            "anti_takeover_provisions": {"type": "array"},
            "red_flags": {"type": "array"},
            "summary": {"type": ["string", "null"]},
        },
        "required": ["summary"],
    },
}


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _resolve_cik(symbol: str) -> str | None:
    """Reuse the EDGAR 13D module's cached ticker → CIK reverse map."""
    try:
        from ..integrations.edgar_13d import _load_cik_ticker_map
        m = _load_cik_ticker_map()
        target = symbol.strip().upper()
        for cik, tic in m.items():
            if tic == target:
                return cik
    except Exception as e:
        log.debug("proxy_governance: CIK resolution failed for %s: %s", symbol, e)
    return None


def _call_haiku_extraction(text_blob: str) -> dict | None:
    """One Haiku tool-use call. Returns the structured payload dict or None
    on any failure."""
    try:
        from ..integrations.anthropic_client import get_anthropic_client
    except Exception as e:
        log.debug("proxy_governance Anthropic client import failed: %s", e)
        return None
    try:
        client = get_anthropic_client()
        resp = client.messages.create(
            model=PROXY_GOVERNANCE_MODEL,
            max_tokens=1500,
            system=_SYSTEM_PROMPT,
            tools=[_TOOL_SCHEMA],
            tool_choice={"type": "tool", "name": "submit_governance_extraction"},
            messages=[{"role": "user", "content": text_blob}],
        )
    except Exception as e:
        log.warning("proxy_governance Haiku call failed: %s", e)
        return None
    for block in (getattr(resp, "content", None) or []):
        if (getattr(block, "type", None) == "tool_use"
                and getattr(block, "name", "") == "submit_governance_extraction"):
            payload = getattr(block, "input", None)
            if isinstance(payload, dict):
                return payload
    return None


def _fiscal_year_from_date(filing_date: str | None) -> int | None:
    if not filing_date:
        return None
    try:
        return int(str(filing_date)[:4])
    except (TypeError, ValueError):
        return None


def extract_governance(
    symbol: str,
    company_name: str | None = None,
    region: str = "us",
) -> dict | None:
    """Single-symbol orchestrator: resolve CIK → fetch most recent DEF 14A
    → run Haiku extraction → return the persistable payload. No DB write.
    Returns None when any step fails."""
    cik = _resolve_cik(symbol)
    if not cik:
        return None

    from ..integrations.edgar_def14a import find_latest_def14a, fetch_def14a_text
    meta = find_latest_def14a(cik)
    if not meta:
        return None
    body = fetch_def14a_text(meta["primary_url"])
    if not body or len(body) < 5000:
        # Too short to be a real DEF 14A — guard against parse failures.
        return None
    extracted = _call_haiku_extraction(body)
    if not isinstance(extracted, dict):
        return None
    return {
        "symbol": symbol.upper(),
        "region": region,
        "accession_no": meta["accession_no"],
        "filing_date": meta["filing_date"],
        "fiscal_year": _fiscal_year_from_date(meta.get("filing_date")),
        "source_url": meta.get("filing_url"),
        **{
            k: extracted.get(k)
            for k in (
                "board_size", "board_independence_pct",
                "avg_director_tenure_years",
                "ceo_chair_combined", "lead_independent_director_present",
                "ceo_pay_total_usd", "ceo_pay_ratio",
                "say_on_pay_opposition_pct",
                "auditor_ratification_opposition_pct",
                "related_party_transactions_count",
                "shareholder_proposals",
                "anti_takeover_provisions",
                "red_flags",
                "summary",
            )
        },
    }


def _write_row(conn, payload: dict) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    proposals_json = json.dumps(payload.get("shareholder_proposals") or [])
    atp_json = json.dumps(payload.get("anti_takeover_provisions") or [])
    redf_json = json.dumps(payload.get("red_flags") or [])
    bind = {
        "symbol": payload["symbol"],
        "region": payload["region"],
        "accession_no": payload["accession_no"],
        "filing_date": payload.get("filing_date"),
        "fiscal_year": payload.get("fiscal_year"),
        "board_size": payload.get("board_size"),
        "board_independence_pct": payload.get("board_independence_pct"),
        "avg_director_tenure_years": payload.get("avg_director_tenure_years"),
        "ceo_chair_combined": payload.get("ceo_chair_combined"),
        "lead_independent_director_present": payload.get("lead_independent_director_present"),
        "ceo_pay_total_usd": payload.get("ceo_pay_total_usd"),
        "ceo_pay_ratio": payload.get("ceo_pay_ratio"),
        "say_on_pay_opposition_pct": payload.get("say_on_pay_opposition_pct"),
        "auditor_ratification_opposition_pct": payload.get("auditor_ratification_opposition_pct"),
        "related_party_transactions_count": payload.get("related_party_transactions_count"),
        "shareholder_proposals": proposals_json,
        "anti_takeover_provisions": atp_json,
        "red_flags": redf_json,
        "summary": (payload.get("summary") or "")[:2000],
        "source_url": payload.get("source_url"),
        "model_version": PROXY_GOVERNANCE_MODEL_VERSION,
        "run_ts": _now_iso(),
    }
    if is_sqlite:
        conn.execute(text("""
            INSERT OR REPLACE INTO proxy_governance
              (symbol, region, accession_no, filing_date, fiscal_year,
               board_size, board_independence_pct, avg_director_tenure_years,
               ceo_chair_combined, lead_independent_director_present,
               ceo_pay_total_usd, ceo_pay_ratio,
               say_on_pay_opposition_pct, auditor_ratification_opposition_pct,
               related_party_transactions_count,
               shareholder_proposals, anti_takeover_provisions, red_flags,
               summary, source_url, model_version, run_ts)
            VALUES
              (:symbol, :region, :accession_no, :filing_date, :fiscal_year,
               :board_size, :board_independence_pct, :avg_director_tenure_years,
               :ceo_chair_combined, :lead_independent_director_present,
               :ceo_pay_total_usd, :ceo_pay_ratio,
               :say_on_pay_opposition_pct, :auditor_ratification_opposition_pct,
               :related_party_transactions_count,
               :shareholder_proposals, :anti_takeover_provisions, :red_flags,
               :summary, :source_url, :model_version, :run_ts)
        """), bind)
    else:
        conn.execute(text("""
            INSERT INTO proxy_governance
              (symbol, region, accession_no, filing_date, fiscal_year,
               board_size, board_independence_pct, avg_director_tenure_years,
               ceo_chair_combined, lead_independent_director_present,
               ceo_pay_total_usd, ceo_pay_ratio,
               say_on_pay_opposition_pct, auditor_ratification_opposition_pct,
               related_party_transactions_count,
               shareholder_proposals, anti_takeover_provisions, red_flags,
               summary, source_url, model_version, run_ts)
            VALUES
              (:symbol, :region, :accession_no, :filing_date, :fiscal_year,
               :board_size, :board_independence_pct, :avg_director_tenure_years,
               :ceo_chair_combined, :lead_independent_director_present,
               :ceo_pay_total_usd, :ceo_pay_ratio,
               :say_on_pay_opposition_pct, :auditor_ratification_opposition_pct,
               :related_party_transactions_count,
               CAST(:shareholder_proposals AS jsonb),
               CAST(:anti_takeover_provisions AS jsonb),
               CAST(:red_flags AS jsonb),
               :summary, :source_url, :model_version, :run_ts)
            ON CONFLICT (symbol, accession_no) DO UPDATE SET
               filing_date = EXCLUDED.filing_date,
               fiscal_year = EXCLUDED.fiscal_year,
               board_size = EXCLUDED.board_size,
               board_independence_pct = EXCLUDED.board_independence_pct,
               avg_director_tenure_years = EXCLUDED.avg_director_tenure_years,
               ceo_chair_combined = EXCLUDED.ceo_chair_combined,
               lead_independent_director_present = EXCLUDED.lead_independent_director_present,
               ceo_pay_total_usd = EXCLUDED.ceo_pay_total_usd,
               ceo_pay_ratio = EXCLUDED.ceo_pay_ratio,
               say_on_pay_opposition_pct = EXCLUDED.say_on_pay_opposition_pct,
               auditor_ratification_opposition_pct = EXCLUDED.auditor_ratification_opposition_pct,
               related_party_transactions_count = EXCLUDED.related_party_transactions_count,
               shareholder_proposals = EXCLUDED.shareholder_proposals,
               anti_takeover_provisions = EXCLUDED.anti_takeover_provisions,
               red_flags = EXCLUDED.red_flags,
               summary = EXCLUDED.summary,
               source_url = EXCLUDED.source_url,
               model_version = EXCLUDED.model_version,
               run_ts = EXCLUDED.run_ts
        """), bind)


def run_proxy_governance_refresh(
    profiles: list[dict],
    region: str = "us",
) -> dict:
    """Batch refresh. `profiles`: list of {symbol, company_name?}. Skips
    symbols whose most-recent proxy is already extracted (idempotent via
    UNIQUE(symbol, accession_no))."""
    if not PROXY_GOVERNANCE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    eng = get_engine()
    written = 0
    skipped_no_cik = 0
    skipped_no_proxy = 0
    skipped_extract_failed = 0
    skipped_dupe = 0
    try:
        with eng.connect() as conn:
            for p in profiles or []:
                sym = (p.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                payload = extract_governance(
                    sym, company_name=p.get("company_name"), region=region
                )
                if not payload:
                    # Could be missing CIK / missing DEF 14A / Haiku failure.
                    # We can't distinguish without re-running the steps;
                    # bucket as "no extraction" — operator can dig per-symbol.
                    skipped_extract_failed += 1
                    continue
                # Idempotency check before writing.
                existing = conn.execute(text(
                    "SELECT 1 FROM proxy_governance "
                    "WHERE symbol = :s AND accession_no = :a LIMIT 1"
                ), {"s": payload["symbol"], "a": payload["accession_no"]}).fetchone()
                if existing:
                    skipped_dupe += 1
                    continue
                try:
                    _write_row(conn, payload)
                    written += 1
                except Exception as e:
                    log.debug("proxy_governance write race for %s: %s", sym, e)
                    skipped_dupe += 1
            conn.commit()
        return {
            "ok": True,
            "written": written,
            "skipped_no_cik": skipped_no_cik,
            "skipped_no_proxy": skipped_no_proxy,
            "skipped_extract_failed": skipped_extract_failed,
            "skipped_dupe": skipped_dupe,
        }
    except Exception as e:
        log.exception("run_proxy_governance_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_governance_signal(symbol: str, region: str = "us") -> dict | None:
    """Read the most recent proxy_governance row for `symbol` if it's within
    the briefing age window. Returns None when there's nothing fresh
    enough — the LA briefing block won't render in that case."""
    if not symbol:
        return None
    try:
        from datetime import datetime, timedelta, timezone
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=PROXY_GOVERNANCE_BRIEFING_MAX_AGE_DAYS)
        ).date()
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT *
                FROM proxy_governance
                WHERE symbol = :s AND region = :r
                  AND (filing_date IS NULL OR filing_date >= :cutoff)
                ORDER BY filing_date DESC NULLS LAST
                LIMIT 1
            """), {"s": symbol.upper(), "r": region, "cutoff": cutoff}).fetchone()
        if not row:
            return None
        m = dict(row._mapping)

        def _parse(v: Any) -> Any:
            if v is None or isinstance(v, (dict, list)):
                return v
            try:
                return json.loads(v)
            except Exception:
                return v

        return {
            "symbol": m.get("symbol"),
            "accession_no": m.get("accession_no"),
            "filing_date": (
                m.get("filing_date").isoformat()
                if hasattr(m.get("filing_date"), "isoformat")
                else (str(m.get("filing_date")) if m.get("filing_date") else None)
            ),
            "fiscal_year": m.get("fiscal_year"),
            "board_size": m.get("board_size"),
            "board_independence_pct": m.get("board_independence_pct"),
            "avg_director_tenure_years": m.get("avg_director_tenure_years"),
            "ceo_chair_combined": bool(m.get("ceo_chair_combined")) if m.get("ceo_chair_combined") is not None else None,
            "lead_independent_director_present": bool(m.get("lead_independent_director_present")) if m.get("lead_independent_director_present") is not None else None,
            "ceo_pay_total_usd": m.get("ceo_pay_total_usd"),
            "ceo_pay_ratio": m.get("ceo_pay_ratio"),
            "say_on_pay_opposition_pct": m.get("say_on_pay_opposition_pct"),
            "auditor_ratification_opposition_pct": m.get("auditor_ratification_opposition_pct"),
            "related_party_transactions_count": m.get("related_party_transactions_count"),
            "shareholder_proposals": _parse(m.get("shareholder_proposals")) or [],
            "anti_takeover_provisions": _parse(m.get("anti_takeover_provisions")) or [],
            "red_flags": _parse(m.get("red_flags")) or [],
            "summary": m.get("summary"),
            "source_url": m.get("source_url"),
        }
    except Exception as e:
        log.warning("fetch_governance_signal(%s) failed: %s", symbol, e)
        return None
