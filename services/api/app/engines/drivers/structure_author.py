"""Seam A: structure authoring. Once per company, the strongest model,
human-reviewable, and admitted only by the identity check.

The model's job is narrow and closed: given the archetype library and the
company's segment layer AS THE DATA REPORTS IT (ids, labels, weights -- the
model may not change the partition), choose an archetype, name the one to
three drivers each segment's growth acts through, and write each segment's
growth arithmetic and the margin arithmetic in the library's vocabulary. It
emits no numbers: driver values come from observations, trend, the price and
the user, never from this call.

Admission: the arithmetic parses under the whitelist, the ids are a small
closed vocabulary, and the segment layer reproduces reported revenue within
2% for the last three fiscal years. A structure that fails is stored as
`rejected` with the reasons a reviewer can read, and the fallback keeps
serving. A structure that passes is stored as `draft` and serves labelled
unreviewed until a person marks it active.
"""
from __future__ import annotations

import json
import logging
import re
import os
from typing import Any

from sqlalchemy import text

from . import archetypes as A
from . import taxonomy as TAX
from .model import (all_drivers, identity_check, operating_margin_by_fy, reported_segment_growth,
                    segment_layer_from_data, validate_structure)
from .store import ensure_fallback, latest_structure, store_structure

log = logging.getLogger(__name__)

AUTHOR_MODEL = os.getenv("DRIVER_AUTHOR_MODEL", "claude-opus-5")
ON_DEMAND = os.getenv("DRIVER_AUTHOR_ON_DEMAND", "1").lower() in ("1", "true", "yes")
DAILY_CAP = int(os.getenv("DRIVER_AUTHOR_DAILY_CAP", "20"))     # Opus calls per UTC day across all names
MAX_DRIVERS_PER_SEGMENT = 3
MAX_DRIVERS_TOTAL = 10

SYSTEM = """You are building the operating model of one company for an equity research engine.

Revenue in this engine is an OUTPUT of named business drivers, never a rate someone asserts. Your
job is the STRUCTURE only: which drivers each segment's growth acts through, and the arithmetic.
Every number will come from filings, transcripts, the market price or the user -- not from you.

Rules
1. Keep the segment layer exactly as given (ids, weights). You may not add, merge or drop segments.
2. Pick ONE archetype from the library. Adapt its per-segment skeleton to each segment: one to three
   drivers, with company-specific ids and labels (snake_case ids, e.g. dc_units_growth). A driver
   may be shared across segments only if you mark it shared.
3. Each driver: id, label, unit ('pct' for a growth rate, 'ratio' for a level such as a margin),
   kind (volume | price | mix | cost | rate | growth), history_source (company_segments | xbrl |
   transcript | press_release | none) -- where its history would be OBSERVED, honestly.
4. growth_expr for a segment uses ONLY that segment's driver ids and the operators + - * / ** ( )
   and min/max/abs. It must yield the segment's revenue growth as a fraction.
5. margin_drivers (two at most) and margin_expr yield the margin the company STEERS BY, as a
   fraction, and margin_basis names which margin that is: operating_margin (GAAP, as filed; the
   default), non_gaap_operating_margin (the company reconciles to non-GAAP operating income),
   adjusted_ebitda_margin (it reconciles to Adjusted EBITDA), or ebitda_margin. When the company
   reports such an adjusted figure, the single margin driver's id IS the basis (e.g.
   adjusted_ebitda_margin) with history_source xbrl; the engine derives it from the filed
   reconciliation items and bridges it to the cash margin it prices. Never a company's own
   adjusted number typed in; the label says GAAP or non-GAAP where both exist.
6. No numbers anywhere except inside arithmetic (e.g. '- 1'). No probabilities, no forecasts.
7. A decomposition driver must be a metric the company STATES in its earnings releases -- the
   list "Operating metrics this company states" below is the whole allowed set. Copy the stated
   name into the driver's label. A segment with no stated metric of its own gets ONE growth
   driver named <segment_id>_growth (history_source company_segments) and you say so in
   rationale. Do not name units, ASP, subscribers or customers the company does not state.
   Decomposition drivers are GROWTH RATES of stated metrics (unit 'pct'). Do not name a mix,
   share or contribution driver (unit 'ratio') unless the company states that share itself.
   A segment's own revenue growth driver is always named exactly <segment_id>_growth.
   REVENUE LINES DO NOT MULTIPLY. Only a volume driver and a price driver combine as
   (1 + v) * (1 + p) - 1. Stated revenue lines inside one segment (Data Center and networking;
   Search and YouTube; Microsoft 365 Commercial cloud, LinkedIn and Dynamics) combine by their
   SHARES of the segment: name EVERY stated line that sits inside the segment, each as its own
   growth driver, and write the expression as their plain sum (a + b + c). You do not supply
   the shares. The engine derives each line's share from the annual report's product-line
   table (listed below) or from a stated dollar level, drops a line it cannot place, and
   carries what the kept lines do not cover with the segment's own growth. A single stated
   line stands for a whole segment only when it IS the segment.
8. BUDGET: at most 10 drivers in total, margin drivers included. With many segments, decompose
   only the two or three largest by weight and give every other segment ONE growth driver named
   <segment_id>_growth. The vocabulary must stay small enough for a person to hold in mind.

The archetype library:
"""

SCHEMA = {
    "archetype": "one archetype id from the library",
    "segments": [{"id": "the given segment id",
                  "drivers": [{"id": "snake_case", "label": "short label", "unit": "pct|ratio",
                               "kind": "volume|price|mix|cost|rate|growth",
                               "history_source": "company_segments|xbrl|transcript|press_release|none",
                               "shared": "true only if this driver also appears in another segment"}],
                  "growth_expr": "arithmetic over this segment's driver ids"}],
    "margin_drivers": [{"id": "snake_case", "label": "short label", "unit": "ratio", "kind": "rate|cost",
                        "history_source": "xbrl|transcript|none"}],
    "margin_expr": "arithmetic over the margin driver ids",
    "margin_basis": "operating_margin|non_gaap_operating_margin|adjusted_ebitda_margin|ebitda_margin",
    "rationale": "2-4 sentences: why this decomposition, and which segments lack a disclosed one",
}


