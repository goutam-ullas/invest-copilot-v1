"""Financial Modeling Prep provider for earnings call transcripts.

Primary source for Dawo production when the account is on FMP Ultimate.
FMP's current site advertises transcript coverage under the Ultimate plan,
while its public docs still show both stable and legacy transcript routes.
This adapter tries stable first, then legacy routes, and normalizes every
successful response into the same shape previously used by API Ninjas.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from ..integrations import fmp

log = logging.getLogger(__name__)

_last_error: dict[str, Any] | None = None


def _record_error(code: str, message: str, *, status_code: int | None = None, endpoint: str | None = None) -> None:
    global _last_error
    _last_error = {
        "provider": "Financial Modeling Prep",
        "code": code,
        "message": message[:500],
        "source": "earnings transcripts",
        **({"status_code": int(status_code)} if status_code is not None else {}),
        **({"endpoint": endpoint} if endpoint else {}),
    }


def _record_fmp_error(endpoint: str) -> None:
    err = fmp.last_error()
    if err:
        _record_error(
            str(err.get("code") or "provider_error"),
            str(err.get("message") or "FMP transcript request failed"),
            status_code=err.get("status_code"),
            endpoint=str(err.get("endpoint") or endpoint),
        )
    else:
        _record_error("no_data", "No transcript returned by FMP", endpoint=endpoint)


def last_error() -> dict[str, Any] | None:
    return dict(_last_error) if _last_error else None


def is_configured() -> bool:
    return bool(fmp._api_key())  # noqa: SLF001 - provider modules share the FMP integration key.


def _as_int(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip().upper().replace("Q", "")
        if not s:
            return None
        v = s
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _text_from_content(v: Any) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        parts: list[str] = []
        for item in v:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                speaker = str(item.get("speaker") or item.get("name") or "").strip()
                text = str(item.get("text") or item.get("content") or item.get("transcript") or "").strip()
                if text:
                    parts.append(f"{speaker}: {text}" if speaker else text)
        return "\n".join(parts)
    if isinstance(v, dict):
        return _text_from_content(v.get("content") or v.get("transcript") or v.get("text"))
    return ""


def _rows(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("data", "transcripts", "content"):
            nested = data.get(key)
            if isinstance(nested, list):
                return [x for x in nested if isinstance(x, dict)]
        return [data]
    return []


def _quarter_from_row(row: dict[str, Any], fallback: int | None = None) -> int | None:
    return _as_int(row.get("quarter") or row.get("fiscalQuarter") or row.get("period") or fallback)


def _year_from_row(row: dict[str, Any], fallback: int | None = None) -> int | None:
    year = _as_int(row.get("year") or row.get("fiscalYear") or fallback)
    if year:
        return year
    date_raw = row.get("date") or row.get("callDate") or row.get("publishedDate")
    if date_raw:
        try:
            return datetime.fromisoformat(str(date_raw)[:10]).year
        except Exception:
            return None
    return None


def _normalize(
    data: Any,
    symbol: str,
    *,
    year: int | None = None,
    quarter: int | None = None,
) -> dict[str, Any] | None:
    sym = symbol.strip().upper()
    for row in _rows(data):
        yr = _year_from_row(row, year)
        q = _quarter_from_row(row, quarter)
        if year is not None and yr is not None and int(yr) != int(year):
            continue
        if quarter is not None and q is not None and int(q) != int(quarter):
            continue
        transcript = _text_from_content(
            row.get("transcript")
            or row.get("content")
            or row.get("text")
            or row.get("transcriptText")
        )
        if not transcript:
            continue
        yr = yr or year
        q = q or quarter
        if not yr or not q:
            continue
        date_raw = row.get("date") or row.get("callDate") or row.get("publishedDate")
        return {
            "ticker": sym,
            "symbol": sym,
            "year": int(yr),
            "quarter": int(q),
            "date": date_raw,
            "transcript": transcript,
            "provider": "Financial Modeling Prep",
            "source_ref": f"fmp:{int(yr)}Q{int(q)}",
        }
    return None


def get_transcript_dates(ticker: str) -> list[dict[str, Any]]:
    """Return available transcript periods newest first."""
    global _last_error
    sym = ticker.strip().upper()
    if not sym:
        return []
    if not is_configured():
        _record_error("missing_api_key", "FMP_API_KEY is not set", endpoint="earning-call-transcript-dates")
        return []

    candidates = [
        ("stable/earning-call-transcript-dates", lambda: fmp._get("earning-call-transcript-dates", {"symbol": sym})),  # noqa: SLF001
        ("legacy/v4/earning_call_transcript", lambda: fmp._get_legacy("v4/earning_call_transcript", {"symbol": sym})),  # noqa: SLF001
    ]
    rows: list[dict[str, Any]] = []
    for endpoint, call in candidates:
        data = call()
        rows = _rows(data)
        if rows:
            break
        _record_fmp_error(endpoint)

    out: list[dict[str, Any]] = []
    for row in rows:
        yr = _year_from_row(row)
        q = _quarter_from_row(row)
        if yr and q:
            out.append({
                "year": int(yr),
                "quarter": int(q),
                "date": row.get("date") or row.get("callDate") or row.get("publishedDate"),
            })
    out.sort(key=lambda r: (int(r.get("year") or 0), int(r.get("quarter") or 0), str(r.get("date") or "")), reverse=True)
    if out:
        _last_error = None
    return out


def _get_specific(sym: str, year: int, quarter: int) -> dict[str, Any] | None:
    attempts = [
        ("stable/earning-call-transcript", lambda: fmp._get("earning-call-transcript", {"symbol": sym, "year": year, "quarter": quarter})),  # noqa: SLF001
        ("legacy/v3/earning_call_transcript", lambda: fmp._get_legacy(f"v3/earning_call_transcript/{sym}", {"year": year, "quarter": quarter})),  # noqa: SLF001
        ("legacy/v4/batch_earning_call_transcript", lambda: fmp._get_legacy(f"v4/batch_earning_call_transcript/{sym}", {"year": year})),  # noqa: SLF001
    ]
    for endpoint, call in attempts:
        data = call()
        normalized = _normalize(data, sym, year=year, quarter=quarter)
        if normalized:
            return normalized
        _record_fmp_error(endpoint)
    return None


def get_earnings_transcript(
    ticker: str,
    year: int | None = None,
    quarter: int | None = None,
) -> dict[str, Any] | None:
    """Fetch one earnings call transcript from FMP.

    If year/quarter is omitted, use the provider's period list to find the
    latest available call and then fetch that specific period.
    """
    global _last_error
    sym = ticker.strip().upper()
    if not sym:
        return None
    if not is_configured():
        _record_error("missing_api_key", "FMP_API_KEY is not set", endpoint="earning-call-transcript")
        return None
    if year is not None and quarter is not None:
        out = _get_specific(sym, int(year), int(quarter))
        if out:
            _last_error = None
        return out

    for row in get_transcript_dates(sym)[:8]:
        yr = _as_int(row.get("year"))
        q = _as_int(row.get("quarter"))
        if not yr or not q:
            continue
        out = _get_specific(sym, yr, q)
        if out:
            _last_error = None
            return out
    _record_error("no_data", f"No FMP transcript found for {sym}", endpoint="earning-call-transcript")
    return None


def get_recent_transcripts(ticker: str, n_quarters: int = 4) -> list[dict[str, Any]]:
    if n_quarters <= 0:
        return []
    out: list[dict[str, Any]] = []
    for row in get_transcript_dates(ticker)[: max(n_quarters * 2, n_quarters)]:
        yr = _as_int(row.get("year"))
        q = _as_int(row.get("quarter"))
        if not yr or not q:
            continue
        t = get_earnings_transcript(ticker, year=yr, quarter=q)
        if t:
            out.append(t)
        if len(out) >= n_quarters:
            break
    return out
