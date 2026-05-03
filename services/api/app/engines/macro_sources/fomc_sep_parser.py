"""FOMC Summary of Economic Projections (SEP) parser.

Quarterly release. Fetches the Fed's projection PDF from
`https://www.federalreserve.gov/monetarypolicy/files/fomcprojtabl<YYYYMMDD>.pdf`
and extracts central tendency + range columns for the projection
indicators (real GDP, unemployment, PCE inflation, federal funds
rate) at the FY+1, FY+2, FY+3, and longer-run horizons.

Returns a list of structured rows ready for the macro_outlook
upsert. Never raises.

PDF parsing uses `pdfplumber`; the SEP table layout has been stable
across releases (each indicator block has rows for "Median",
"Central tendency", "Range" with year columns at the top). The
extraction is intentionally tolerant — anything that doesn't parse
cleanly is skipped with a warning rather than failing the whole
batch.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

log = logging.getLogger(__name__)

FOMC_SEP_URL_TEMPLATE = (
    "https://www.federalreserve.gov/monetarypolicy/files/"
    "fomcprojtabl{date}.pdf"
)
FOMC_SEP_CALENDAR_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FOMC_SEP_REQUEST_TIMEOUT = float(os.getenv("FOMC_SEP_REQUEST_TIMEOUT", "30.0"))

# Pattern for hrefs that point at SEP projection-table PDFs.
_SEP_HREF_RE = re.compile(
    r"fomcprojtabl(?P<date>\d{8})\.pdf",
    re.IGNORECASE,
)

# Map the indicator names that appear in the SEP table to the
# canonical names used in the macro_outlook table.
_INDICATOR_ALIASES = {
    "change in real gdp": "real_gdp_yoy",
    "real gdp": "real_gdp_yoy",
    "unemployment rate": "unemployment",
    "pce inflation": "pce_yoy",
    "core pce inflation": "core_pce_yoy",
    "federal funds rate": "fed_funds",
    "appropriate policy path": "fed_funds",
}

_HORIZON_LABELS = ("fy1", "fy2", "fy3", "longer_run")


def discover_latest_sep_url(
    *,
    calendar_html: str | None = None,
    calendar_url: str | None = None,
) -> dict[str, Any]:
    """Discover the most recent SEP projection-table PDF URL.

    Strategy: fetch the FOMC calendar HTML, regex out every href ending in
    `fomcprojtabl<YYYYMMDD>.pdf`, sort by the embedded date, return the
    newest. The Fed's per-meeting SEP date isn't fixed (varies between the
    17th and 22nd of release months), so a hardcoded `fomcprojtabl<guessed>`
    URL 404s in many quarters — discovery is the only reliable approach.

    Args:
        calendar_html: optional pre-fetched HTML (used by tests).
        calendar_url: optional URL override for the calendar page.

    Returns:
        {"ok": True, "url": "https://...fomcprojtabl20250917.pdf",
         "date_str": "20250917"}
        {"ok": False, "reason": "<reason>"} on failure. Never raises.
    """
    if calendar_html is None:
        url = calendar_url or FOMC_SEP_CALENDAR_URL
        try:
            import requests
            resp = requests.get(url, timeout=FOMC_SEP_REQUEST_TIMEOUT)
        except Exception as e:
            log.warning("fomc_sep calendar fetch %s failed: %s", url, e)
            return {"ok": False, "reason": f"calendar_request_error:{e}"}
        if resp.status_code != 200:
            return {"ok": False, "reason": f"calendar_http_{resp.status_code}"}
        calendar_html = resp.text

    matches = _SEP_HREF_RE.findall(calendar_html or "")
    if not matches:
        return {"ok": False, "reason": "no_sep_links_found"}

    latest = max(matches)  # zero-padded YYYYMMDD sorts lexicographically
    return {
        "ok": True,
        "url": FOMC_SEP_URL_TEMPLATE.format(date=latest),
        "date_str": latest,
    }


def _fallback_known_sep_dates() -> list[str]:
    """Return a list of plausible SEP-meeting YYYYMMDD strings for the last
    ~6 quarters, in newest-first order. Used as a defensive fallback when
    calendar discovery fails — we try each URL in turn and accept the first
    that 200s.

    The Fed's SEP-bearing FOMC meetings happen quarterly, but the day-of-month
    drifts (17th-22nd of Mar/Jun/Sep/Dec). We enumerate every plausible
    weekday in those windows for the current and prior years.
    """
    from datetime import date as _date
    today = _date.today()
    years = (today.year, today.year - 1)
    months = (12, 9, 6, 3)
    out: list[str] = []
    seen: set[str] = set()
    for y in years:
        for m in months:
            for d in range(22, 16, -1):
                cand = _date(y, m, d)
                if cand > today:
                    continue
                stamp = cand.strftime("%Y%m%d")
                if stamp in seen:
                    continue
                seen.add(stamp)
                out.append(stamp)
    return out


def fetch_sep_pdf(
    date_str: str,
    *,
    url_override: str | None = None,
) -> dict[str, Any]:
    """Fetch the SEP PDF bytes for a given date stamp (YYYYMMDD).

    Returns `{"ok": bool, "content": bytes, "url": str, "reason": str?}`.
    """
    url = url_override or FOMC_SEP_URL_TEMPLATE.format(date=date_str)
    try:
        import requests
        resp = requests.get(url, timeout=FOMC_SEP_REQUEST_TIMEOUT)
    except Exception as e:
        log.warning("fomc_sep fetch %s failed: %s", url, e)
        return {"ok": False, "content": b"", "url": url, "reason": f"request_error:{e}"}

    if resp.status_code != 200:
        return {
            "ok": False,
            "content": b"",
            "url": url,
            "reason": f"http_{resp.status_code}",
        }
    return {"ok": True, "content": resp.content, "url": url}


def fetch_latest_sep_pdf(
    *,
    calendar_html: str | None = None,
    calendar_url: str | None = None,
) -> dict[str, Any]:
    """Fetch the most recent SEP PDF using calendar-page discovery, with a
    last-known-dates fallback ladder when discovery fails.

    Returns the same shape as `fetch_sep_pdf` plus a `date_str` key.
    Never raises.
    """
    discovered = discover_latest_sep_url(
        calendar_html=calendar_html, calendar_url=calendar_url,
    )
    if discovered.get("ok"):
        date_str = discovered["date_str"]
        fetched = fetch_sep_pdf(date_str, url_override=discovered["url"])
        if fetched.get("ok"):
            fetched["date_str"] = date_str
            return fetched
        log.warning(
            "fomc_sep discovered URL %s did not 200: %s",
            discovered["url"], fetched.get("reason"),
        )

    # Discovery failed (or its URL 404'd). Fall back through the known-date
    # ladder; first 200 wins.
    for cand in _fallback_known_sep_dates():
        fetched = fetch_sep_pdf(cand)
        if fetched.get("ok"):
            fetched["date_str"] = cand
            return fetched
    return {
        "ok": False,
        "content": b"",
        "url": None,
        "reason": "discovery_and_fallback_failed",
    }


def parse_sep_pdf(content: bytes) -> dict[str, Any]:
    """Parse SEP PDF content and return structured projection rows.

    Returns:
        {
            "ok": bool,
            "rows": [
                {
                    "indicator": "real_gdp_yoy",
                    "horizon": "fy1",       # fy1|fy2|fy3|longer_run
                    "median": float | None,
                    "central_tendency_low": float | None,
                    "central_tendency_high": float | None,
                    "year_label": str,      # raw year/header from PDF
                },
                ...
            ],
            "year_columns": [str, ...],
            "reason": str (only when ok=False),
        }
    """
    if not content:
        return {"ok": False, "rows": [], "year_columns": [], "reason": "empty_content"}

    try:
        import pdfplumber
    except Exception as e:  # pragma: no cover — guarded import
        log.warning("fomc_sep parser: pdfplumber unavailable: %s", e)
        return {
            "ok": False,
            "rows": [],
            "year_columns": [],
            "reason": "pdfplumber_unavailable",
        }

    text_blocks: list[str] = []
    try:
        import io

        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                t = page.extract_text() or ""
                if t.strip():
                    text_blocks.append(t)
    except Exception as e:
        log.warning("fomc_sep parser: pdfplumber open failed: %s", e)
        return {
            "ok": False,
            "rows": [],
            "year_columns": [],
            "reason": f"pdfplumber_error:{e}",
        }

    full_text = "\n".join(text_blocks)
    if not full_text.strip():
        return {"ok": False, "rows": [], "year_columns": [], "reason": "no_text"}

    return _parse_sep_text(full_text)


def _parse_sep_text(full_text: str) -> dict[str, Any]:
    """Parse the extracted text into structured rows.

    Two layouts in the wild are supported:

    1. Multi-row "tutorial" layout (the synthetic fixture and some
       legacy releases): indicator header, year header, then separate
       Median / Central tendency / Range rows.

    2. Single-line "production" layout (the actual Fed SEP table 1 since
       at least 2024): one row per indicator with all medians + CT
       ranges + range columns concatenated, e.g.
       `ChangeinrealGDP 2.4 2.3 2.1 2.0 2.2-2.5 ...`.

    The single-line layout is tried first because it's what live PDFs
    emit; it's strict (requires the right number of medians and CT
    ranges) so it falls through cleanly to the multi-row parser when
    the layout doesn't match. Anything that doesn't parse gets dropped.
    """
    single_line_rows = _parse_sep_single_line_layout(full_text)
    if single_line_rows:
        # Stick to a stable horizon set so callers can index by it.
        year_cols = sorted({r["year_label"] for r in single_line_rows})
        return {"ok": True, "rows": single_line_rows, "year_columns": year_cols}

    rows: list[dict[str, Any]] = []
    year_columns: list[str] = []

    lines = [ln.strip() for ln in full_text.split("\n") if ln.strip()]

    current_indicator: str | None = None
    current_years: list[str] = []
    median_values: list[float] = []
    ct_low_values: list[float] = []
    ct_high_values: list[float] = []

    def _flush() -> None:
        if not current_indicator or not current_years:
            return
        for idx, year in enumerate(current_years):
            horizon = _HORIZON_LABELS[idx] if idx < len(_HORIZON_LABELS) else f"fy{idx+1}"
            median = median_values[idx] if idx < len(median_values) else None
            low = ct_low_values[idx] if idx < len(ct_low_values) else None
            high = ct_high_values[idx] if idx < len(ct_high_values) else None
            if median is None and low is None and high is None:
                continue
            rows.append({
                "indicator": current_indicator,
                "horizon": horizon,
                "median": median,
                "central_tendency_low": low,
                "central_tendency_high": high,
                "year_label": year,
            })

    for line in lines:
        lower = line.lower()
        matched_alias: str | None = None
        for alias, canonical in _INDICATOR_ALIASES.items():
            if alias in lower:
                matched_alias = canonical
                break

        if matched_alias is not None:
            _flush()
            current_indicator = matched_alias
            current_years = []
            median_values = []
            ct_low_values = []
            ct_high_values = []
            continue

        if current_indicator is None:
            continue

        if not current_years:
            year_tokens = re.findall(r"\b(20\d{2}|Longer run|longer run)\b", line)
            if year_tokens and len(year_tokens) >= 2:
                current_years = [t.lower().replace(" ", "_") for t in year_tokens]
                if not year_columns:
                    year_columns = list(current_years)
                continue

        if lower.startswith("median"):
            median_values = _extract_floats(line)
        elif lower.startswith("central tendency"):
            ranges = _extract_ranges(line)
            ct_low_values = [lo for lo, _ in ranges]
            ct_high_values = [hi for _, hi in ranges]
        elif lower.startswith("range"):
            # We don't persist the full range today, but parse it
            # so it's available if a downstream consumer asks.
            pass

    _flush()

    return {
        "ok": True,
        "rows": rows,
        "year_columns": year_columns,
    }


_NUMBER_RE = re.compile(r"-?\d+\.\d+")
_RANGE_RE = re.compile(r"(-?\d+\.\d+)\s*[–\-—]\s*(-?\d+\.\d+)")

# Indicator aliases for the no-space single-line layout (`extract_text`
# typically emits "ChangeinrealGDP" — alphanum only, lowercased).
_SINGLE_LINE_INDICATOR_ALIASES = (
    ("changeinrealgdp", "real_gdp_yoy"),
    ("realgdp", "real_gdp_yoy"),
    ("unemploymentrate", "unemployment"),
    ("corepceinflation", "core_pce_yoy"),
    ("pceinflation", "pce_yoy"),
    ("federalfundsrate", "fed_funds"),
)


def _parse_sep_single_line_layout(full_text: str) -> list[dict[str, Any]]:
    """Parse the production single-row-per-indicator SEP layout.

    Real Fed SEP Table 1 lines look like (whitespace approximate, the
    PDF text extractor strips spaces inside indicator names):

        ChangeinrealGDP 2.4 2.3 2.1 2.0 2.2-2.5 2.0-2.4 2.0-2.3 1.8-2.0 2.1-2.7 2.0-2.7 1.8-2.7 1.7-2.5

    Layout: <indicator>  <median_y1..y4>  <CT_y1..y4>  <range_y1..y4>
    where y1..y4 = next year, +1, +2, longer-run.

    We discover year_labels from the first table-header line we see
    (lines containing 4 year tokens like `2026 2027 2028 Longer run`).
    We then scan subsequent lines for an alias match at the start; on
    a match, the first 4 floats are medians, the next 4 ranges are CT,
    and any leftover ranges are the (unused) range row.

    Returns [] when the layout doesn't match — caller falls through to
    the multi-row parser.
    """
    lines = [ln.strip() for ln in full_text.split("\n") if ln.strip()]
    year_labels = _find_single_line_year_header(lines)
    if not year_labels:
        return []

    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for line in lines:
        canonical = _match_single_line_indicator(line)
        if not canonical:
            continue

        # Strip indicator prefix so we don't capture digits from any
        # footnote ref like "CorePCEinflation4".
        body = re.sub(r"^[A-Za-z]+\d?", "", line, count=1).strip()

        # Position-based tokenization handles the awkward case where
        # central-tendency or range cells collapse to a point value
        # (e.g. PCE longer-run "2.0" instead of "2.0-2.0"). We walk
        # left-to-right and classify each token as either a (low, high)
        # range or a standalone float, preserving order.
        tokens = _tokenize_sep_value_line(body)
        n = len(year_labels)
        if len(tokens) < n:
            continue

        # First n tokens MUST be medians. If any of those are ranges
        # something's off (median row never has ranges) — skip.
        if any(isinstance(t, tuple) for t in tokens[:n]):
            continue

        median_floats = tokens[:n]
        ct_tokens = tokens[n : 2 * n]

        for i, year in enumerate(year_labels):
            try:
                median_val = float(median_floats[i])
            except (TypeError, ValueError):
                continue
            ct_low: float | None = None
            ct_high: float | None = None
            if i < len(ct_tokens):
                tok = ct_tokens[i]
                if isinstance(tok, tuple):
                    try:
                        ct_low, ct_high = float(tok[0]), float(tok[1])
                    except (TypeError, ValueError):
                        pass
                else:
                    try:
                        v = float(tok)
                        ct_low = ct_high = v
                    except (TypeError, ValueError):
                        pass
            horizon = _HORIZON_LABELS[i] if i < len(_HORIZON_LABELS) else f"fy{i+1}"
            key = (canonical, horizon)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            rows.append({
                "indicator": canonical,
                "horizon": horizon,
                "median": median_val,
                "central_tendency_low": ct_low,
                "central_tendency_high": ct_high,
                "year_label": year,
            })
    return rows


def _tokenize_sep_value_line(body: str) -> list:
    """Walk a SEP value-row body left-to-right, returning an ordered list
    where each entry is either a `(low_str, high_str)` tuple (a range)
    or a single numeric string (a point value). The Fed table renders
    collapsed-CT or collapsed-range cells as bare floats, which a
    range-only `findall` would silently drop and shift downstream
    indexing.
    """
    tokens: list = []
    pos = 0
    range_pat = _RANGE_RE
    number_pat = _NUMBER_RE
    while pos < len(body):
        rng = range_pat.search(body, pos)
        num = number_pat.search(body, pos)
        if num is None:
            break
        if rng is not None and rng.start() == num.start():
            tokens.append((rng.group(1), rng.group(2)))
            pos = rng.end()
        else:
            tokens.append(num.group(0))
            pos = num.end()
    return tokens


def _find_single_line_year_header(lines: list[str]) -> list[str]:
    """Locate the year-column header that precedes the indicator rows.

    The PDF text extractor often joins it across two physical lines
    (e.g. `2026 2027 2028 Longer\nrun`); we scan a 2-line window.
    """
    for i, line in enumerate(lines):
        joined = line + " " + (lines[i + 1] if i + 1 < len(lines) else "")
        years = re.findall(r"\b20\d{2}\b", joined)
        has_longer_run = "longer" in joined.lower() and "run" in joined.lower()
        if len(years) >= 3 and has_longer_run:
            unique_years: list[str] = []
            for y in years:
                if y not in unique_years:
                    unique_years.append(y)
            unique_years = unique_years[:3]
            return unique_years + ["longer_run"]
    return []


def _match_single_line_indicator(line: str) -> str | None:
    """Match the leading indicator alias on a SEP table line."""
    leading = re.match(r"[A-Za-z]+\d?", line)
    if not leading:
        return None
    token = leading.group(0).lower()
    for alias, canonical in _SINGLE_LINE_INDICATOR_ALIASES:
        if token == alias:
            return canonical
    return None


def _extract_floats(line: str) -> list[float]:
    return [float(m) for m in _NUMBER_RE.findall(line)]


def _extract_ranges(line: str) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for m in _RANGE_RE.finditer(line):
        try:
            out.append((float(m.group(1)), float(m.group(2))))
        except (TypeError, ValueError):
            continue
    return out


def fetch_and_parse(
    date_str: str | None = None,
    *,
    url_override: str | None = None,
) -> dict[str, Any]:
    """Convenience wrapper: fetch + parse + tag with the as_of_date.

    When `date_str` is empty/None and no `url_override` is given, falls back
    to calendar-page discovery to find the most recent SEP PDF. When
    `date_str` is given, fetches that specific stamp directly (legacy path
    for backfills and tests).

    Returned rows are tagged with an ISO `as_of_date` (YYYY-MM-DD).
    """
    if not date_str and not url_override:
        fetched = fetch_latest_sep_pdf()
        if not fetched.get("ok"):
            return {
                "ok": False,
                "as_of_date": _today_iso_for_failure(),
                "rows": [],
                "reason": fetched.get("reason"),
                "url": fetched.get("url"),
            }
        resolved_date_str = fetched.get("date_str") or ""
        parsed = parse_sep_pdf(fetched["content"])
        parsed["as_of_date"] = _date_str_to_iso(resolved_date_str)
        parsed["url"] = fetched.get("url")
        return parsed

    fetched = fetch_sep_pdf(date_str or "", url_override=url_override)
    if not fetched["ok"]:
        return {
            "ok": False,
            "as_of_date": _date_str_to_iso(date_str or ""),
            "rows": [],
            "reason": fetched.get("reason"),
            "url": fetched.get("url"),
        }
    parsed = parse_sep_pdf(fetched["content"])
    parsed["as_of_date"] = _date_str_to_iso(date_str or "")
    parsed["url"] = fetched.get("url")
    return parsed


def _today_iso_for_failure() -> str:
    from datetime import date as _date
    return _date.today().isoformat()


def _date_str_to_iso(date_str: str) -> str:
    if len(date_str) == 8 and date_str.isdigit():
        return f"{date_str[0:4]}-{date_str[4:6]}-{date_str[6:8]}"
    return date_str
