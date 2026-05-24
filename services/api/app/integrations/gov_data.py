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


def _first_token(name: str) -> str:
    """Leading significant word of an org name, uppercased. Used to build a
    prefix match against openFDA's `sponsor_name` keyword field (which stores
    full phrases like 'JANSSEN BIOTECH', not the parent brand alone)."""
    for tok in (name or "").replace("&", " ").split():
        t = "".join(ch for ch in tok if ch.isalnum())
        if len(t) >= 3:
            return t.upper()
    return ""


def fetch_fda_drug_signals(sponsor_names: list[str]) -> dict | None:
    """openFDA: count drug approvals (drugsfda) + recent recalls (enforcement)
    for a list of candidate sponsor-name variants. Returns counts or None.

    Matching is keyed off the leading token of each variant:
      - drugsfda.sponsor_name is a *keyword* field storing full uppercase
        phrases ('JANSSEN PHARMS'); a bare token or quoted brand never matches,
        so we OR prefix-wildcards (`JANSSEN*`).
      - enforcement.openfda.manufacturer_name is *analyzed*, so a bare token
        ('Janssen') matches inside 'Janssen Pharmaceuticals, Inc.'.
    """
    if not sponsor_names:
        return None
    tokens = sorted({t for n in sponsor_names[:6] if (t := _first_token(n))})
    if not tokens:
        return None

    approvals = _fda_count(
        "https://api.fda.gov/drug/drugsfda.json",
        "sponsor_name:(" + " ".join(f"{t}*" for t in tokens) + ")",
    )
    recalls = _fda_count(
        "https://api.fda.gov/drug/enforcement.json",
        "openfda.manufacturer_name:(" + " ".join(tokens) + ")"
        f" AND report_date:[{_one_year_ago():%Y%m%d} TO 99991231]",
    )
    if approvals is None and recalls is None:
        return None
    return {
        "fda_approvals_total": approvals,
        "fda_recall_count_12mo": recalls,
    }


def _fda_url(base: str, search: str) -> str:
    """openFDA wants `+` as the space/AND/TO separator in the raw query string —
    requests' param-encoding turns `+` into %2B and breaks the boolean grammar.
    We pre-encode here: spaces → `+`, brackets percent-encoded, operators left
    literal, and pass a fully-formed URL so requests does not re-encode it."""
    enc = (
        search.replace(" ", "+")
        .replace("[", "%5B")
        .replace("]", "%5D")
    )
    return f"{base}?search={enc}&limit=1"


def _fda_count(base: str, search: str) -> int | None:
    try:
        r = requests.get(_fda_url(base, search), headers=_UA, timeout=_TIMEOUT)
        if r.status_code == 404:
            return 0  # openFDA returns 404 when zero matches
        r.raise_for_status()
        meta = (r.json() or {}).get("meta", {})
        return int(((meta.get("results") or {}).get("total")) or 0)
    except Exception as e:
        log.debug("openFDA query failed (%s): %s", base, e)
        return None


def fetch_usaspending_awards(recipient: str) -> dict | None:
    """USASpending: total federal contract obligations to a recipient over the
    last 12 months.

    Uses spending_by_category/recipient (not spending_by_award): the award-level
    "Award Amount" is the contract's *lifetime* ceiling — summing it for a top
    contractor like Lockheed (multi-year, multi-billion awards) wildly overstates
    annual activity. The category endpoint aggregates period `federal_action_obligation`
    within `time_period`, giving a sane 12-month figure. recipient_search_text is
    fuzzy, so we keep only rows whose name carries the recipient's leading token.
    """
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
        "limit": 100,
    }
    try:
        r = requests.post(
            "https://api.usaspending.gov/api/v2/search/spending_by_category/recipient/",
            json=body, headers=_UA, timeout=_TIMEOUT,
        )
        r.raise_for_status()
        results = (r.json() or {}).get("results") or []
        key = _first_token(recipient)
        rows = [x for x in results if key and key in (x.get("name") or "").upper()]
        total = sum(float(x.get("amount") or 0) for x in rows)
        return {"gov_award_usd_12mo": round(total, 2), "gov_award_count": len(rows)}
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