def _product_rows(symbol: str, conn) -> list[dict]:
    """The raw fiscal-year segment rows (every reported line, parents and
    children alike) with their revenue. The segment engine's
    fraction_of_revenue is computed over a denominator that double-counts
    parents and halved Microsoft's lines; the revenue itself is the fact."""
    try:
        rows = conn.execute(text("""
            SELECT segment_name, fy, period_end, revenue FROM company_segments
            WHERE symbol = :s AND fp = 'FY' AND revenue IS NOT NULL ORDER BY period_end DESC"""), {"s": symbol.upper()}).fetchall()
        return [{"name": r[0], "fy": r[1], "period_end": str(r[2])[:10], "revenue": float(r[3])} for r in rows]
    except Exception:
        conn.rollback()
        return []


def _enrichment(symbol: str) -> dict[str, Any]:
    try:
        from ..symbol_enrichment import get_enriched_symbols
        return (get_enriched_symbols([symbol]) or {}).get(symbol) or {}
    except Exception:
        return {}


def _business_text(symbol: str, conn, limit: int = 3500) -> str:
    """A slice of the latest 10-K around Item 1 (Business), when present."""
    try:
        row = conn.execute(text("""
            SELECT content FROM company_docs WHERE symbol = :s AND doc_type IN ('10-K', '20-F')
            ORDER BY published_at DESC LIMIT 1"""), {"s": symbol}).fetchone()
        if not row or not row[0]:
            return ""
        c = str(row[0])
        i = c.lower().find("item 1.")
        if i < 0:
            i = c.lower().find("business")
        return c[max(0, i): max(0, i) + limit]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return ""


def _transcript_text(symbol: str, limit: int = 1500) -> str:
    try:
        from ..transcript_extraction import get_latest_transcript_signals
        ts = get_latest_transcript_signals(symbol) or {}
        parts = []
        for k in ("summary", "secular_narrative", "forward_guidance"):
            v = ts.get(k)
            if v:
                parts.append(f"{k}: {v if isinstance(v, str) else str(v)[:600]}")
        return "\n".join(parts)[:limit]
    except Exception:
        return ""


def build_pack(symbol: str, conn) -> dict[str, Any]:
    """Everything Seam A is allowed to see. No prices, no valuations."""
    sym = symbol.upper()
    enr = _enrichment(sym)
    fw, kpis = A.framework_and_kpis(enr.get("sector"), enr.get("industry"))
    layer = segment_layer_from_data(sym, conn)
    rev = layer.get("revenue_by_fy") or {}
    fys = sorted(rev)
    growth = {fys[i][:4]: round(rev[fys[i]] / rev[fys[i - 1]] - 1, 3) for i in range(1, len(fys)) if rev[fys[i - 1]]}
    margins = {k[:4]: round(v, 3) for k, v in operating_margin_by_fy(sym, conn).items()}
    try:
        from .stated_kpis import stated_kpis
        stated = stated_kpis(sym, conn)
    except Exception as e:
        log.debug("build_pack(%s): stated kpis unavailable: %s", sym, e)
        stated = {}
    return {"symbol": sym, "sector": enr.get("sector"), "industry": enr.get("industry"), "stated_kpis": stated,
            "framework": fw, "suggested_archetype": A.archetype_for_framework(fw), "industry_kpis": kpis,
            "segment_layer": layer.get("segments") or [], "segment_note": layer.get("note"),
            "segment_growth_history": {k: {fy[:4]: round(v, 3) for fy, v in s.items()}
                                       for k, s in reported_segment_growth(layer).items()},
            "revenue_growth_by_fy": growth, "operating_margin_by_fy": margins,
            "business_text": _business_text(sym, conn), "transcript": _transcript_text(sym),
            "product_lines": _latest_product_lines(_product_rows(sym, conn), layer),
            "_layer": layer}


def _latest_product_lines(rows: list[dict], layer: dict) -> list[dict]:
    """The annual report's product lines for the latest fiscal year, with their
    dollar levels: what the author may decompose a segment into, and where the
    engine will take the shares from."""
    fy, _, _ = _latest_fy(layer)
    if not fy:
        return []
    out = [r for r in rows if str(r.get("period_end") or "")[:10] == fy[:10] or str(r.get("fy")) == fy[:4]]
    seen, uniq = set(), []
    for r in sorted(out, key=lambda r: -float(r.get("revenue") or 0)):
        nm = (r.get("name") or "").strip()
        if nm and nm.lower() not in seen:
            seen.add(nm.lower()); uniq.append({"name": nm, "revenue": float(r.get("revenue") or 0)})
    return uniq[:20]


def _pack_text(pack: dict) -> str:
    segs = "\n".join(f"  - id={s['id']}  label={s['label']!r}  weight={s['weight']}" for s in pack["segment_layer"]) \
        or "  (no partition: one segment 'total', weight 1.0)"
    hist = "\n".join(f"  {k}: {v}" for k, v in pack["segment_growth_history"].items())
    return (f"Company: {pack['symbol']}  sector: {pack['sector']}  industry: {pack['industry']}\n"
            f"Valuation framework by sector: {pack['framework']}  (suggested archetype: {pack['suggested_archetype']})\n"
            f"Industry KPIs analysts watch: {', '.join(pack['industry_kpis']) or '-'}\n\n"
            f"SEGMENT LAYER (keep exactly; {pack['segment_note']}):\n{segs}\n\n"
            f"Segment revenue growth history (fraction, by fiscal year):\n{hist or '  -'}\n"
            f"Consolidated revenue growth: {pack['revenue_growth_by_fy']}\n"
            f"Operating margin: {pack['operating_margin_by_fy']}\n\n"
            f"Operating metrics this company states (the ONLY allowed decomposition drivers):\n{_stated_text(pack)}\n\n"
            f"Product lines in the latest annual report, with revenue (the engine derives line shares from these):\n{_lines_text(pack)}\n\n"
            f"From the latest annual report:\n{pack['business_text'] or '(none on file)'}\n\n"
            f"From the latest earnings call:\n{pack['transcript'] or '(none on file)'}\n")


