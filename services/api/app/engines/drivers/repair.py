"""Deterministic repairs for driver reads that fail the integrity gate.

The audit gate is allowed to block. This module is allowed to fix only the
small set of failures whose root cause is structural and whose repair is
mechanical: expression sign, impossible ratio basis, a segment partition that
failed identity, or a stale-data refresh through existing source pipelines. It
does not invent observations or source facts.
"""
from __future__ import annotations

import copy
import json
import logging
import re
from typing import Any

from sqlalchemy import text

from . import model as M
from .store import latest_structure, set_status, store_structure

log = logging.getLogger(__name__)

REFRESH_DIAGNOSTIC_KEYS = (
    "ok", "xbrl", "company_segments", "press_release", "press_release_stats",
    "fmp_statement", "fmp_statement_stats",
    "derived", "material_8k_fetch", "filing_events", "cross_entity",
    "transcript", "transcript_stats", "filing", "filing_stats", "coverage",
    "statements", "strategy", "target_periods", "company_segments_fetch",
    "press_release_docs", "filing_docs",
    "remaining_stale",
)

CASE_USEFULNESS_WARNING_CODES = {
    "usefulness_missing_case",
    "usefulness_stale_case",
    "usefulness_unbalanced_case",
    "usefulness_case_misses_top_driver",
}
STALE_REPAIR_WARNING_CODES = {
    "stale_material_driver",
    "stale_displayed_driver",
}
MISSING_PRINT_REPAIR_BLOCKER_CODES = {
    "issuer_driver_missing_print_material",
    "issuer_driver_invalid_admitted",
    "issuer_driver_invalid_headline",
    "issuer_driver_invalid_path",
    "issuer_driver_invalid_ruler",
    "issuer_driver_invalid_case_reference",
    "issuer_driver_invalid_fragility",
}
SUPPORT_REPAIR_KINDS = {
    "ensure_driver_watch",
    "quarantine_invalid_provider_observations",
    "refresh_driver_case",
}


def _llm_provider_diagnosis(result: dict[str, Any]) -> dict[str, Any]:
    blob = json.dumps(result or {}, default=str).lower()
    if "anthropic" in blob and "credit balance is too low" in blob:
        return {
            "provider": "Anthropic",
            "provider_key": "anthropic",
            "repair_status": "anthropic_credits_required",
        }
    if "anthropic" in blob and ("rate" in blob or "429" in blob):
        return {
            "provider": "Anthropic",
            "provider_key": "anthropic",
            "repair_status": "anthropic_rate_limit_retry_required",
        }
    if "anthropic" in blob and ("auth" in blob or "api key" in blob or "401" in blob or "403" in blob):
        return {
            "provider": "Anthropic",
            "provider_key": "anthropic",
            "repair_status": "anthropic_credentials_required",
        }
    if (result or {}).get("reason") == "llm_unavailable":
        return {"repair_status": "llm_provider_unavailable"}
    return {}


def _looks_cost_like(d: dict) -> bool:
    kind = str(d.get("kind") or "").lower()
    label = str(d.get("label") or d.get("id") or "").lower()
    return kind == "cost" or any(w in label for w in ("expense", "cost", "tax rate", "dilution"))


def _synth_margin_expr(margin_drivers: list[dict]) -> str | None:
    pos = [d["id"] for d in margin_drivers if d.get("id") and not _looks_cost_like(d)]
    neg = [d["id"] for d in margin_drivers if d.get("id") and _looks_cost_like(d)]
    if not pos and not neg:
        return None
    if pos:
        expr = " + ".join(pos)
    else:
        expr = "1"
    for did in neg:
        expr += f" - {did}"
    return expr


def _margin_driver(st: dict, did: str) -> dict | None:
    return next((d for d in (st.get("margin_drivers") or []) if d.get("id") == did), None)


def _segment_for_driver(st: dict, did: str) -> dict | None:
    wanted = str(did or "")
    for seg in st.get("segments") or []:
        sid = str(seg.get("id") or "")
        if any(d.get("id") == wanted for d in (seg.get("drivers") or [])):
            return seg
        # The valuation table may synthesize a segment carrier like
        # `<segment>_growth` even when the authored structure used a more
        # explicit driver id such as `<segment>_revenue_growth`. Repair must
        # still be able to route that generated row back to its segment.
        if sid and wanted in {f"{sid}_growth", f"{sid}_revenue_growth"}:
            return seg
    return None


def _collapse_segment_to_growth(st: dict, did: str) -> dict | None:
    seg = _segment_for_driver(st, did)
    if not seg:
        return None
    sid = str(seg.get("id") or "")
    if not sid:
        return None
    carrier = f"{sid}_growth"
    before = {
        "segment": sid,
        "drivers": copy.deepcopy(seg.get("drivers") or []),
        "growth_expr": seg.get("growth_expr"),
    }
    dids = [d.get("id") for d in (seg.get("drivers") or []) if isinstance(d, dict)]
    if len(dids) == 1 and dids[0] == carrier:
        return None
    seg["drivers"] = [{
        "id": carrier,
        "label": f"{seg.get('label') or sid} revenue growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
    }]
    seg["growth_expr"] = carrier
    st["collapsed"] = sorted(set((st.get("collapsed") or []) + [sid]))
    return {
        "kind": "collapse_stale_segment_to_growth",
        "driver_id": did,
        "segment": sid,
        "before": before,
        "after": {"driver_id": carrier, "growth_expr": carrier},
        "root_cause": "driver decomposition stayed stale after source refresh; the segment-level revenue line is the sourceable carrier",
    }


def _reported_segment_ids(symbol: str, conn) -> set[str]:
    try:
        layer = M.segment_layer_from_data(symbol, conn)
        return {
            str(s.get("id"))
            for s in (layer.get("segments") or [])
            if isinstance(s, dict) and s.get("id")
        }
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return set()


