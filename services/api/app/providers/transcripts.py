"""Transcript provider router.

FMP Ultimate is the default primary source. API Ninjas is retained as an
optional fallback for local experiments or temporary coverage gaps.
"""
from __future__ import annotations

import importlib
import os
from typing import Any

_PROVIDERS = {
    "fmp": "app.providers.fmp_transcripts",
    "financial_modeling_prep": "app.providers.fmp_transcripts",
    "api_ninjas": "app.providers.api_ninjas",
}
_last_error: dict[str, Any] | None = None


def provider_order() -> list[str]:
    raw = (
        os.getenv("TRANSCRIPT_PROVIDER_ORDER")
        or os.getenv("DRIVER_TRANSCRIPT_PROVIDERS")
        or "fmp"
    )
    out: list[str] = []
    for part in raw.split(","):
        key = part.strip().lower().replace("-", "_")
        if key and key in _PROVIDERS and key not in out:
            out.append(key)
    return out or ["fmp"]


def _load(name: str):
    return importlib.import_module(_PROVIDERS[name])


def has_configured_provider() -> bool:
    for name in provider_order():
        mod = _load(name)
        configured = getattr(mod, "is_configured", None)
        if callable(configured):
            try:
                if configured():
                    return True
            except Exception:
                continue
        key_fn = getattr(mod, "_api_key", None)
        if callable(key_fn):
            try:
                if key_fn():
                    return True
            except Exception:
                continue
    return False


def last_error() -> dict[str, Any] | None:
    return dict(_last_error) if _last_error else None


def _provider_ref(name: str, t: dict[str, Any], year: int | None, quarter: int | None) -> str:
    yr = t.get("year") or year
    q = t.get("quarter") or quarter
    prefix = "fmp" if name in {"fmp", "financial_modeling_prep"} else name
    return f"{prefix}:{yr}Q{q}" if yr and q else prefix


def get_earnings_transcript(
    ticker: str,
    year: int | None = None,
    quarter: int | None = None,
) -> dict[str, Any] | None:
    """Try configured transcript providers in order and return the first hit."""
    global _last_error
    errors: list[dict[str, Any]] = []
    for name in provider_order():
        mod = _load(name)
        try:
            t = mod.get_earnings_transcript(ticker, year=year, quarter=quarter)
        except Exception as e:
            errors.append({
                "provider": name,
                "code": "provider_exception",
                "message": str(e)[:500],
                "source": "earnings transcripts",
            })
            continue
        if isinstance(t, dict) and t.get("transcript"):
            out = dict(t)
            out.setdefault("provider", "Financial Modeling Prep" if name in {"fmp", "financial_modeling_prep"} else "API Ninjas")
            out.setdefault("source_ref", _provider_ref(name, out, year, quarter))
            _last_error = None
            return out
        err_fn = getattr(mod, "last_error", None)
        if callable(err_fn):
            try:
                err = err_fn()
            except Exception:
                err = None
            if err:
                errors.append({**err, "provider_key": name})
    _last_error = {
        "provider": "transcript_provider",
        "code": "all_providers_failed",
        "message": "No transcript returned by configured providers",
        "source": "earnings transcripts",
        "errors": errors[:8],
    }
    return None


def get_recent_transcripts(ticker: str, n_quarters: int = 4) -> list[dict[str, Any]]:
    if n_quarters <= 0:
        return []
    out: list[dict[str, Any]] = []
    latest = get_earnings_transcript(ticker)
    if latest:
        out.append(latest)
    year = int((latest or {}).get("year") or 0)
    quarter = int((latest or {}).get("quarter") or 0)
    seen = {(year, quarter)} if year and quarter else set()
    while len(out) < n_quarters and year and quarter:
        quarter -= 1
        if quarter < 1:
            quarter = 4
            year -= 1
        if year < 2000 or (year, quarter) in seen:
            break
        seen.add((year, quarter))
        t = get_earnings_transcript(ticker, year=year, quarter=quarter)
        if t:
            out.append(t)
    return out[:n_quarters]
