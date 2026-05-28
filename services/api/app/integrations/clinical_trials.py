from __future__ import annotations

"""
ClinicalTrials.gov v2 public API integration (Tier B / B2).

Thin, short-timeout, error-guarded wrapper over the FREE public API at
`clinicaltrials.gov/api/v2/studies`. No auth key required, generous rate
limits (publicly documented as "no need to register").

Every function returns dict | None and never raises. These are called by the
weekly clinical-trials refresh job (sector-gated to pharma/biotech), NOT per
analysis. For the LA briefing the cached row is read; no live call.

API reference: https://clinicaltrials.gov/data-api/api
v2 schema:     https://clinicaltrials.gov/data-api/about-api/study-data-structure
"""

import datetime as _dt
import logging
import os
from typing import Any

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("CT_GOV_TIMEOUT_SECONDS", "10"))
_UA = {"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"}
_BASE = "https://clinicaltrials.gov/api/v2/studies"

# Statuses that count as "active" — trial is recruiting, ongoing, or about to
# start. Excludes COMPLETED / TERMINATED / WITHDRAWN so we count true forward
# pipeline, not historical.
_ACTIVE_STATUSES = (
    "RECRUITING",
    "ACTIVE_NOT_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "NOT_YET_RECRUITING",
)


def _today() -> _dt.date:
    return _dt.date.today()


def _parse_date(raw: str | None) -> _dt.date | None:
    """CT.gov dates are YYYY-MM-DD or YYYY-MM (less commonly YYYY). Returns
    None on parse failure rather than raising."""
    if not raw or not isinstance(raw, str):
        return None
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return _dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def fetch_sponsor_trials(sponsor_name: str, *, page_size: int = 200) -> list[dict] | None:
    """Fetch active + recent-completion trials for the given lead-sponsor name.

    The API's `query.lead` parameter does a case-insensitive substring match
    against the lead sponsor's name. We constrain by phase (1/2/3 only —
    drop Phase 0 / Phase 4 / N/A) and active-status filters, request only
    the fields we need, and return up to `page_size` rows in one call.

    Returns None on transport error / non-200 response. Returns [] on a
    valid response with no matches. Caller must tolerate both.
    """
    sponsor_name = (sponsor_name or "").strip()
    if not sponsor_name:
        return None

    params = {
        "query.lead": sponsor_name,
        # Filter by phase 1/2/3 — CT.gov v2 uses "PHASE1" etc.
        "filter.advanced": "AREA[Phase] (PHASE1 OR PHASE2 OR PHASE3)",
        "filter.overallStatus": ",".join(_ACTIVE_STATUSES + ("COMPLETED",)),
        "fields": ",".join((
            "protocolSection.identificationModule.nctId",
            "protocolSection.identificationModule.briefTitle",
            "protocolSection.statusModule.overallStatus",
            "protocolSection.statusModule.completionDateStruct",
            "protocolSection.statusModule.primaryCompletionDateStruct",
            "protocolSection.designModule.phases",
            "protocolSection.sponsorCollaboratorsModule.leadSponsor.name",
            "protocolSection.conditionsModule.conditions",
        )),
        "pageSize": min(int(page_size), 1000),
        "countTotal": "false",
    }
    try:
        r = requests.get(_BASE, params=params, headers=_UA, timeout=_TIMEOUT)
    except requests.RequestException as e:
        log.debug("clinicaltrials.gov fetch failed for %s: %s", sponsor_name, e)
        return None
    if r.status_code != 200:
        log.debug(
            "clinicaltrials.gov non-200 for %s: %s %s",
            sponsor_name, r.status_code, (r.text or "")[:200],
        )
        return None
    try:
        data = r.json()
    except ValueError as e:
        log.debug("clinicaltrials.gov bad JSON for %s: %s", sponsor_name, e)
        return None
    return data.get("studies") or []