def _renormalize_segment_weights(st: dict) -> None:
    segs = [s for s in (st.get("segments") or []) if isinstance(s, dict)]
    total = 0.0
    for seg in segs:
        try:
            total += float(seg.get("weight") or 0.0)
        except (TypeError, ValueError):
            pass
    if total <= 0:
        if segs:
            each = 1.0 / len(segs)
            for seg in segs:
                seg["weight"] = each
        return
    for seg in segs:
        try:
            seg["weight"] = float(seg.get("weight") or 0.0) / total
        except (TypeError, ValueError):
            seg["weight"] = 0.0


def _remove_unobservable_segment(st: dict, symbol: str, conn, did: str) -> dict | None:
    seg = _segment_for_driver(st, did)
    if not seg:
        return None
    sid = str(seg.get("id") or "")
    if not sid:
        return None
    # If the segment is a reported issuer partition, preserve it and let
    # segment-level collapse handle the repair. If it is not reported and has
    # no dated print, it is a theme, not a valuation driver.
    if sid in _reported_segment_ids(symbol, conn):
        return None
    segs = [s for s in (st.get("segments") or []) if isinstance(s, dict)]
    if len(segs) <= 1:
        return None
    before = {
        "segment": sid,
        "weight": seg.get("weight"),
        "drivers": copy.deepcopy(seg.get("drivers") or []),
        "growth_expr": seg.get("growth_expr"),
    }
    st["segments"] = [s for s in segs if str(s.get("id") or "") != sid]
    st["collapsed"] = sorted(set((st.get("collapsed") or []) + [sid]))
    _renormalize_segment_weights(st)
    return {
        "kind": "remove_unobservable_theme_segment",
        "driver_id": did,
        "segment": sid,
        "before": before,
        "after": {
            "segments": [s.get("id") for s in st.get("segments") or []],
            "weights": {s.get("id"): s.get("weight") for s in st.get("segments") or []},
        },
        "root_cause": "material driver belonged to an unreported theme segment and still had no dated issuer print after scoped source refresh",
    }


def _driver_segment_is_reported(st: dict, symbol: str, conn, did: str) -> bool:
    seg = _segment_for_driver(st, did)
    if not seg:
        return True
    sid = str(seg.get("id") or "")
    return bool(sid and sid in _reported_segment_ids(symbol, conn))


def _can_remove_unobservable_segment(st: dict, symbol: str, conn, did: str) -> bool:
    if _driver_segment_is_reported(st, symbol, conn, did):
        return False
    seg = _segment_for_driver(st, did)
    if not seg:
        return False
    segs = [s for s in (st.get("segments") or []) if isinstance(s, dict)]
    return len(segs) > 1


def _latest_driver_period(conn, symbol: str, region: str, driver_id: str, fallback: str | None = None) -> str | None:
    try:
        row = conn.execute(text("""
            SELECT MAX(period_end) FROM driver_kpi_observations
            WHERE symbol = :s AND region = :r AND driver_id = :d
        """), {"s": symbol.upper(), "r": region, "d": driver_id}).fetchone()
        pe = str(row[0])[:10] if row and row[0] else None
        return pe or (str(fallback)[:10] if fallback else None)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return str(fallback)[:10] if fallback else None


def _driver_still_stale(conn, symbol: str, region: str, driver_id: str, newest: str | None, fallback: str | None) -> bool:
    try:
        from .audit import MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS, _age_days, _quarters_between
        pe = _latest_driver_period(conn, symbol, region, driver_id, fallback)
        age = _age_days(pe)
        if age is not None and age > MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS:
            return True
        if not newest:
            return True
        q = _quarters_between(pe, newest) if pe else None
        return q is None or q >= 1
    except Exception:
        return True


def _driver_has_dated_print(conn, symbol: str, region: str, driver_id: str, fallback: dict | None = None) -> bool:
    try:
        row = conn.execute(text("""
            SELECT value, period_end, source, source_ref
            FROM driver_kpi_observations
            WHERE symbol = :s AND region = :r AND driver_id = :d
            ORDER BY period_end DESC
            LIMIT 1
        """), {"s": symbol.upper(), "r": region, "d": driver_id}).fetchone()
        if row and row[0] is not None and row[1]:
            return True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    rep = (fallback or {}).get("reported") or {}
    try:
        n = int(rep.get("n_observations") or 0)
    except (TypeError, ValueError):
        n = 0
    return bool(rep.get("value") is not None and rep.get("period_end") and n > 0)


def _driver_has_valid_dated_print(conn, symbol: str, region: str, driver_id: str, driver: dict | None = None,
                                  fallback: dict | None = None) -> bool:
    meta = driver or fallback or {"id": driver_id, "label": driver_id}
    try:
        rows = conn.execute(text("""
            SELECT value, period_end, unit, source, quote
            FROM driver_kpi_observations
            WHERE symbol = :s AND region = :r AND driver_id = :d
            ORDER BY period_end DESC
            LIMIT 12
        """), {"s": symbol.upper(), "r": region, "d": driver_id}).fetchall()
        for value, period_end, unit, source, quote in rows:
            if value is None or not period_end:
                continue
            reason = _bad_observation_reason(meta, float(value), unit, source, quote)
            if not reason:
                return True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    rep = (fallback or {}).get("reported") or {}
    try:
        n = int(rep.get("n_observations") or 0)
    except (TypeError, ValueError):
        n = 0
    if not (rep.get("value") is not None and rep.get("period_end") and n > 0):
        return False
    reason = _bad_observation_reason(meta, float(rep.get("value")), rep.get("unit") or meta.get("unit"),
                                     rep.get("source"), rep.get("quote"))
    return reason is None