def _lines_text(pack: dict) -> str:
    rows = pack.get("product_lines") or []
    if not rows:
        return "  (none on file)"
    return "\n".join(f"  - {r['name']}: {r['revenue'] / 1e9:,.1f} bn" for r in rows)


def _stated_text(pack: dict) -> str:
    from .stated_kpis import text_for_author
    return text_for_author(pack.get("stated_kpis") or {})


def _enforce_stated(structure: dict, stated: dict[str, dict]) -> list[str]:
    """The observability constraint at authoring time: a decomposition driver
    that matches no stated metric collapses its segment to the segment's own
    growth. Returns what was collapsed and why. Deterministic."""
    from .stated_kpis import matches_stated
    notes: list[str] = []
    for seg in structure.get("segments") or []:
        ds = seg.get("drivers") or []
        carrier = f"{seg['id']}_growth"
        # A segment's own growth is observed under ONE id. An author that renames
        # it (iphone_revenue_growth) loses the observations; canonicalise.
        if len(ds) == 1 and ds[0].get("history_source") == "company_segments" and ds[0].get("id") != carrier:
            old_id = ds[0]["id"]
            ds[0]["id"] = carrier
            seg["growth_expr"] = carrier if seg.get("growth_expr") == old_id else seg.get("growth_expr", carrier).replace(old_id, carrier)
        if len(ds) == 1 and ds[0].get("id") == carrier:
            continue
        unstated = [d["id"] for d in ds if d.get("history_source") not in ("company_segments", "xbrl") and not matches_stated(d, stated)]
        if unstated:
            seg["drivers"] = [{"id": carrier, "label": f"{seg.get('label') or seg['id']} revenue growth", "unit": "pct",
                               "kind": "growth", "history_source": "company_segments"}]
            seg["growth_expr"] = carrier
            notes.append(f"{seg['id']}: {', '.join(unstated)} not stated in any release")
        else:
            for d in ds:
                if d.get("history_source") not in ("company_segments", "xbrl"):
                    d["stated_as"] = matches_stated(d, stated)
                    d["history_source"] = "press_release"
    return notes


_NUMBER_WORDS = {"three six five": "365", "three sixty five": "365", "twenty four": "24"}
_LINE_STOP = {"revenue", "revenues", "growth", "net", "sales", "and", "the", "of", "other", "services", "products", "corporation", "inc", "segment"}
_SYNONYM = {"ads": "advertising", "ad": "advertising"}


def _compact(name: str) -> str:
    t = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower())
    for w, d in _NUMBER_WORDS.items():
        t = t.replace(w, d)
    return re.sub(r"\s+", "", t)


