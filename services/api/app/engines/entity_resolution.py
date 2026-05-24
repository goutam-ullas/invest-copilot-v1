from __future__ import annotations

"""
Entity resolution (Phase 3 foundation).

Maps a ticker to the external-entity identifiers the independent-data engines
match on (FDA sponsor names, USASpending recipient, USPTO assignee, Wikipedia
title, GitHub org, app-store id). Order of precedence:

  1. Curated overrides (app/engines/data/entity_overrides.json) — confidence 1.0.
  2. The cached symbol_entity_map row, if present.
  3. Deterministic derivation from the company name — confidence ~0.5.

Engines pass the company name they already hold (from the briefing) so the
common path needs no DB round-trip. Returns dict | None; never raises.
"""

import json
import logging
import os
import re
from functools import lru_cache
from typing import Any

log = logging.getLogger(__name__)

_OVERRIDES_PATH = os.path.join(os.path.dirname(__file__), "data", "entity_overrides.json")

# Corporate suffixes stripped to form a cleaner match candidate.
_SUFFIX_RE = re.compile(
    r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|llc|lp|"
    r"holdings?|group|sa|ag|nv|se|the)\b\.?",
    re.IGNORECASE,
)
_PUNCT_RE = re.compile(r"[.,&]")


@lru_cache(maxsize=1)
def _load_overrides() -> dict:
    try:
        if os.path.exists(_OVERRIDES_PATH):
            with open(_OVERRIDES_PATH, "r") as f:
                return json.load(f) or {}
    except Exception as e:
        log.warning("entity_resolution: overrides load failed: %s", e)
    return {}


def iter_override_profiles() -> list[dict]:
    """Profiles ({symbol, company_name, sector}) for the curated override set —
    drives the v1 scheduled backfill of the regulatory / alt-demand engines.
    Broaden with a live universe name/sector feed at enable-time."""
    out: list[dict] = []
    for sym, v in _load_overrides().items():
        if sym.startswith("_") or not isinstance(v, dict):
            continue
        out.append({
            "symbol": sym,
            "company_name": v.get("company_name"),
            "sector": v.get("sector"),
        })
    return out


def _clean(name: str) -> str:
    n = _PUNCT_RE.sub(" ", name or "")
    n = _SUFFIX_RE.sub(" ", n)
    return re.sub(r"\s+", " ", n).strip()


def resolve(symbol: str, company_name: str | None = None, conn: Any = None) -> dict | None:
    """Resolve a ticker to external-entity ids. `company_name` (when supplied)
    drives the derivation path without a DB hit."""
    symbol = (symbol or "").strip().upper()
    if not symbol:
        return None

    # 1) Curated override wins — merged OVER the name-derived base so an
    #    override only needs to specify the SPECIAL fields (sector, github_org,
    #    tricky FDA sponsor variants); wikipedia_title / usaspending_recipient /
    #    uspto_assignee fall back to derivation from company_name.
    ov = _load_overrides().get(symbol)
    if isinstance(ov, dict):
        base = _derive(symbol, ov.get("company_name")) or {"symbol": symbol}
        merged = {**base, **{k: v for k, v in ov.items() if v is not None}}
        merged["source"] = "override"
        merged["match_confidence"] = 1.0
        return merged

    # 2) Cached map row.
    if company_name is None and conn is not None:
        try:
            from sqlalchemy import text
            row = conn.execute(
                text("SELECT * FROM symbol_entity_map WHERE symbol = :s LIMIT 1"),
                {"s": symbol},
            ).fetchone()
            if row:
                m = dict(row._mapping)
                fda = m.get("fda_sponsor_names")
                if isinstance(fda, str):
                    try:
                        fda = json.loads(fda)
                    except Exception:
                        fda = None
                return {
                    "symbol": symbol,
                    "company_name": m.get("company_name"),
                    "fda_sponsor_names": fda,
                    "usaspending_recipient": m.get("usaspending_recipient"),
                    "uspto_assignee": m.get("uspto_assignee"),
                    "wikipedia_title": m.get("wikipedia_title"),
                    "github_org": m.get("github_org"),
                    "appstore_id": m.get("appstore_id"),
                    "match_confidence": m.get("match_confidence"),
                    "source": m.get("source") or "map",
                }
            company_name = None  # fall through to derive (no row)
        except Exception:
            pass

    # 3) Derive from company name.
    return _derive(symbol, company_name)


def _derive(symbol: str, company_name: str | None) -> dict | None:
    """Deterministic entity-id derivation from a company name. None when no
    usable name."""
    if not company_name:
        return None
    cleaned = _clean(company_name)
    if not cleaned:
        return None
    return {
        "symbol": symbol,
        "company_name": company_name,
        # FDA/USASpending/USPTO match on org names — provide both the full and
        # the suffix-stripped variant as candidates (gov_data keys off the
        # leading token, so the parent name resolves most sponsors/recipients).
        "fda_sponsor_names": list({company_name, cleaned}),
        "usaspending_recipient": company_name.upper(),
        "uspto_assignee": cleaned,
        # Wikipedia articles usually carry the legal name ("Apple Inc.").
        "wikipedia_title": company_name,
        # github_org / appstore_id are unreliable from a name — override-only.
        "github_org": None,
        "appstore_id": None,
        "match_confidence": 0.5,
        "source": "auto",
    }