def _repair_direction(st: dict, did: str) -> dict | None:
    md = _margin_driver(st, did)
    if md:
        before_kind = md.get("kind")
        desired_kind = "cost" if _looks_cost_like(md) else "rate"
        md["kind"] = desired_kind
        expr = _synth_margin_expr(st.get("margin_drivers") or [])
        if expr and expr.replace(" ", "") != str(st.get("margin_expr") or "").replace(" ", ""):
            before = st.get("margin_expr")
            st["margin_expr"] = expr
            return {"kind": "rewrite_margin_expr", "driver_id": did, "before": before, "after": expr,
                    "root_cause": "margin expression sign contradicted the driver's semantics"}
        if before_kind != desired_kind:
            return {"kind": "refresh_margin_semantics", "driver_id": did, "before": before_kind, "after": desired_kind,
                    "root_cause": "driver kind metadata was inconsistent with its label"}
        return None

    seg = _segment_for_driver(st, did)
    if seg and len(seg.get("drivers") or []) == 1 and (seg.get("growth_expr") or "").strip() != did:
        before = seg.get("growth_expr")
        seg["growth_expr"] = did
        return {"kind": "rewrite_single_driver_growth_expr", "driver_id": did, "segment": seg.get("id"),
                "before": before, "after": did,
                "root_cause": "single-driver segment expression did not equal the driver"}
    return None


def _replace_margin_with_operating(st: dict, did: str) -> dict | None:
    if not _margin_driver(st, did) or did == "operating_margin":
        return None
    before = {"margin_drivers": copy.deepcopy(st.get("margin_drivers") or []), "margin_expr": st.get("margin_expr")}
    st["margin_drivers"] = [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio",
                             "kind": "rate", "history_source": "xbrl"}]
    st["margin_expr"] = "operating_margin"
    st["margin_basis"] = "operating_margin"
    return {"kind": "replace_invalid_margin_with_operating_margin", "driver_id": did, "before": before,
            "after": {"margin_drivers": st["margin_drivers"], "margin_expr": st["margin_expr"]},
            "root_cause": "ratio driver value was outside possible bounds or on the wrong denominator"}


def _identity_fallback(symbol: str, conn) -> tuple[dict, dict, dict]:
    st, ident, reason = M.fallback_structure(symbol, conn)
    return st, ident, {"kind": "collapse_to_identity_safe_total_model", "root_cause": "segment layer failed identity",
                       "after": "total revenue growth x operating margin", "reason": reason}


def _identity_for(symbol: str, conn, st: dict) -> dict:
    layer = M.segment_layer_from_data(symbol, conn)
    reported = M.reported_segment_growth(layer)
    reported["operating_margin"] = M.operating_margin_by_fy(symbol, conn)
    return M.identity_check(st, reported, layer.get("revenue_by_fy") or {}, layer.get("segment_revenue_by_fy"))


def _same_structure(a: dict, b: dict) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def _ensure_driver_watch(symbol: str, region: str, read: dict, conn, driver_id: str) -> dict[str, Any]:
    from .watches import ensure_driver_watch

    row = (read.get("drivers") or {}).get(driver_id) or {}
    res = ensure_driver_watch(conn, symbol, region, driver_id, row)
    return {
        "kind": "ensure_driver_watch",
        "driver_id": driver_id,
        "root_cause": "top valuation driver lacked a watch condition",
        "after": res,
    }


def _refresh_driver_case(symbol: str, region: str, read: dict, conn, *, focus_driver_id: str | None = None) -> dict[str, Any]:
    from . import case as C

    pack = C.build_pack(read)
    res = C.deterministic_case(pack, focus_driver_id=focus_driver_id)
    stored = False
    if res.get("ok"):
        stored = C.store(conn, symbol, region, int(((read.get("structure") or {}).get("version")) or 0), res)
    after = {k: res.get(k) for k in ("reason", "case_id", "model", "leaks_caught", "error", "repair_reason") if k in res}
    after["ok"] = bool(res.get("ok") and stored)
    if res.get("ok"):
        after["generated"] = True
        after["deterministic"] = res.get("model") == "deterministic_case_bridge"
        after["stored"] = stored
    else:
        after.update(_llm_provider_diagnosis(res))
    return {
        "kind": "refresh_driver_case",
        "root_cause": "cached case was missing, stale, unbalanced, or not tied to the load-bearing driver",
        "after": after,
    }


def _driver_by_id(structure: dict, read: dict, driver_id: str) -> dict:
    for d in M.all_drivers(structure):
        if str(d.get("id") or "") == driver_id:
            return d
    return (read.get("drivers") or {}).get(driver_id) or {"id": driver_id, "label": driver_id}


_NEGATIVE_GROWTH = re.compile(r"\b(decreased|declined|down|fell|dropped|lower)\b", re.I)
_MARGIN_METRIC = re.compile(r"\b(gross margin|operating margin|ebitda margin|margin was|margin of|gross profit|operating income|income from operations)\b", re.I)
_LOCALITY_GENERIC = {"growth", "revenue", "revenues", "change", "rate", "ratio", "margin", "the", "and", "of", "in", "per",
                     "total", "net", "annual", "quarterly", "year", "operating", "gross", "services", "products"}
_ALIAS_STOPWORDS = (_LOCALITY_GENERIC - {"services", "products"}) | {
    "sales", "sale", "growth", "grow", "grows", "grew", "yoy", "yo", "over", "yearly",
    "segment", "line", "business", "reported", "constant", "currency",
}
_REVENUE_MEASURE = re.compile(r"\b(revenue|revenues|sales|net sales)\b", re.I)


def _driver_alias_word_sets(driver: dict) -> list[list[str]]:
    phrases = [
        str(driver.get("stated_as") or ""),
        str(driver.get("label") or ""),
        str(driver.get("id") or "").replace("_", " "),
        str(driver.get("segment") or "").replace("_", " "),
    ]
    out: list[list[str]] = []
    for phrase in phrases:
        words = []
        for word in re.split(r"[^a-z0-9]+", phrase.lower()):
            if len(word) > 2 and word not in _ALIAS_STOPWORDS and word not in words:
                words.append(word)
        if words and words not in out:
            out.append(words)
    return out


def _quote_matches_driver_alias(driver: dict, quote_norm: str) -> bool:
    for words in _driver_alias_word_sets(driver):
        if len(words) == 1 and words[0] in quote_norm:
            return True
        if len(words) >= 2 and all(w in quote_norm for w in words):
            return True
    return False