def _dollar_level(sentence: str) -> float | None:
    """The first dollar amount in a stated sentence, in USD. Table rows print
    thousands without a unit ('Advertising | $ | 59,363') and are not read."""
    m = re.search(r"\$\s?([\d,]+(?:\.\d+)?)\s*(billion|million|bn|mn|b|m)\b", sentence or "", re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    u = m.group(2).lower()
    return v * (1e9 if u in ("billion", "bn", "b") else 1e6)


def _latest_fy(layer: dict) -> tuple[str | None, float | None, dict]:
    srb = layer.get("segment_revenue_by_fy") or {}
    if not srb:
        return None, None, {}
    fy = max(srb)
    total = (layer.get("revenue_by_fy") or {}).get(fy)
    return fy, (float(total) if total else None), srb[fy]


def _line_share(driver: dict, seg_id: str, layer: dict, product_rows: list[dict], stated: dict[str, dict]) -> tuple[float | None, str | None]:
    """A stated revenue line's share of its segment, from a verified source:
    the XBRL product-axis row first, the stated dollar level second. None when
    neither exists -- an author's guess is not a third source."""
    from .stated_kpis import matches_stated
    fy, total, seg_rev = _latest_fy(layer)
    seg_total = float(seg_rev.get(seg_id) or 0) if seg_rev else 0.0
    if not seg_total:
        return None, None
    label = (driver.get("label") or "").lower()
    for w, d in _NUMBER_WORDS.items():
        label = label.replace(w, d)
    toks = {_SYNONYM.get(t, t) for t in re.findall(r"[a-z0-9]+", label)} - _LINE_STOP
    core = "".join(sorted(toks)) if len(toks) == 1 else ""
    # (a) the product-axis row for the same fiscal year: the driver's content
    # tokens are (nearly) all in the row's name, or a one-word name is inside it
    best, best_cov = None, 0.0
    for r in product_rows or []:
        if fy and str(r.get("period_end") or "")[:10] != fy[:10] and str(r.get("fy")) != fy[:4]:
            continue
        rname = (r.get("name") or "").lower()
        for w, d in _NUMBER_WORDS.items():
            rname = rname.replace(w, d)
        rtoks = {_SYNONYM.get(t, t) for t in re.findall(r"[a-z0-9]+", rname)}
        shared = toks & rtoks
        cov = len(shared) / len(toks) if toks else 0.0
        # every word of the driver must be in the row ("ai" is what separates the
        # AI line from the semiconductor segment; "consumer" from "commercial"),
        # or a one-word name sits inside the row's compacted name (LinkedIn)
        hit = bool(toks) and (cov == 1.0 or (core and len(core) >= 6 and core in re.sub(r"[^a-z0-9]", "", rname)))
        cand = None
        if r.get("revenue") is not None:
            cand = float(r["revenue"])
        elif r.get("fraction_of_revenue") is not None and total:
            cand = float(r["fraction_of_revenue"]) * total
        if hit and cand is not None and abs(cand - seg_total) / seg_total < 0.01:
            continue                          # the row IS the segment, not a line within it
        if hit and cand is not None:
            if best is None or cov > best_cov or (cov == best_cov and cand > best):
                best, best_cov = cand, cov
    if best is not None:
        return min(1.0, best / seg_total), "company_segments"
    # (b) a stated dollar level for THIS metric, inside the fiscal year the
    # segment revenue belongs to: a full-year sentence dated within 120 days
    # after the year end, else a quarter dated inside the year, annualised.
    key = matches_stated(driver, stated)
    if not key or not fy:
        return None, None
    from datetime import date as _date, timedelta as _td
    fy_end = _date.fromisoformat(fy[:10])
    fy_start = fy_end - _td(days=365)
    e = stated.get(key) or {}
    annual, quarterly = [], {}
    for ex in e.get("examples") or ([{"date": None, "sentence": e.get("example"), "name": e.get("name")}] if e.get("example") else []):
        sent = ex.get("sentence") or ""
        if re.search(r"\b(expect|expects|expected|guidance|outlook|anticipate|anticipates|forecast|target)\b", sent, re.I):
            continue                          # a forward figure is not a level
        lvl = _dollar_level(sent)
        if lvl is None:
            continue
        try:
            d = _date.fromisoformat(str(ex.get("date") or "")[:10])
        except ValueError:
            d = None
        txt = ((ex.get("name") or "") + " " + (ex.get("sentence") or "")).lower()
        is_annual = ("full-year" in txt or "full year" in txt or "fiscal year" in txt or "this year" in txt or "annual" in txt
                     or re.search(r"\bfy\s?\d{2,4}\b", txt) is not None)
        if d is None:
            continue                          # an undated sentence cannot be placed in a year
        if is_annual and fy_end <= d <= fy_end + _td(days=120):
            annual.append(lvl)
        elif not is_annual and fy_start < d <= fy_end + _td(days=45):
            quarterly[str(d)] = lvl                # one level per release date
    if annual:
        return min(1.0, max(annual) / seg_total), "stated_level"
    # Four quarters inside the year sum to the year; three annualise on their
    # mean; fewer cannot place a hyper-growth line (two late quarters of
    # NVIDIA's Data Center run-rate exceeded the whole year).
    if len(quarterly) >= 4:
        return min(1.0, sum(sorted(quarterly.values())[-4:]) / seg_total), "stated_level_quarters"
    if len(quarterly) == 3:
        return min(1.0, 4.0 * (sum(quarterly.values()) / 3.0) / seg_total), "stated_level_annualised"
    return None, None


def _enforce_lines(structure: dict, stated: dict[str, dict], layer: dict | None = None,
                   product_rows: list[dict] | None = None) -> list[str]:
    """Revenue lines inside a segment combine by their SHARES, and the shares
    come from a verified source, never from the author. For every segment
    whose drivers are all revenue lines (a genuine volume x price pair is
    exempt): each line's share of the segment is derived from the XBRL
    product-axis row or the stated dollar level; lines with a share stay
    with it, lines without one are dropped, and what the kept lines do not
    cover is carried by the segment's own growth. Where no line has a share
    the segment keeps its dominant stated line alone. An author's own
    weights are replaced whatever they were. Deterministic."""
    from .model import evaluate
    from .stated_kpis import matches_stated
    layer = layer or {}
    notes: list[str] = []
    for seg in structure.get("segments") or []:
        ds = seg.get("drivers") or []
        if len(ds) == 1:
            notes.extend(_enforce_single_line(seg, stated, layer, product_rows or []))
            continue
        if len(ds) < 2:
            continue
        # A volume x price pair MULTIPLIES: (1 + v) * (1 + p) - 1. That is the
        # marketplace's own shape (gross bookings x take rate) and the identity
        # check verifies the product against the segment's revenue. The share
        # rule below is for revenue LINES that add; a product is exempt whatever
        # the factors are called or stated as. Register 69 (UBER, 2026-09-13):
        # both factors matched stated metrics, so the pair was read as two lines,
        # the take rate dropped for having no revenue share, then the volume.
        kinds = {d.get("kind") for d in ds}
        if (_is_product_form(seg.get("growth_expr") or "", [d["id"] for d in ds])
                and (kinds & {"volume", "mix"}) and (kinds & {"price", "rate"})
                and not any(d.get("kind") in (None, "growth") for d in ds)):      # two revenue LINES still never multiply
            notes.append(f"{seg['id']}: kept as a volume x price pair ({' x '.join(d['id'] for d in ds)})")
            continue
        def is_line(d: dict) -> bool:
            if d.get("kind") in ("volume", "price", "mix"):
                m = matches_stated(d, stated)
                return bool(m) and str((stated.get(m) or {}).get("unit") or "").lower() == "usd"
            return True
        if not all(is_line(d) for d in ds):
            env = {d["id"]: 0.1 for d in ds}
            try:
                g = evaluate(seg.get("growth_expr") or "", env)
            except Exception:
                g = None
            if g is not None and abs(g - 0.1) < 1e-6:
                notes.append(f"{seg['id']}: a linear expression over non-line drivers kept as written")
            continue                          # a genuine volume x price pair may multiply
        carrier = f"{seg['id']}_growth"
        lines = [d for d in ds if d.get("id") != carrier]
        shares: dict[str, tuple[float, str]] = {}
        for d in lines:
            w, src = _line_share(d, seg["id"], layer, product_rows or [], stated)
            if w is not None and w > 0.01:
                shares[d["id"]] = (w, src)
        if not shares:
            has_carrier = any(d.get("id") == carrier for d in ds)
            if has_carrier:
                # the segment's own growth is observed and verified; the lines are not placeable
                seg["drivers"] = [dict(next(d for d in ds if d.get("id") == carrier), kind="growth")]
                seg["growth_expr"] = carrier
                notes.append(f"{seg['id']}: no verified share for any line; carried by its own growth ({', '.join(d['id'] for d in lines)} dropped)")
                continue
            def weight(d: dict) -> int:
                m = matches_stated(d, stated)
                return int((stated.get(m) or {}).get("n_releases_stated") or 0) if m else 0
            keep = max(lines, key=weight)
            dropped = [d["id"] for d in lines if d is not keep]
            seg["drivers"] = [dict(keep, kind="growth")]
            seg["growth_expr"] = keep["id"]
            notes.append(f"{seg['id']}: no verified share for any line; carried by {keep['id']} alone ({', '.join(dropped)} dropped)")
            continue
        total = sum(w for w, _ in shares.values())
        if total > 1.0:                       # shares from two sources can overshoot; normalise, say so
            shares = {k: (w / total, src + ",normalised") for k, (w, src) in shares.items()}
            total = 1.0
        kept = [dict(d, kind="growth") for d in lines if d["id"] in shares]
        dropped = [d["id"] for d in lines if d["id"] not in shares]
        terms = [f"{shares[d['id']][0]:.3f} * {d['id']}" for d in kept]
        rest = round(1.0 - total, 3)
        if rest > 0.05:
            kept.append({"id": carrier, "label": f"{seg.get('label') or seg['id']} revenue growth (rest of segment)", "unit": "pct",
                         "kind": "growth", "history_source": "company_segments"})
            terms.append(f"{rest:.3f} * {carrier}")
        elif rest > 0 and terms:              # a sliver: fold it into the largest line so the shares sum to one
            big = max(kept, key=lambda d: shares.get(d["id"], (0, ""))[0])
            shares[big["id"]] = (shares[big["id"]][0] + rest, shares[big["id"]][1])
            terms = [f"{shares[d['id']][0]:.3f} * {d['id']}" for d in kept]
        seg["drivers"] = kept
        seg["growth_expr"] = " + ".join(terms)
        seg["weights"] = {d["id"]: {"share": round(shares[d["id"]][0], 3), "source": shares[d["id"]][1]} for d in kept if d["id"] in shares}
        notes.append(f"{seg['id']}: shares from {', '.join(sorted({src.split(',')[0] for _, src in shares.values()}))}"
                     + (f"; {', '.join(dropped)} dropped (no verified share)" if dropped else "")
                     + (f"; {rest:.0%} carried by the segment's own growth" if rest > 0.05 else ""))
    return notes


def _line_is_the_segment(driver: dict, seg: dict) -> bool:
    """AWS net sales inside the AWS segment, Google Cloud revenue inside Google
    Cloud: the line's words are the segment's, so the line IS the segment."""
    if driver.get("id") == f"{seg.get('id')}_growth":
        return True
    def toks(t: str) -> set[str]:
        t = (t or "").lower()
        for w, d in _NUMBER_WORDS.items():
            t = t.replace(w, d)
        return {_SYNONYM.get(x, x) for x in re.findall(r"[a-z0-9]+", t)} - _LINE_STOP
    d = toks(driver.get("label") or driver.get("id", "").replace("_", " "))
    s = toks(seg.get("label") or "") | toks(str(seg.get("id") or "").replace("_", " "))
    if bool(d) and d <= s:
        return True
    # the acronym: "AWS net sales" inside "Amazon Web Services"
    words = re.findall(r"[a-z0-9]+", (seg.get("label") or str(seg.get("id") or "").replace("_", " ")).lower())
    acronym = "".join(w[0] for w in words)
    return len(d) == 1 and len(acronym) >= 3 and next(iter(d)) == acronym


def _same_shape(a: dict, b: dict) -> bool:
    """Segments, their drivers and expressions, the margin drivers and expression."""
    def shape(st: dict) -> tuple:
        return (tuple((sg.get("id"), tuple(sorted(d.get("id") for d in sg.get("drivers") or [])), (sg.get("growth_expr") or "").replace(" ", ""))
                      for sg in st.get("segments") or []),
                tuple(sorted(d.get("id") for d in st.get("margin_drivers") or [])), (st.get("margin_expr") or "").replace(" ", ""))
    return shape(a) == shape(b)


def _is_product_form(expr: str, ids: list[str]) -> bool:
    """True when the expression is not homogeneous in its drivers: doubling
    every driver does not double the growth, which a product does and a
    weighted sum never does. Deterministic; False on any evaluation error."""
    from .model import evaluate
    if not expr or len(ids) < 2:
        return False
    try:
        g1 = evaluate(expr, {i: 0.1 for i in ids})
        g2 = evaluate(expr, {i: 0.2 for i in ids})
    except Exception:
        return False
    if g1 is None or g2 is None:
        return False
    return abs(g2 - 2.0 * g1) > 1e-6


def _enforce_single_line(seg: dict, stated: dict[str, dict], layer: dict, product_rows: list[dict]) -> list[str]:
    """A segment with ONE stated line: the line stands for the segment only
    when it IS the segment. Otherwise its verified share splits the segment
    with the segment's own growth, and with no verified share the line is
    dropped and the segment carried (Microsoft's author let Search and news
    advertising, 28% of More Personal Computing, stand for all of it)."""
    d = (seg.get("drivers") or [])[0]
    carrier = f"{seg['id']}_growth"
    if d.get("kind") in ("volume", "price", "mix") or d.get("unit") not in (None, "pct"):
        return []
    if _line_is_the_segment(d, seg):
        return []
    w, src = _line_share(d, seg["id"], layer or {}, product_rows, stated)
    carrier_d = {"id": carrier, "label": f"{seg.get('label') or seg['id']} revenue growth (rest of segment)", "unit": "pct",
                 "kind": "growth", "history_source": "company_segments"}
    if w is None or w <= 0.01:
        seg["drivers"] = [dict(carrier_d, label=f"{seg.get('label') or seg['id']} revenue growth")]
        seg["growth_expr"] = carrier
        seg.pop("weights", None)
        return [f"{seg['id']}: {d['id']} has no verified share of the segment; carried by the segment's own growth ({d['id']} dropped)"]
    rest = round(1.0 - w, 3)
    if rest <= 0.05:
        seg["drivers"] = [dict(d, kind="growth")]
        seg["growth_expr"] = d["id"]
        seg["weights"] = {d["id"]: {"share": 1.0, "source": src}}
        return [f"{seg['id']}: {d['id']} is {w:.0%} of the segment ({src}); it stands for the segment"]
    seg["drivers"] = [dict(d, kind="growth"), carrier_d]
    seg["growth_expr"] = f"{w:.3f} * {d['id']} + {rest:.3f} * {carrier}"
    seg["weights"] = {d["id"]: {"share": round(w, 3), "source": src}}
    return [f"{seg['id']}: shares from {src}; {rest:.0%} carried by the segment's own growth"]


def _enforce_effective(structure: dict) -> list[str]:
    """A driver the expression ignores is not a driver: Amazon's author wrote
    'stores_unit_growth * 0 + online_stores_growth', so the units appeared in
    the table with no effect on the price. Vary each driver and drop the ones
    that move nothing. Deterministic."""
    from .model import evaluate
    notes: list[str] = []
    for seg in structure.get("segments") or []:
        ds = seg.get("drivers") or []
        if len(ds) < 2:
            continue
        base = {d["id"]: 0.10 for d in ds}
        try:
            g0 = evaluate(seg.get("growth_expr") or "", base)
        except Exception:
            continue
        inert = []
        for d in ds:
            try:
                g1 = evaluate(seg.get("growth_expr") or "", dict(base, **{d["id"]: 0.20}))
            except Exception:
                g1 = None
            if g0 is not None and g1 is not None and abs(g1 - g0) < 1e-9:
                inert.append(d["id"])
        if inert and len(inert) < len(ds):
            seg["drivers"] = [d for d in ds if d["id"] not in inert]
            expr = seg.get("growth_expr") or ""
            if len(seg["drivers"]) == 1:
                expr = seg["drivers"][0]["id"]
            else:
                for did in inert:
                    expr = re.sub(r"\b" + re.escape(did) + r"\b", "0", expr)
            seg["growth_expr"] = expr
            notes.append(f"{seg['id']}: {', '.join(inert)} dropped (the expression ignores it)")
    return notes


# kept for callers and tests that use the old name
def _enforce_linear(structure: dict, stated: dict[str, dict]) -> list[str]:
    return _enforce_lines(structure, stated, None, None)


def _merge(pack: dict, out: dict) -> dict:
    """The model's drivers and arithmetic onto OUR segment layer. Ids, labels
    and weights come from the data; only what the model was asked for is taken."""
    layer_segs = pack["segment_layer"] or [{"id": "total", "label": "Total revenue", "weight": 1.0, "source": "xbrl"}]
    by_id = {str(s.get("id")): s for s in (out.get("segments") or []) if isinstance(s, dict)}
    segments = []
    for s in layer_segs:
        m = by_id.get(s["id"]) or {}
        drivers = [d for d in (m.get("drivers") or []) if isinstance(d, dict) and d.get("id")][:MAX_DRIVERS_PER_SEGMENT]
        for d in drivers:
            if str(d.get("shared", "")).lower() == "true":
                d["shared"] = True
            else:
                d.pop("shared", None)
        segments.append({"id": s["id"], "label": s["label"], "weight": s["weight"], "source": s.get("source"),
                         "drivers": drivers, "growth_expr": str(m.get("growth_expr") or "")})
    margin_drivers = [d for d in (out.get("margin_drivers") or []) if isinstance(d, dict) and d.get("id")][:2]
    from .margin_basis import normalise as _norm_basis
    margin_basis = _norm_basis(out.get("margin_basis"))
    collapsed = _enforce_budget(segments, len(margin_drivers))
    return {"archetype": str(out.get("archetype") or ""), "segments": segments,
            "margin_drivers": margin_drivers, "margin_expr": str(out.get("margin_expr") or ""), "margin_basis": margin_basis,
            "constants": {}, "collapsed": collapsed, "rationale": str(out.get("rationale") or "")[:1200]}


def _enforce_budget(segments: list[dict], n_margin: int) -> list[str]:
    """The budget rule, applied deterministically: while the vocabulary exceeds
    MAX_DRIVERS_TOTAL, the smallest-weight segment that still has a
    decomposition collapses to a single <segment_id>_growth driver. Returns
    the ids collapsed, so the structure says what the model wanted and what
    the budget kept."""
    collapsed: list[str] = []
    def count() -> int:
        return sum(len(s.get("drivers") or []) for s in segments) + n_margin
    while count() > MAX_DRIVERS_TOTAL:
        candidates = [s for s in segments if len(s.get("drivers") or []) > 1
                      or (s.get("drivers") and s["drivers"][0].get("id") != f"{s['id']}_growth")]
        if not candidates:
            break
        s = min(candidates, key=lambda x: float(x.get("weight") or 0))
        did = f"{s['id']}_growth"
        s["drivers"] = [{"id": did, "label": f"{s.get('label') or s['id']} revenue growth", "unit": "pct",
                         "kind": "growth", "history_source": "company_segments"}]
        s["growth_expr"] = did
        collapsed.append(s["id"])
    return collapsed


def author_structure(symbol: str, region: str = "us", *, conn=None, force: bool = False,
                     model: str | None = None) -> dict[str, Any]:
    """Run Seam A for one company. Returns {"ok", "status", "version", "reasons", "identity"}.
    Never raises; the fallback is guaranteed to exist afterwards."""
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        ensure_fallback(conn, sym, region)
        existing = latest_structure(conn, sym, region, statuses=("active", "draft"))
        if existing and not force:
            return {"ok": True, "status": existing["status"], "version": existing["version"],
                    "reasons": ["already authored"], "identity": existing.get("identity")}
        pack = build_pack(sym, conn)
        if not pack.get("revenue_growth_by_fy"):
            return {"ok": False, "status": "fallback", "reasons": ["no revenue history to check against"],
                    "identity": None}
        mdl = model or AUTHOR_MODEL
        try:
            from ...integrations.openai_llm import _call_claude
            out = _call_claude(SYSTEM + A.library_text(), _pack_text(pack), SCHEMA, mdl)
        except Exception as e:
            log.warning("author_structure(%s): model call failed: %s", sym, e)
            return {"ok": False, "status": "fallback", "reasons": [f"llm_unavailable: {str(e)[:160]}"],
                    "identity": None}
        structure = _merge(pack, out or {})
        if structure["archetype"] not in A.ARCHETYPES:
            structure["archetype"] = pack["suggested_archetype"]
        unstated = _enforce_stated(structure, pack.get("stated_kpis") or {})
        if unstated:
            structure["unstated"] = unstated
            structure["rationale"] = ((structure.get("rationale") or "") + " Collapsed to the segment's growth where the "
                                      "named drivers are not stated in any release: " + "; ".join(unstated)).strip()
        nonlinear = _enforce_lines(structure, pack.get("stated_kpis") or {}, pack.get("_layer"), _product_rows(sym, conn))
        nonlinear += _enforce_effective(structure)
        if nonlinear:
            structure["nonlinear"] = nonlinear
            structure["rationale"] = ((structure.get("rationale") or "") + " " + "; ".join(nonlinear)).strip()
        taxonomy = TAX.admit_structure(sym, region, conn, structure, stated=pack.get("stated_kpis") or {},
                                       layer=pack.get("_layer") or {}, repair=True)
        if taxonomy.get("repairs"):
            repair_text = "; ".join(
                f"{r.get('segment')}: {', '.join(r.get('driver_ids') or [])} -> {r.get('replacement')}"
                if r.get("segment") else f"{', '.join(r.get('driver_ids') or [])} -> {r.get('replacement')}"
                for r in taxonomy.get("repairs") or []
            )
            structure["rationale"] = ((structure.get("rationale") or "") + " Taxonomy admission: " + repair_text).strip()
        problems = validate_structure(structure)
        for item in taxonomy.get("blockers") or []:
            problems.append(f"taxonomy: {item.get('driver_id') or item.get('segment')}: {item.get('root_cause')}")
        layer = pack["_layer"]
        reported = reported_segment_growth(layer)
        reported["operating_margin"] = operating_margin_by_fy(sym, conn)
        identity = identity_check(structure, reported, layer.get("revenue_by_fy") or {},
                                  layer.get("segment_revenue_by_fy"))
        if not problems and not identity.get("ok"):
            problems.append(str(identity.get("reason")))
        status = "rejected" if problems else "draft"
        # A re-authoring that lands on the shape already stored is not a new
        # version (UBER took nine in a day, 2026-09-13). Same archetype, same
        # segments, drivers and expressions: keep the one that serves.
        if existing and not problems and existing.get("structure") and _same_shape(existing["structure"], structure) \
                and existing["structure"].get("archetype") == structure.get("archetype"):
            return {"ok": True, "status": existing["status"], "version": existing["version"], "reasons": [], "unchanged": True,
                    "identity": identity, "drivers": [d["id"] for d in all_drivers(structure)], "archetype": structure["archetype"]}
        version = store_structure(conn, sym, region, structure, status=status, identity=identity,
                                  authored_by=mdl, reason="; ".join(problems) if problems else None)
        return {"ok": not problems, "status": status, "version": version, "reasons": problems,
                "identity": identity, "drivers": [d["id"] for d in all_drivers(structure)],
                "archetype": structure["archetype"]}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def collapse_unobserved(symbol: str, region: str = "us", *, conn=None, min_observations: int = 1) -> dict[str, Any]:
    """The observability constraint, applied after a KPI refresh: a segment
    whose decomposition has a driver with no observation at all cannot be
    priced, so the segment collapses to its own revenue growth; a margin
    driver with no observation is dropped from the margin expression in
    favour of the fallback's operating margin. Deterministic, no model call;
    stores a new draft version with the reasons, or reports nothing to do."""
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = latest_structure(conn, sym, region, statuses=("active", "draft"))
        if not row:
            return {"ok": False, "reason": "no authored structure"}
        # Start from the newest MODEL-AUTHORED version, not the serving one: an
        # observation that arrives later restores a decomposition the previous
        # collapse removed, instead of the collapse compounding on itself.
        base = conn.execute(text("""
            SELECT structure_json FROM company_driver_models
            WHERE symbol = :s AND region = :r AND authored_by LIKE 'claude%'
            ORDER BY version DESC LIMIT 1"""), {"s": sym, "r": region}).fetchone()
        structure = json.loads(base[0]) if base and isinstance(base[0], str) else (json.loads(json.dumps(base[0])) if base else json.loads(json.dumps(row["structure"])))
        # Count observations per driver id directly: coverage() only reports the
        # serving structure's drivers, and the authored one may name others.
        cov = {r[0]: {"n": int(r[1])} for r in conn.execute(text(
            "SELECT driver_id, COUNT(*) FROM driver_kpi_observations WHERE symbol = :s AND region = :r GROUP BY driver_id"),
            {"s": sym, "r": region}).fetchall()}
        try:
            from .stated_kpis import cached as _stated_cached
            from .model import segment_layer_from_data as _layer_fn
            stated = _stated_cached(conn, sym, region) or {}
            # refresh stated_as under the current matching rules -- only when a
            # stated list exists; an empty list would collapse everything
            nonlinear = _enforce_stated(structure, stated) if stated else []
            nonlinear += _enforce_lines(structure, stated, _layer_fn(sym, conn), _product_rows(sym, conn))
            nonlinear += _enforce_effective(structure)
        except Exception as e:
            log.debug("collapse_unobserved(%s): shares: %s", sym, e)
            nonlinear = []
        collapsed, dropped = [], []
        for seg in structure.get("segments") or []:
            dids = [d["id"] for d in seg.get("drivers") or []]
            unobserved = [d for d in dids if (cov.get(d) or {}).get("n", 0) < min_observations]
            if not unobserved or (len(dids) == 1 and dids[0] == f"{seg['id']}_growth"):
                continue
            seg["drivers"] = [{"id": f"{seg['id']}_growth", "label": f"{seg.get('label') or seg['id']} revenue growth",
                               "unit": "pct", "kind": "growth", "history_source": "company_segments"}]
            seg["growth_expr"] = f"{seg['id']}_growth"
            collapsed.append({"segment": seg["id"], "unobserved": unobserved})
        mids = [d["id"] for d in structure.get("margin_drivers") or []]
        unobserved_m = [m for m in mids if (cov.get(m) or {}).get("n", 0) < min_observations]
        if unobserved_m:
            structure["margin_drivers"] = [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio",
                                            "kind": "rate", "history_source": "xbrl"}]
            structure["margin_expr"] = "operating_margin"
            dropped = unobserved_m
        def _shape(st: dict) -> tuple:
            return (tuple((sg.get("id"), tuple(d["id"] for d in sg.get("drivers") or []), sg.get("growth_expr")) for sg in st.get("segments") or []),
                    tuple(d["id"] for d in st.get("margin_drivers") or []), st.get("margin_expr"))
        if (not collapsed and not dropped and not nonlinear) or _shape(structure) == _shape(row["structure"]):
            return {"ok": True, "changed": False, "version": row["version"]}      # already what serves
        structure["collapsed"] = sorted(set((structure.get("collapsed") or []) + [c["segment"] for c in collapsed]))
        note = ("observability: " + "; ".join(f"{c['segment']} carried by its revenue growth ({', '.join(c['unobserved'])} unobserved)" for c in collapsed)
                + ("; margin on operating margin (" + ", ".join(dropped) + " unobserved)" if dropped else "")
                + ("; " + "; ".join(nonlinear) if nonlinear else ""))
        structure["rationale"] = ((structure.get("rationale") or "") + " " + note).strip()
        pack = build_pack(sym, conn)
        taxonomy = TAX.admit_structure(sym, region, conn, structure, stated=stated if 'stated' in locals() else {},
                                       layer=pack.get("_layer") or {}, repair=True)
        if taxonomy.get("repairs"):
            structure["rationale"] = (
                (structure.get("rationale") or "")
                + " Taxonomy admission: "
                + "; ".join(
                    f"{r.get('segment')}: {', '.join(r.get('driver_ids') or [])} -> {r.get('replacement')}"
                    if r.get("segment") else f"{', '.join(r.get('driver_ids') or [])} -> {r.get('replacement')}"
                    for r in taxonomy.get("repairs") or []
                )
            ).strip()
        problems = validate_structure(structure)
        for item in taxonomy.get("blockers") or []:
            problems.append(f"taxonomy: {item.get('driver_id') or item.get('segment')}: {item.get('root_cause')}")
        layer = pack["_layer"]
        reported = reported_segment_growth(layer)
        reported["operating_margin"] = operating_margin_by_fy(sym, conn)
        identity = identity_check(structure, reported, layer.get("revenue_by_fy") or {}, layer.get("segment_revenue_by_fy"))
        if not problems and not identity.get("ok"):
            problems.append(str(identity.get("reason")))
        status = "rejected" if problems else "draft"
        version = store_structure(conn, sym, region, structure, status=status, identity=identity,
                                  authored_by=f"observability:v{row['version']}", reason="; ".join(problems) if problems else note)
        conn.commit()
        return {"ok": not problems, "changed": True, "version": version, "status": status, "collapsed": collapsed,
                "dropped_margin_drivers": dropped, "reasons": problems, "identity": identity}
    except Exception as e:
        log.exception("collapse_unobserved(%s): %s", sym, e)
        return {"ok": False, "error": str(e)[:200]}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def _under_daily_cap(conn) -> bool:
    """At most DAILY_CAP model-authored versions per UTC day, across names --
    a real user's first visit costs one Opus call and a burst should not."""
    try:
        n = conn.execute(text("""
            SELECT COUNT(*) FROM company_driver_models
            WHERE authored_by LIKE 'claude%' AND created_at >= CURRENT_DATE""")).scalar() or 0
        return int(n) < DAILY_CAP
    except Exception as e:
        conn.rollback()
        log.debug("daily cap check failed: %s", e)
        return False