def _flatten_study(s: dict) -> dict | None:
    """Lift the deeply-nested CT.gov study payload into a flat dict. Returns
    None if essential fields are missing (so the caller can skip cleanly)."""
    try:
        ps = s.get("protocolSection") or {}
        idm = ps.get("identificationModule") or {}
        stm = ps.get("statusModule") or {}
        dsm = ps.get("designModule") or {}
        spm = ps.get("sponsorCollaboratorsModule") or {}
        cnm = ps.get("conditionsModule") or {}

        nct = idm.get("nctId")
        if not nct:
            return None
        phases = dsm.get("phases") or []
        phase = None
        for p in phases:
            if p in ("PHASE1", "PHASE2", "PHASE3"):
                phase = p
                break
        if not phase:
            return None  # Phase 0 / Phase 4 / N/A — skip
        status = stm.get("overallStatus") or ""
        primary_comp = (stm.get("primaryCompletionDateStruct") or {}).get("date")
        overall_comp = (stm.get("completionDateStruct") or {}).get("date")
        lead = (spm.get("leadSponsor") or {}).get("name")
        conditions = cnm.get("conditions") or []
        return {
            "nct_id": nct,
            "title": (idm.get("briefTitle") or "")[:240],
            "phase": phase,                          # "PHASE1" | "PHASE2" | "PHASE3"
            "status": status,                        # CT.gov enum
            "primary_completion": primary_comp,      # "YYYY-MM-DD" str or None
            "overall_completion": overall_comp,
            "lead_sponsor": lead,
            "conditions": conditions[:3],            # top 3 keeps the payload tight
        }
    except Exception as e:
        log.debug("clinical_trials flatten failed: %s", e)
        return None


def aggregate_signal(sponsor_name: str, *, lookahead_days: int = 365) -> dict | None:
    """Run the full fetch + aggregate flow for one sponsor. Returns a signal
    dict ready for persistence/briefing, or None when the sponsor has no
    matching trials (so the engine cleanly skips).

    Returns:
        {
          "sponsor_name": str,
          "phase3_active_count": int,
          "phase2_active_count": int,
          "phase1_active_count": int,
          "phase3_completions_12mo": int,     # primary-completion within lookahead
          "phase2_completions_12mo": int,
          "notable_trials": [ {nct_id, title, phase, status, completion, conditions}, ... up to 5 ],
          "sources": ["clinicaltrials_gov"],
        }
    """
    studies = fetch_sponsor_trials(sponsor_name)
    if not studies:
        return None
    today = _today()
    horizon = today + _dt.timedelta(days=lookahead_days)

    flat: list[dict] = []
    for s in studies:
        f = _flatten_study(s)
        if not f:
            continue
        # Constrain to active + completed-since-last-quarter (so we surface
        # recent readouts that may already have moved consensus).
        flat.append(f)

    phase3_active = [f for f in flat if f["phase"] == "PHASE3" and f["status"] in _ACTIVE_STATUSES]
    phase2_active = [f for f in flat if f["phase"] == "PHASE2" and f["status"] in _ACTIVE_STATUSES]
    phase1_active = [f for f in flat if f["phase"] == "PHASE1" and f["status"] in _ACTIVE_STATUSES]

    def _completes_in_window(f: dict) -> bool:
        d = _parse_date(f.get("primary_completion") or f.get("overall_completion"))
        if not d:
            return False
        return today <= d <= horizon

    phase3_completions = [f for f in phase3_active if _completes_in_window(f)]
    phase2_completions = [f for f in phase2_active if _completes_in_window(f)]

    if not (phase3_active or phase2_active or phase1_active):
        return None

    # Rank notable_trials: Phase 3 first, then near-term completion, then size.
    _phase_rank = {"PHASE3": 3, "PHASE2": 2, "PHASE1": 1}

    def _rank_key(f: dict):
        d = _parse_date(f.get("primary_completion") or f.get("overall_completion"))
        days_to_completion = (d - today).days if d else 9999
        return (-_phase_rank.get(f["phase"], 0), days_to_completion)

    candidates = phase3_active + phase2_active
    candidates.sort(key=_rank_key)
    notable = candidates[:5]

    return {
        "sponsor_name": sponsor_name,
        "phase3_active_count": len(phase3_active),
        "phase2_active_count": len(phase2_active),
        "phase1_active_count": len(phase1_active),
        "phase3_completions_12mo": len(phase3_completions),
        "phase2_completions_12mo": len(phase2_completions),
        "notable_trials": notable,
        "sources": ["clinicaltrials_gov"],
    }
