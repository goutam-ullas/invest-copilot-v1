from __future__ import annotations

"""
Government / regulatory open-data integrations (Phase 3).

Thin, short-timeout, error-guarded wrappers over FREE public APIs (no key):
  - openFDA   (api.fda.gov)          — drug approvals + recalls
  - USASpending (api.usaspending.gov) — federal contract award $
  - USPTO PatentsView                 — patent grant counts (best-effort; the
                                        API moved hosts + added optional keys,
                                        so this degrades gracefully to None)

Every function returns dict | None and never raises. These are called by the
weekly regulatory refresh job, NOT per analysis.
"""

import datetime as _dt
import logging
import os

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("GOV_DATA_TIMEOUT_SECONDS", "8"))
_UA = {"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"}


def _one_year_ago() -> _dt.date:
    return _dt.date.today() - _dt.timedelta(days=365)


def fetch_fda_drug_signals(sponsor_names: list[str]) -> dict | None:
    """openFDA: count drug approvals (drugsfda) + recent recalls (enforcement)
    for a list of candidate sponsor-name variants. Returns counts or None."""
    if not sponsor_names:
        return None
    # Build an OR query over sponsor name variants (exact-phrase).
    terms = " ".join(f'"{n}"' for n in sponsor_names[:4] if n)
    if not terms:
        return None
    approvals = _fda_count("https://api.fda.gov/drug/drugsfda.json",
                           f'sponsor_name:({terms})')
    recalls = _fda_count("https://api.fda.gov/drug/enforcement.json",
                         f'openfda.manufacturer_name:({terms})'
                         f'+AND+report_date:[{_one_year_ago():%Y%m%d}+TO+99991231]')
    if approvals is None and recalls is None:
        return None
    return {
        "fda_approvals_total": approvals,
        "fda_recall_count_12mo": recalls,
    }


def _fda_count(base: str, search: str) -> int | None:
    try:
        r = requests.get(
            base, params={"search": search, "limit": 1},
            headers=_UA, timeout=_TIMEOUT,
        )
        if r.status_code == 404:
            return 0  # openFDA returns 404 when zero matches
        r.raise_for_status()
        meta = (r.json() or {}).get("meta", {})
        return int(((meta.get("results") or {}).get("total")) or 0)
    except Exception as e:
        log.debug("openFDA query failed (%s): %s", base, e)
        return None


def fetch_usaspending_awards(recipient: str) -> dict | None:
    """USASpending: sum prime contract award $ to a recipient over the last
    12 months. POST spending_by_award."""
    if not recipient:
        return None
    today = _dt.date.today()
    body = {
        "filters": {
            "award_type_codes": ["A", "B", "C", "D"],  # contracts
            "recipient_search_text": [recipient],
            "time_period": [{"start_date": f"{_one_year_ago():%Y-%m-%d}",
                              "end_date": f"{today:%Y-%m-%d}"}],
        },
        "fields": ["Award Amount"],
        "limit": 100,
        "page": 1,
    }
    try:
        r = requests.post(
            "https://api.usaspending.gov/api/v2/search/spending_by_award/",
            json=body, headers=_UA, timeout=_TIMEOUT,
        )
        r.raise_for_status()
        results = (r.json() or {}).get("results") or []
        total = sum(float(x.get("Award Amount") or 0) for x in results)
        return {"gov_award_usd_12mo": round(total, 2), "gov_award_count": len(results)}
    except Exception as e:
        log.debug("USASpending query failed: %s", e)
        return None


def fetch_uspto_patents(assignee: str) -> dict | None:
    """USPTO PatentsView: count patents granted in the last 12 months for an
    assignee. Best-effort — the API host/auth changed (2025), so this returns
    None rather than failing when unavailable."""
    if not assignee:
        return None
    api_key = os.getenv("PATENTSVIEW_API_KEY")  # new API requires a key
    if not api_key:
        return None  # gracefully skip until a key is configured
    try:
        q = {
            "_and": [
                {"_gte": {"patent_date": f"{_one_year_ago():%Y-%m-%d}"}},
                {"_text_phrase": {"assignees.assignee_organization": assignee}},
            ]
        }
        r = requests.get(
            "https://search.patentsview.org/api/v1/patent/",
            params={"q": __import__("json").dumps(q), "f": '["patent_id"]'},
            headers={**_UA, "X-Api-Key": api_key}, timeout=_TIMEOUT,
        )
        r.raise_for_status()
        return {"patent_grants_12mo": int((r.json() or {}).get("total_hits") or 0)}
    except Exception as e:
        log.debug("USPTO query failed: %s", e)
        return None