def _driver_anchor_position(driver: dict, quote_norm: str) -> int | None:
    try:
        from . import observations as O

        phrases = [
            str(driver.get("stated_as") or ""),
            str(driver.get("label") or ""),
            str(driver.get("id") or "").replace("_", " "),
        ]
        for phrase in phrases:
            p = O._norm(phrase)
            if p and p in quote_norm:
                return quote_norm.find(p)
        words: list[str] = []
        for word_set in _driver_alias_word_sets(driver):
            for word in word_set:
                if word not in words:
                    words.append(word)
        positions = [quote_norm.find(w) for w in words if quote_norm.find(w) >= 0]
        if len(positions) >= min(2, len(words)) and positions:
            return min(positions)
    except Exception:
        return None
    return None


def _reported_number_position(value: float | None, unit: str | None, quote_norm: str) -> int | None:
    if value is None:
        return None
    try:
        from . import observations as O

        for tok in O._number_tokens(float(value), unit or "pct"):
            n = O._norm(tok)
            if not n:
                continue
            pos = quote_norm.find(n)
            if pos >= 0:
                return pos
    except Exception:
        return None
    return None


def _looks_like_computed_statement_ratio(driver: dict, unit: str | None, source: str | None, quote: str) -> bool:
    if str(source or "").lower() not in {"xbrl", "fmp_statement"}:
        return False
    if (unit or driver.get("unit") or "") != "ratio":
        return False
    q = str(quote or "")
    ql = q.lower()
    return "/" in q and any(tok in ql for tok in ("revenue", "revenues", "salesrevenuenet", "revenuefromcontract", "income statement"))


def _looks_like_computed_statement_growth(driver: dict, unit: str | None, source: str | None, quote: str) -> bool:
    if str(source or "").lower() != "fmp_statement":
        return False
    if (unit or driver.get("unit") or "pct") != "pct":
        return False
    if str(driver.get("kind") or "growth").lower() != "growth":
        return False
    q = str(quote or "").lower()
    return "financial modeling prep income statement" in q and " vs " in q and "a year earlier" in q


def _looks_like_deterministic_derived_row(source: str | None, quote: str) -> bool:
    if str(source or "").lower() != "derived":
        return False
    q = str(quote or "").lower()
    return q.startswith("identity:") or q.startswith("derived:")


def _deterministic_source_computation_status(driver: dict, value: float | None, unit: str | None,
                                             source: str | None, quote: str) -> tuple[bool, str | None]:
    if str(source or "").lower() not in {"press_release", "filing", "transcript"}:
        return False, None
    q = str(quote or "").strip()
    if not q.lower().startswith("derived:"):
        return False, None
    if re.search(r"\b(expect|expects|expected|guidance|outlook|anticipate|anticipates|forecast|will be)\b", q, re.I):
        return True, "guidance_not_reported_print"
    u = unit or driver.get("unit") or "pct"
    try:
        v = float(value) if value is not None else None
    except (TypeError, ValueError):
        v = None
    if u == "ratio":
        if v is None:
            return True, "computed_ratio_missing_value"
        if v < -0.25 or v >= 0.95:
            return True, "computed_ratio_out_of_bounds"
        return True, None
    if u == "pct" and str(driver.get("kind") or "growth").lower() == "growth":
        try:
            from . import observations as O

            source_values = [x for x in O._table_money_amounts_after_derived_prefix(q) if not (1900 <= x <= 2100)]
            source_fragment = q.split(". ", 1)[-1]
            phrases = [
                str(driver.get("stated_as") or ""),
                str(driver.get("label") or "").replace(" revenue growth", "").replace(" net sales growth", "").replace(" revenue", "").replace(" growth", ""),
                str(driver.get("_segment_label") or ""),
            ]
            local_values = [x for x in O._money_amounts_after_phrase(source_fragment, phrases) if not (1900 <= x <= 2100)]
        except Exception:
            source_values = []
            local_values = []
        if len(source_values) > 2 and len(local_values) != 2 and "%" not in q.split(". ", 1)[-1]:
            return True, "ambiguous_multi_period_derived_growth"
        if v is not None and abs(v) > 5:
            return True, "computed_growth_out_of_bounds"
        return True, None
    return True, None


def _looks_like_document_level_growth_row(driver: dict, unit: str | None, source: str | None, quote: str) -> bool:
    if str(source or "").lower() not in {"press_release", "filing", "transcript"}:
        return False
    if (unit or driver.get("unit") or "pct") != "pct":
        return False
    if str(driver.get("kind") or "growth").lower() != "growth":
        return False
    q = str(quote or "")
    qn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%$.]+", " ", q.lower())).strip()
    if "a year earlier" not in q.lower() or not _quote_matches_driver_alias(driver, qn):
        return False
    numbers = re.findall(r"\(?\$?\s*\d[\d,]*(?:\.\d+)?\s*\)?", q)
    return len(numbers) >= 2


def _looks_like_company_segment_growth_row(driver: dict, unit: str | None, source: str | None, quote: str) -> bool:
    if str(source or "").lower() != "company_segments":
        return False
    if (unit or driver.get("unit") or "pct") != "pct":
        return False
    if str(driver.get("kind") or "growth").lower() != "growth":
        return False
    if "(rest of segment)" in str(driver.get("label") or "").lower():
        return False
    q = str(quote or "")
    qn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%$.]+", " ", q.lower())).strip()
    if " vs " not in q.lower() or not _REVENUE_MEASURE.search(q):
        return False
    ql = q.lower()
    return "year earlier" in ql or "prior fiscal year" in ql or "prior year" in ql or _quote_matches_driver_alias(driver, qn)


def _quote_contains_reported_number(value: float | None, unit: str | None, quote_norm: str) -> bool:
    if value is None:
        return False
    try:
        from . import observations as O

        return any((O._norm(tok) or tok) in quote_norm for tok in O._number_tokens(float(value), unit or "pct"))
    except Exception:
        return False


def _signed_table_growth_values(quote: str) -> list[float]:
    out: list[float] = []
    for sign, raw in re.findall(r"([+-])\s*(\d+(?:\.\d+)?)\s*(?:\|\s*)?%", str(quote or "")):
        try:
            v = float(raw) / 100.0
        except ValueError:
            continue
        out.append(v if sign == "+" else -v)
    return out


def _value_matches_any(value: float | None, candidates: list[float], tol: float = 0.005) -> bool:
    if value is None:
        return False
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    return any(abs(v - c) <= tol for c in candidates)


def _looks_like_driver_table_row(driver: dict, quote: str) -> bool:
    if "|" not in str(quote or ""):
        return False
    try:
        from . import observations as O

        qn = O._norm(quote)
        return _quote_matches_driver_alias(driver, qn)
    except Exception:
        return False


def _bad_observation_reason(driver: dict, value: float | None, unit: str | None, source: str | None, quote: str | None) -> str | None:
    q = str(quote or "").strip()
    label = str(driver.get("label") or driver.get("id") or "")
    if "(rest of segment)" in label.lower() and source != "company_segments":
        return "rest_of_segment_requires_company_segments_source"
    if str(source or "").lower() in {"press_release", "filing", "transcript"} and re.search(
        r"\b(expect|expects|expected|guidance|outlook|anticipate|anticipates|forecast|will be)\b", q, re.I
    ):
        return "guidance_not_reported_print"
    if _looks_like_computed_statement_ratio(driver, unit, source, q):
        return None
    if _looks_like_computed_statement_growth(driver, unit, source, q):
        return None
    if _looks_like_deterministic_derived_row(source, q):
        return None
    deterministic, deterministic_reason = _deterministic_source_computation_status(driver, value, unit, source, q)
    if deterministic:
        return deterministic_reason
    if _looks_like_document_level_growth_row(driver, unit, source, q):
        return None
    table_row_ok = _looks_like_driver_table_row(driver, q)
    if _looks_like_company_segment_growth_row(driver, unit, source, q):
        return None
    if q:
        try:
            from . import observations as O

            qn = O._norm(q)
            u = unit or driver.get("unit") or "pct"
            if table_row_ok and not _quote_contains_reported_number(value, u, qn):
                return "reported_number_not_in_quote"
            if not table_row_ok and not O._states_the_quantity(driver, qn):  # deterministic row-level repair; validator owns the rule
                return "quote_not_specific_to_driver"
            kind = str(driver.get("kind") or "growth").lower()
            if u == "pct" and kind == "growth":
                signed_growth = _signed_table_growth_values(q) if table_row_ok else []
                if signed_growth and not _value_matches_any(value, signed_growth):
                    return "reported_number_not_growth_change"
                if (
                    "revenue" in label.lower()
                    and _MARGIN_METRIC.search(q)
                    and not re.search(r"\brevenue (increased|grew|rose|decreased|declined|fell|was up|was down)\b", qn)
                ):
                    return "quote_states_margin_not_revenue_growth"
                num_pos = _reported_number_position(value, u, qn)
                anchor_pos = _driver_anchor_position(driver, qn)
                if num_pos is not None and anchor_pos is not None and num_pos + 4 < anchor_pos:
                    head = qn[:anchor_pos]
                    if re.search(r"\brevenue (increased|grew|rose|decreased|declined|fell|was)\b", head):
                        return "reported_number_not_local_to_driver"
        except Exception:
            pass
        try:
            if (unit or driver.get("unit") or "pct") == "pct" and str(driver.get("kind") or "growth").lower() == "growth":
                if value is not None and float(value) > 0 and _NEGATIVE_GROWTH.search(q):
                    return "growth_sign_contradicts_quote"
        except Exception:
            pass
    return None


def _quarantine_invalid_provider_observations(symbol: str, region: str, read: dict, conn, structure: dict,
                                              warnings: list[dict[str, Any]]) -> dict[str, Any]:
    driver_ids = sorted({
        str(w.get("driver_id"))
        for w in warnings
        if isinstance(w, dict) and w.get("code") in {"provider_contradiction", "provider_conflict", "invalid_displayed_observation"} and w.get("driver_id")
    })
    if not driver_ids:
        return {"ok": True, "deleted": 0, "drivers": []}
    params = {f"d{i}": d for i, d in enumerate(driver_ids)}
    in_clause = ", ".join(f":d{i}" for i in range(len(params)))
    try:
        rows = conn.execute(text(f"""
            SELECT id, driver_id, value, unit, source, quote
            FROM driver_kpi_observations
            WHERE symbol = :s AND region = :r AND driver_id IN ({in_clause})
        """), {"s": symbol.upper(), "r": region, **params}).fetchall()
    except Exception as e:
        conn.rollback()
        return {"ok": False, "deleted": 0, "drivers": driver_ids, "error": str(e)[:160]}
    bad_ids: list[Any] = []
    reasons: dict[str, int] = {}
    for oid, did, value, unit, source, quote in rows:
        driver = _driver_by_id(structure, read, str(did))
        reason = _bad_observation_reason(driver, float(value) if value is not None else None, unit, source, quote)
        if not reason:
            continue
        bad_ids.append(oid)
        reasons[reason] = reasons.get(reason, 0) + 1
    if not bad_ids:
        return {"ok": True, "deleted": 0, "drivers": driver_ids, "reasons": reasons}
    id_params = {f"id{i}": oid for i, oid in enumerate(bad_ids)}
    id_clause = ", ".join(f":id{i}" for i in range(len(id_params)))
    try:
        with conn.begin_nested():
            conn.execute(text(f"DELETE FROM driver_kpi_observations WHERE id IN ({id_clause})"), id_params)
        conn.commit()
        return {"ok": True, "deleted": len(bad_ids), "drivers": driver_ids, "reasons": reasons}
    except Exception as e:
        conn.rollback()
        return {"ok": False, "deleted": 0, "drivers": driver_ids, "reasons": reasons, "error": str(e)[:160]}


def repair_read(symbol: str, region: str, read: dict, conn) -> dict[str, Any]:
    """Try once to repair a gate-blocked or degraded read.

    Returns an audit-friendly object:
      {"changed": bool, "actions": [...], "unfixed": [...], "version": int?}
    """
    sym = symbol.upper()
    audit = read.get("audit") or {}
    gate = (audit.get("gate") or {})
    blockers = gate.get("blockers") or []
    warnings = gate.get("warnings") or []
    flags = audit.get("flags") or []
    provider_conflict_flags = [
        f for f in flags
        if isinstance(f, dict) and f.get("code") == "provider_conflict" and f.get("driver_id")
    ]
    items = list(blockers) + list(warnings) + provider_conflict_flags
    if not items:
        return {"ok": True, "changed": False, "actions": [], "unfixed": []}
    cur = latest_structure(conn, sym, region)
    if not cur:
        return {"ok": False, "changed": False, "actions": [], "unfixed": [{"code": "no_structure", "text": "No structure to repair"}]}
    st = copy.deepcopy(cur.get("structure") or {})
    actions: list[dict[str, Any]] = []
    unfixed: list[dict[str, Any]] = []
    identity: dict | None = cur.get("identity") or None
    refreshed_data = False
    statement_refresh_changed = False
    handled_blockers: set[int] = set()

    try:
        stale_items = [w for w in warnings if isinstance(w, dict) and w.get("code") in STALE_REPAIR_WARNING_CODES]
        stale_symbol_items = [w for w in warnings if isinstance(w, dict) and w.get("code") == "stale_symbol_financials"]
        if stale_symbol_items:
            try:
                from .observations import refresh_statement_inputs
                refreshed_statements = refresh_statement_inputs(sym, region)
                actions.append({
                    "kind": "refresh_statement_inputs",
                    "root_cause": "company revenue facts were outside the investor-read freshness window",
                    "after": refreshed_statements,
                })
                facts = refreshed_statements.get("facts") or {}
                segments = refreshed_statements.get("segments") or {}
                statement_refresh_changed = int(facts.get("inserted") or 0) > 0 or int(segments.get("count") or 0) > 0
                refreshed_data = refreshed_data or statement_refresh_changed
            except Exception as e:
                conn.rollback()
                actions.append({
                    "kind": "refresh_statement_inputs",
                    "root_cause": "company revenue facts were outside the investor-read freshness window",
                    "after": {"ok": False, "error": str(e)[:160]},
                })
        if stale_items:
            stale_after_refresh: list[dict[str, Any]] = []
            try:
                from .observations import targeted_refresh_driver_kpis
                from .audit import _newest_reported_period
                stale_driver_ids = sorted({str(w.get("driver_id")) for w in stale_items if w.get("driver_id")})
                refreshed = targeted_refresh_driver_kpis(sym, region, conn=conn, driver_ids=stale_driver_ids,
                                                         require_current_period=True)
                refreshed_data = bool(refreshed.get("ok"))
                actions.append({
                    "kind": "targeted_refresh_driver_kpis",
                    "drivers": stale_driver_ids,
                    "root_cause": "displayed driver observations were stale; scoped refresh used before any broad source read",
                    "after": {k: refreshed.get(k) for k in REFRESH_DIAGNOSTIC_KEYS if k in refreshed},
                })
                newest = _newest_reported_period(conn, sym)
                if not refreshed_data:
                    stale_after_refresh = stale_items
                else:
                    for w in stale_items:
                        did = str(w.get("driver_id") or "")
                        fallback_pe = (((read.get("drivers") or {}).get(did) or {}).get("reported") or {}).get("period_end")
                        if did and _driver_still_stale(conn, sym, region, did, newest, fallback_pe):
                            stale_after_refresh.append(w)
            except Exception as e:
                conn.rollback()
                stale_after_refresh = [{**w, "repair_error": str(e)[:160]} for w in stale_items]

            collapsed_segments: set[str] = set()
            for w in stale_after_refresh:
                did = str(w.get("driver_id") or "")
                action = _collapse_segment_to_growth(st, did) if did else None
                if action:
                    key = str(action.get("segment") or "")
                    if key not in collapsed_segments:
                        actions.append(action)
                        collapsed_segments.add(key)
                    continue
                unfixed.append({
                    **w,
                    "repair_status": "source_refresh_failed" if w.get("repair_error") else "observation_refresh_attempted_recheck_required",
                    "repair": "operator_data_gap_message",
                })

        missing_print_items = [
            b for b in blockers
            if isinstance(b, dict)
            and b.get("code") in MISSING_PRINT_REPAIR_BLOCKER_CODES
            and b.get("driver_id")
        ]
        if missing_print_items:
            pre_refresh_items: list[dict[str, Any]] = []
            refresh_items: list[dict[str, Any]] = []
            for item in missing_print_items:
                did = str(item.get("driver_id") or "")
                row = (read.get("drivers") or {}).get(did) or {}
                driver = _driver_by_id(st, read, did) if did else {}
                if did and _driver_has_valid_dated_print(conn, sym, region, did, driver, row):
                    handled_blockers.add(id(item))
                    continue
                if did and _can_remove_unobservable_segment(st, sym, conn, did):
                    pre_refresh_items.append(item)
                else:
                    refresh_items.append(item)

            for item in pre_refresh_items:
                handled_blockers.add(id(item))
                did = str(item.get("driver_id") or "")
                action = _remove_unobservable_segment(st, sym, conn, did) if did else None
                if action:
                    actions.append(action)
                else:
                    unfixed.append({
                        **item,
                        "repair_status": "theme_segment_removal_required",
                        "repair": "operator_data_gap_message",
                    })

            driver_ids = sorted({str(b.get("driver_id")) for b in refresh_items if b.get("driver_id")})
            try:
                if driver_ids:
                    from .observations import targeted_refresh_driver_kpis
                    refreshed = targeted_refresh_driver_kpis(sym, region, conn=conn, driver_ids=driver_ids,
                                                             require_current_period=False)
                    refreshed_data = refreshed_data or bool(refreshed.get("ok"))
                    actions.append({
                        "kind": "targeted_refresh_driver_kpis",
                        "drivers": driver_ids,
                        "root_cause": "displayed material driver lacked a dated issuer print; scoped source refresh runs before demotion",
                        "after": {k: refreshed.get(k) for k in REFRESH_DIAGNOSTIC_KEYS if k in refreshed},
                    })
                else:
                    refreshed = {"ok": True, "skipped": "all_missing_print_drivers_were_structural_theme_repairs"}
            except Exception as e:
                conn.rollback()
                refreshed = {"ok": False, "error": str(e)[:160]}

            collapsed_drivers: set[str] = set()
            for item in refresh_items:
                handled_blockers.add(id(item))
                did = str(item.get("driver_id") or "")
                row = (read.get("drivers") or {}).get(did) or {}
                driver = _driver_by_id(st, read, did) if did else {}
                if did and _driver_has_valid_dated_print(conn, sym, region, did, driver, row):
                    continue
                if did and not _driver_segment_is_reported(st, sym, conn, did):
                    action = _remove_unobservable_segment(st, sym, conn, did)
                    if action:
                        actions.append(action)
                        continue
                action = _collapse_segment_to_growth(st, did) if did else None
                if action:
                    if did not in collapsed_drivers:
                        actions.append({
                            **action,
                            "root_cause": "material driver remained unobserved after scoped source refresh; demoted to the issuer-reported segment carrier",
                        })
                        collapsed_drivers.add(did)
                    continue
                action = _remove_unobservable_segment(st, sym, conn, did) if did else None
                if action:
                    actions.append(action)
                    continue
                unfixed.append({
                    **item,
                    "repair_status": "source_observation_repair_required",
                    "after": refreshed,
                    "repair": "operator_data_gap_message",
                })

        taxonomy_items = [b for b in blockers if isinstance(b, dict) and b.get("code") == "issuer_driver_taxonomy_blocked"]
        if taxonomy_items:
            try:
                from . import taxonomy as TAX
                before_taxonomy = copy.deepcopy(st)
                report = TAX.admit_structure(sym, region, conn, st, repair=True)
                if report.get("status") == "pass":
                    actions.append({
                        "kind": "repair_taxonomy_admission",
                        "root_cause": "structure contained priced drivers that were not admitted by the issuer-driver taxonomy",
                        "after": {
                            "status": report.get("status"),
                            "repairs": report.get("repairs") or [],
                            "blockers": report.get("blockers") or [],
                        },
                    })
                else:
                    st = before_taxonomy
                    unfixed.append({
                        **taxonomy_items[0],
                        "repair_status": "taxonomy_generation_repair_unavailable",
                        "after": {
                            "status": report.get("status"),
                            "blockers": report.get("blockers") or [],
                            "repairs": report.get("repairs") or [],
                        },
                    })
            except Exception as e:
                conn.rollback()
                unfixed.append({
                    **taxonomy_items[0],
                    "repair_status": "taxonomy_generation_repair_failed",
                    "repair_error": str(e)[:160],
                })

        for b in blockers:
            code, did = b.get("code"), b.get("driver_id")
            if id(b) in handled_blockers:
                continue
            if code == "issuer_driver_taxonomy_blocked":
                continue
            if code == "accounting_identity_failed":
                st, identity, action = _identity_fallback(sym, conn)
                actions.append(action)
                # A fallback replaces the whole structure; other structure
                # blockers from the old version are no longer actionable.
                continue
            if code == "math_direction_inverted" and did:
                action = _repair_direction(st, str(did))
                if action:
                    actions.append(action)
                else:
                    unfixed.append({**b, "repair_status": "manual_source_or_expression_review_required"})
                continue
            if code == "accounting_ratio_out_of_bounds" and did:
                action = _replace_margin_with_operating(st, str(did))
                if action:
                    actions.append(action)
                else:
                    unfixed.append({**b, "repair_status": "source_observation_repair_required"})
                continue
            if code == "math_price_implied_miss":
                unfixed.append({**b, "repair_status": "rerun_after_structural_repairs"})
                continue
            if code == "invalid_displayed_observation":
                continue
            unfixed.append({**b, "repair_status": "no_deterministic_repair"})

        handled_warning_codes = set(STALE_REPAIR_WARNING_CODES)
        if statement_refresh_changed:
            handled_warning_codes.add("stale_symbol_financials")
        for w in [x for x in warnings if isinstance(x, dict) and x.get("code") == "usefulness_missing_watch" and x.get("driver_id")]:
            action = _ensure_driver_watch(sym, region, read, conn, str(w.get("driver_id")))
            actions.append(action)
            if (action.get("after") or {}).get("ok"):
                handled_warning_codes.add("usefulness_missing_watch")

        case_items = [x for x in warnings if isinstance(x, dict) and x.get("code") in CASE_USEFULNESS_WARNING_CODES]
        if case_items:
            focus_driver_id = next((str(x.get("driver_id")) for x in case_items if x.get("driver_id")), None)
            action = _refresh_driver_case(sym, region, read, conn, focus_driver_id=focus_driver_id)
            actions.append(action)
            if (action.get("after") or {}).get("ok"):
                handled_warning_codes.update(CASE_USEFULNESS_WARNING_CODES)

        provider_items = (
            [x for x in blockers if isinstance(x, dict) and x.get("code") == "invalid_displayed_observation"]
            +
            [x for x in warnings if isinstance(x, dict) and x.get("code") in {"provider_contradiction", "invalid_displayed_observation"}]
            + [x for x in (read.get("audit") or {}).get("flags") or []
               if isinstance(x, dict) and x.get("code") in {"provider_conflict", "invalid_displayed_observation"}]
        )
        if provider_items:
            after = _quarantine_invalid_provider_observations(sym, region, read, conn, st, provider_items)
            actions.append({
                "kind": "quarantine_invalid_provider_observations",
                "root_cause": "provider observations included rows whose quote did not state the driver or whose sign contradicted the quote",
                "after": after,
            })
            if after.get("ok") and int(after.get("deleted") or 0) > 0:
                handled_warning_codes.add("provider_contradiction")
                handled_warning_codes.add("invalid_displayed_observation")
            elif any(isinstance(x, dict) and x.get("code") == "invalid_displayed_observation" for x in provider_items):
                for x in provider_items:
                    if isinstance(x, dict) and x.get("code") == "invalid_displayed_observation":
                        unfixed.append({**x, "repair_status": "invalid_observation_quarantine_required"})

        rationale_items = [x for x in warnings if isinstance(x, dict) and x.get("code") == "read_rationale_stale_or_contradictory"]
        if rationale_items:
            from . import coherence as COH
            repaired_st, findings = COH.repair_structure_rationale(sym, st)
            if findings:
                st = repaired_st
                actions.append({
                    "kind": "rewrite_structure_rationale",
                    "root_cause": "investor_facing_rationale_did_not_match_active_structure",
                    "after": {"ok": True, "findings": findings},
                })
                handled_warning_codes.add("read_rationale_stale_or_contradictory")

        for w in warnings:
            if not isinstance(w, dict) or w.get("code") in handled_warning_codes:
                continue
            code = w.get("code")
            if code == "kernel_gap_unexplained":
                status = "kernel_reconciliation_required"
            elif code == "kernel_inputs_reconciliation_required":
                status = "kernel_input_reconciliation_required"
            elif code == "street_gap_unexplained":
                status = "consensus_reconciliation_required"
            elif code == "forecast_calibration_bias":
                status = "calibration_rebuild_required"
            elif code == "stale_symbol_financials":
                status = "statement_fact_refresh_required"
            elif code == "provider_contradiction":
                status = "provider_reconciliation_required"
            elif code == "invalid_displayed_observation":
                status = "invalid_observation_quarantine_required"
            elif code == "read_rationale_stale_or_contradictory":
                status = "rationale_rewrite_required"
            elif code == "material_definition_missing":
                status = "driver_definition_rebuild_required"
            elif code == "usefulness_missing_watch":
                status = "watch_template_rebuild_required"
            elif code in CASE_USEFULNESS_WARNING_CODES:
                case_action = next((a for a in actions if a.get("kind") == "refresh_driver_case"), None)
                status = str(((case_action or {}).get("after") or {}).get("repair_status") or "case_rebuild_required")
            elif code == "usefulness_missing_evidence":
                status = "evidence_tagging_rebuild_required"
            elif code == "usefulness_missing_price_needs_summary":
                status = "price_needs_sentence_rebuild_required"
            elif code == "usefulness_missing_scenario":
                status = "scenario_surface_rebuild_required"
            elif code in {"usefulness_missing_sensitivity_map", "usefulness_top_driver_hidden", "usefulness_top_driver_unsupported"}:
                status = "decision_surface_rebuild_required"
            else:
                status = "no_deterministic_repair"
            unfixed.append({**w, "repair_status": status})

        structure_actions = [
            a for a in actions
            if a.get("kind") not in SUPPORT_REPAIR_KINDS and a.get("kind") != "targeted_refresh_driver_kpis"
        ]
        support_changed = any(
            a.get("kind") in SUPPORT_REPAIR_KINDS and (a.get("after") or {}).get("ok")
            for a in actions
        ) or any(
            a.get("kind") == "quarantine_invalid_provider_observations"
            and (a.get("after") or {}).get("ok")
            and int((a.get("after") or {}).get("deleted") or 0) > 0
            for a in actions
        )

        if (refreshed_data or support_changed) and not structure_actions:
            return {"ok": True, "changed": True, "actions": actions, "unfixed": unfixed,
                    "version": cur.get("version"), "status": cur.get("status")}

        if not actions or _same_structure(st, cur.get("structure") or {}):
            return {"ok": True, "changed": False, "actions": actions, "unfixed": unfixed,
                    "version": cur.get("version"), "status": cur.get("status")}

        problems = M.validate_structure(st)
        if identity is None or any(a.get("kind") in (
            "collapse_to_identity_safe_total_model",
            "rewrite_single_driver_growth_expr",
            "repair_taxonomy_admission",
            "remove_unobservable_theme_segment",
        ) for a in actions):
            identity = _identity_for(sym, conn, st)
        if not problems and identity and not identity.get("ok"):
            problems.append(str(identity.get("reason") or "identity failed"))
        if problems:
            return {"ok": False, "changed": False, "actions": actions, "unfixed": unfixed,
                    "rejected_repair": problems, "version": cur.get("version"), "status": cur.get("status")}

        if not any(a.get("kind") == "rewrite_structure_rationale" for a in actions):
            from . import coherence as COH
            st["rationale"] = COH.write_current_rationale(sym, st)
        version = store_structure(conn, sym, region, st, status="draft", identity=identity,
                                  authored_by=f"integrity_repair:v{cur.get('version')}",
                                  reason="; ".join(a.get("kind", "repair") for a in actions))
        status = "draft"
        can_gate_activate = any(a.get("kind") in {"collapse_stale_segment_to_growth", "remove_unobservable_theme_segment"} for a in actions)
        if cur.get("status") == "active" or (cur.get("status") == "draft" and can_gate_activate):
            set_status(conn, sym, region, version, "active", cur.get("reviewed_by") or "integrity_gate")
            status = "active"
        return {"ok": True, "changed": True, "actions": actions, "unfixed": unfixed,
                "from_version": cur.get("version"), "version": version, "status": status}
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("repair_read(%s): %s", sym, e)
        return {"ok": False, "changed": False, "actions": actions, "unfixed": unfixed,
                "error": str(e)[:200], "version": cur.get("version"), "status": cur.get("status")}