def relabel_driver(symbol: str, driver_id: str, label: str, *, region: str = "us", conn=None, reviewer: str = "review") -> dict[str, Any]:
    """A review edit: the newest model-authored version with one driver's
    label changed (the id, and so its observations and tags, unchanged),
    stored as a new authored version so every later derivation carries it."""
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = conn.execute(text("SELECT version, structure_json, identity_json FROM company_driver_models WHERE symbol = :s AND region = :r "
                                "AND authored_by LIKE 'claude%' ORDER BY version DESC LIMIT 1"), {"s": sym, "r": region}).fetchone()
        if not row:
            return {"ok": False, "reason": "no authored version"}
        st = json.loads(row[1]) if isinstance(row[1], str) else json.loads(json.dumps(row[1]))
        hit = False
        for d in all_drivers(st):
            pass
        for seg in st.get("segments") or []:
            for d in seg.get("drivers") or []:
                if d["id"] == driver_id:
                    d["label"] = label; hit = True
        for d in st.get("margin_drivers") or []:
            if d["id"] == driver_id:
                d["label"] = label; hit = True
        if not hit:
            return {"ok": False, "reason": f"{driver_id} not in the authored structure"}
        st["rationale"] = ((st.get("rationale") or "") + f" Review: {driver_id} relabelled '{label}' by {reviewer}.").strip()
        ident = json.loads(row[2]) if isinstance(row[2], str) else (row[2] or {})
        version = store_structure(conn, sym, region, st, status="draft", identity=ident,
                                  authored_by=f"claude-opus-5+review:{reviewer}", reason=f"relabel {driver_id}")
        conn.commit()
        return {"ok": True, "version": version}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def ensure_structure(symbol: str, region: str = "us", *, conn=None) -> dict[str, Any] | None:
    """The row that serves for a name. Creates the fallback if nothing exists
    and, when DRIVER_AUTHOR_ON_DEMAND is on, authors at first visit."""
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = ensure_fallback(conn, symbol, region)
        if ON_DEMAND and row and row.get("status") == "fallback" and _under_daily_cap(conn):
            try:
                author_structure(symbol, region, conn=conn)
            except Exception as e:
                log.warning("ensure_structure(%s): on-demand authoring failed: %s", symbol, e)
            row = latest_structure(conn, symbol, region) or row
        return row
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass
