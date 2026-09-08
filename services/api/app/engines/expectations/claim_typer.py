# app/engines/expectations/claim_typer.py
"""Expectations Engine Phase 3 (PR-3.2) — the tiered evidence-claim typer.

Normalizes the existing forward-signal extractions —
  - risk_factors_engine.get_latest_risks       (10-K Item 1A)
  - opportunities_engine.get_latest_opportunities (Item 7 MD&A + Item 1)
  - transcript_extraction.get_latest_transcript_signals (earnings calls)
  - segment_engine.get_segment_historicals      (company_segments)
— into a single, TIERED, citable claim vocabulary. Each claim carries a
DETERMINISTIC `claim_id` so a later grader seat can cite it in a notch and the
citation stays valid across re-extractions of the same disclosure.

Tiers (the tier caps the notch magnitude a seat may apply when citing it):
  - Tier A — quantified in-filing: a hard number straight from a 10-K/10-Q
             (a risk/opportunity whose text carries a %, bps, or $ magnitude,
             or a segment revenue fraction). Strongest → notch_cap ±4.
  - Tier B — guidance: management forward guidance (transcript
             forward_guidance direction) OR a forward risk/opp with a measured
             peer analog. Credibility-weighted by the earnings beat/met/miss
             track record → notch_cap ±2.
  - Tier C — narrative: soft themes / concerns / raised topics / un-quantified
             risks & opportunities → notch_cap ±1.

Claims are the ONLY citable vocabulary the later grader seats may reference in
a notch — the schema is stable + the claim_ids are deterministic so the seat
citations don't rot.

Pure normalization: zero LLM, zero valuation math. Reads the persisted
extraction rows, emits typed claims, and (batch path only, gated by
XE_CLAIM_TYPER_ENABLED) upserts them into `evidence_claims`. Returns a dict,
never raises.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

CLAIM_SET_VERSION = "claim_typer:v1"

# Per-tier notch caps in 0.25σ units (mirrors PR-3.3's tier-cap policy:
# A ≤ ±4, B ≤ ±2, C ≤ ±1). Persisted on each claim so the later seat
# validator can clip over-cap notches deterministically.
_TIER_NOTCH_CAP = {"A": 4, "B": 2, "C": 1}

# A claim carries a hard number → Tier A eligible.
_QUANT_RE = re.compile(
    r"(?:\$\s?\d)"                       # dollar amount
    r"|(?:\d+(?:\.\d+)?\s?%)"            # percentage
    r"|(?:\d+\s?(?:bps|basis points))"  # basis points
    r"|(?:\d+(?:\.\d+)?\s?(?:bn|billion|mn|million|m\b|b\b))"  # magnitude words
    r"|(?:\d+(?:\.\d+)?\s?x\b)",         # multiples
    re.I,
)


def _flag_enabled() -> bool:
    return os.getenv("XE_CLAIM_TYPER_ENABLED", "0").lower() in ("1", "true", "yes")


def _has_quant(*texts: str) -> bool:
    return any(t and _QUANT_RE.search(t) for t in texts)


def _norm_text(s: str) -> str:
    """Normalize a claim's identifying text: lowercase, collapse whitespace,
    strip punctuation runs. The claim_id keys off this so the SAME disclosure
    maps to the SAME id across re-extractions (minor casing/spacing noise does
    not mint a new id)."""
    s = (s or "").lower().strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[^a-z0-9 %$.\-]", "", s)
    return s[:200]


def _claim_id(symbol: str, source: str, source_ref: str, norm_text: str) -> str:
    """Deterministic, stable claim id. Keyed on (symbol, source, source_ref,
    normalized_text) so re-extraction of the same disclosure yields the same
    id — the property the grader seats' citations depend on. NOT keyed on
    run_ts / tier / any volatile field."""
    blob = "".join([
        (symbol or "").upper(),
        (source or ""),
        (source_ref or ""),
        norm_text,
    ])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:20]


def _mk_claim(
    *, symbol: str, source: str, source_ref: str, tier: str,
    driver: str | None, polarity: str, horizon: str | None,
    dated_at: str | None, text_str: str, extra: dict | None = None,
    credibility_band: str | None = None,
) -> dict:
    norm = _norm_text(text_str)
    cid = _claim_id(symbol, source, source_ref, norm)
    return {
        "claim_id": cid,
        "symbol": symbol.upper(),
        "tier": tier,
        "notch_cap": _TIER_NOTCH_CAP.get(tier, 1),
        "source": source,
        "source_ref": source_ref,
        "driver": (driver or None),
        "polarity": polarity,
        "horizon": (horizon or None),
        "credibility_band": credibility_band,
        "dated_at": dated_at,
        "claim_text": text_str[:400],
        "claim_json": extra or {},
    }


# ── Horizon / polarity helpers ──────────────────────────────────────────────

def _horizon_from_band(v: Any) -> str | None:
    s = str(v or "").strip().lower()
    if s in ("near", "medium", "long"):
        return s
    if "1-2" in s or "1-3" in s:
        return "medium"
    if "3-5" in s or "long" in s or "5+" in s:
        return "long"
    return None


# ---------------------------------------------------------------------------
# Per-source typers — each returns list[claim dict]
# ---------------------------------------------------------------------------

_RISK_CATS = (
    "technology_risk", "regulatory_risk", "competitive_risk",
    "supply_chain_risk", "macro_risk", "operational_risk",
)
_OPP_CATS = (
    "technology_opportunity", "regulatory_tailwind", "market_expansion",
    "demand_tailwind", "competitive_advantage",
)


def _type_risk_opp_items(
    symbol: str, payload: dict, categories: tuple[str, ...],
    *, polarity: str, source: str, credibility_band: str | None,
) -> list[dict]:
    """Type the shared risk/opportunity item schema
    {title, description, severity, probability_band, magnitude_band,
     segment_affected, peer_analog, consensus_priced_in, time_horizon}.

    Tiering:
      - Tier A when the title/description/magnitude carries a HARD number
        (quantified in-filing).
      - Tier B when NOT quantified in-text but a concrete measured peer_analog
        exists (a forward, guidance-like magnitude anchor) — credibility band
        attached.
      - Tier C otherwise (narrative).
    """
    out: list[dict] = []
    as_of = payload.get("as_of")
    accession = payload.get("accession_no") or ""
    for cat in categories:
        items = payload.get(cat)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            desc = str(item.get("description") or "").strip()
            if not title:
                continue
            seg = str(item.get("segment_affected") or "").strip() or None
            peer = str(item.get("peer_analog") or "").strip()
            has_peer = bool(peer) and peer.lower() not in ("none", "n/a", "")
            # Tier A = a hard number in the FILING text (title/description).
            # A peer's measured magnitude is a Tier-B signal, NOT in-filing
            # quantification — so `peer` is deliberately EXCLUDED here (a number
            # in the peer analog can still route the item to Tier B via
            # has_peer, but must not promote it to Tier A).
            quantified = _has_quant(title, desc)
            if quantified:
                tier = "A"
                cb = None
            elif has_peer:
                tier = "B"
                cb = credibility_band
            else:
                tier = "C"
                cb = None
            # source_ref = accession + category + normalized title → stable per
            # disclosed item across re-extractions of the same filing.
            src_ref = f"{accession}|{cat}"
            out.append(_mk_claim(
                symbol=symbol, source=source, source_ref=src_ref, tier=tier,
                driver=seg, polarity=polarity,
                horizon=_horizon_from_band(item.get("time_horizon")),
                dated_at=as_of, text_str=(f"{title}. {desc}".strip()),
                credibility_band=cb,
                extra={
                    "category": cat,
                    "severity": item.get("severity"),
                    "probability_band": item.get("probability_band"),
                    "magnitude_band": item.get("magnitude_band"),
                    "peer_analog": peer or None,
                    "consensus_priced_in": bool(item.get("consensus_priced_in")),
                    "quantified": quantified,
                },
            ))
    return out


_FILING_POLARITY = {"opportunity": "positive", "risk": "negative", "commitment": "neutral", "event": "neutral"}
_XE_SOURCE_LABEL = {"press_release": "release", "8k": "8-K", "10q": "10-Q", "10k": "10-K"}


def _type_cross_entity(symbol: str, region: str, conn) -> list[dict]:
    """A customer's or supplier's own statements, typed for THIS name: source
    'cross_entity'; tier A with a figure that is not guidance, B for guidance,
    C otherwise; polarity from the stated direction; the driver hint is the
    supplier's segment; the text names the counterparty and the document."""
    from ..drivers.cross_entity import claims_of, counterparties_of
    out: list[dict] = []
    for cp, meta in counterparties_of(symbol, conn).items():
        for c in claims_of(conn, cp, region):
            title = str(c.get("title") or "").strip()
            if not title:
                continue
            tier = "B" if c.get("is_guidance") else ("A" if c.get("quantified") else "C")
            pol = {"up": "positive", "down": "negative"}.get(str(c.get("direction") or ""), "neutral")
            text_str = f"{cp} {_XE_SOURCE_LABEL.get(c.get('source'), c.get('source'))} {c.get('filed') or ''}: {title}. {c.get('description') or ''}".strip()
            out.append(_mk_claim(
                symbol=symbol, source="cross_entity", source_ref=f"{cp}|{c.get('source_ref')}|{title[:60]}", tier=tier,
                driver=meta.get("hint"), polarity=pol, horizon=None, dated_at=c.get("filed"), text_str=text_str,
                credibility_band=None,
                extra={"counterparty": cp, "role": meta.get("role"), "kind": c.get("kind"), "direction": c.get("direction"),
                       "is_guidance": bool(c.get("is_guidance")), "url": c.get("url"), "supporting_quote": (c.get("quote") or "")[:300]}))
    return out


def _type_filing_events(symbol: str, region: str, conn) -> list[dict]:
    """Claims a model copied out of the company's material 8-Ks (source
    'filing_8k'). Tier A when the text carries a figure from the filing, else
    Tier C. The claim text leads with the filing date so a reader sees when."""
    from ..drivers.filing_events import filing_events
    out: list[dict] = []
    for ev in filing_events(conn, symbol, region, limit=20):
        filed = ev.get("filed") or ""
        for c in ev.get("claims") or []:
            title = str(c.get("title") or "").strip()
            desc = str(c.get("description") or "").strip()
            if not title:
                continue
            kind = str(c.get("kind") or "event").lower()
            tier = "A" if _has_quant(title, desc) else "C"
            text_str = f"8-K {filed}: {title}. {desc}".strip()
            out.append(_mk_claim(
                symbol=symbol, source="filing_8k", source_ref=f"{ev.get('accession')}|{title[:60]}", tier=tier,
                driver=(c.get("segment_affected") or None), polarity=_FILING_POLARITY.get(kind, "neutral"),
                horizon=None, dated_at=filed, text_str=text_str,
                extra={"accession": ev.get("accession"), "items": ev.get("items"), "url": ev.get("url"), "kind": kind,
                       "segment_affected": c.get("segment_affected"), "supporting_quote": (c.get("quote") or "")[:300],
                       "headline": ev.get("headline")}))
    return out


def _type_vendor(symbol: str, region: str, conn) -> list[dict]:
    from ..drivers.vendor_claims import claims_of
    out: list[dict] = []
    for c in claims_of(conn, symbol, region):
        pol = {"opportunity": "positive", "risk": "negative"}.get(str(c.get("kind") or ""), "neutral")
        text_str = f"{c.get('vendor')} (estimate, {c.get('dated') or ''}): {c.get('title')}. {c.get('body') or ''}".strip()
        out.append(_mk_claim(symbol=symbol, source="vendor", source_ref=f"vendor|{c.get('id')}", tier="C", driver=None, polarity=pol,
                             horizon=None, dated_at=c.get("dated"), text_str=text_str,
                             extra={"vendor": c.get("vendor"), "kind": c.get("kind"), "url": c.get("source_url"), "estimate": True}))
    return out


def _type_transcript(symbol: str, sig: dict, credibility_band: str | None) -> list[dict]:
    """Type transcript signals. forward_guidance directions → Tier B (guidance,
    credibility-weighted). secular_narrative / qna_concerns / raised_topics →
    Tier C (narrative). A guidance with a quantified range → Tier A."""
    out: list[dict] = []
    ql = str(sig.get("quarter_label") or "")
    dated = sig.get("call_date")
    fg = sig.get("forward_guidance") or {}
    if isinstance(fg, dict):
        for axis in ("revenue_direction", "margin_direction", "capex_direction"):
            d = str(fg.get(axis) or "").strip().lower()
            if d not in ("raised", "lowered", "maintained"):
                continue
            polarity = ("positive" if d == "raised"
                        else "negative" if d == "lowered" else "neutral")
            # A quantified range on this axis promotes to Tier A.
            rng = fg.get(axis.replace("_direction", "_range"))
            quote = str(fg.get("key_guidance_quote") or "")
            quantified = _has_quant(quote) or (isinstance(rng, dict) and (
                rng.get("low") is not None or rng.get("high") is not None))
            tier = "A" if quantified else "B"
            out.append(_mk_claim(
                symbol=symbol, source="transcript",
                source_ref=f"{ql}|{axis}", tier=tier,
                driver=axis.replace("_direction", ""), polarity=polarity,
                horizon=_map_guidance_horizon(fg.get("guidance_horizon")),
                dated_at=dated,
                text_str=f"{axis.replace('_', ' ')}: {d}. {quote}".strip(),
                credibility_band=(None if tier == "A" else credibility_band),
                extra={"axis": axis, "direction": d, "range": rng,
                       "quote": quote[:200], "quantified": quantified},
            ))
    # Narrative themes → Tier C.
    for theme in (sig.get("secular_narrative") or [])[:4]:
        if not isinstance(theme, dict):
            continue
        t = str(theme.get("theme") or "").strip()
        if not t:
            continue
        # source_ref feeds the claim_id hash → normalize the theme text so
        # Haiku casing/whitespace variants on re-extraction map to the SAME id
        # (the property grader-seat citations depend on).
        t_ref = _norm_text(t)[:40]
        out.append(_mk_claim(
            symbol=symbol, source="transcript", source_ref=f"{ql}|narrative|{t_ref}",
            tier="C", driver=None, polarity="neutral",
            horizon=_horizon_from_band(theme.get("time_horizon")),
            dated_at=dated, text_str=f"{t}. {str(theme.get('thesis') or '')}".strip(),
            extra={"kind": "secular_narrative",
                   "supporting_quote": str(theme.get("supporting_quote") or "")[:200]},
        ))
    for concern in (sig.get("qna_concerns") or [])[:5]:
        if not isinstance(concern, dict):
            continue
        topic = str(concern.get("topic") or "").strip()
        if not topic:
            continue
        rq = str(concern.get("response_quality") or "").lower()
        polarity = "negative" if rq in ("deflected", "defensive") else "neutral"
        # Normalize the topic text feeding the claim_id hash so re-extraction
        # casing/whitespace noise doesn't mint a new id.
        topic_ref = _norm_text(topic)[:40]
        out.append(_mk_claim(
            symbol=symbol, source="transcript", source_ref=f"{ql}|concern|{topic_ref}",
            tier="C", driver=None, polarity=polarity, horizon=None, dated_at=dated,
            text_str=f"Analyst concern: {topic}. {str(concern.get('analyst_concern') or '')}".strip(),
            extra={"kind": "qna_concern", "response_quality": rq or None},
        ))
    return out


def _map_guidance_horizon(v: Any) -> str | None:
    s = str(v or "").strip().upper()
    if s == "Q":
        return "near"
    if s == "FY":
        return "medium"
    if s == "MULTI_YEAR":
        return "long"
    return None


def _type_segments(symbol: str, segments: list[dict]) -> list[dict]:
    """Segment-mix claims. A segment's revenue FRACTION is a hard in-filing
    number → Tier A. (Fractions are blind-safe — no absolute dollar.)"""
    out: list[dict] = []
    for s in segments or []:
        if not isinstance(s, dict):
            continue
        name = str(s.get("name") or "").strip()
        frac = s.get("fraction_of_revenue")
        if not name or frac is None:
            continue
        fy = s.get("fy")
        fp = s.get("fp")
        src_ref = f"{name}|{fy}|{fp}"
        pct = None
        try:
            pct = round(float(frac) * 100, 1)
        except (TypeError, ValueError):
            pct = None
        text_str = (f"Segment {name} is {pct}% of revenue"
                    if pct is not None else f"Segment {name}")
        out.append(_mk_claim(
            symbol=symbol, source="segment", source_ref=src_ref, tier="A",
            driver=name, polarity="neutral", horizon=None,
            dated_at=None,
            text_str=text_str,
            extra={"fraction_of_revenue": frac,
                   "operating_margin": s.get("operating_margin"),
                   "ebitda_margin": s.get("ebitda_margin"),
                   "fy": fy, "fp": fp},
        ))
    return out


# ---------------------------------------------------------------------------
# Track-B1 A/B METRIC PLAN — evidence-quality lever (retrieval model + breadth)
# ---------------------------------------------------------------------------
# The lever under test is the EVIDENCE SUBSTRATE the price-blind seats condition
# on: (a) a higher-tier XE_EVIDENCE_RETRIEVAL_MODEL for query-gen, and (b) a
# modestly wider pack via XE_EVIDENCE_RETRIEVAL_TOP_N. Both default OFF/unchanged
# (ship-dark). To justify flipping either at deploy, run A (current: Haiku,
# top_n=10) vs B (higher-tier model and/or wider top_n) over the coverage set and
# compare, per symbol and pooled:
#   1. CLAIM COUNT — total typed claims (this module's `counts.total`) and unique
#      claim_ids per symbol. B should retrieve a richer substrate → more distinct,
#      citable claims WITHOUT id churn (deterministic ids must stay stable).
#   2. A/B/C TIER MIX — the `counts.{A,B,C}` distribution. The value is a shift
#      toward higher-tier (A quantified-in-filing, B guidance) claims, not just
#      more Tier-C narrative. Track the A+B share; a B that only inflates C is not
#      worth the model cost.
#   3. LEAK-CHECK PASS RATE — the fraction of built packs with linter_ok=True on
#      the FIRST lint pass (before any scrub) AND after scrub. A wider/richer pack
#      MUST NOT lower the post-scrub pass rate below A's — the firewall
#      (retrieval._scrub_snippet + spot-proximity redaction → build_pack's
#      _blind_pack_lint) is the hard gate; any B that raises leak findings the
#      scrub can't fully clean is a REJECT regardless of claim/tier gains.
# Gate: promote B only if it lifts claim count AND A+B tier share with no
# regression in post-scrub leak-check pass rate, at a defensible cost/symbol.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def type_claims(symbol: str, region: str = "us", *, conn: Any = None,
                with_driver_tags: bool = False) -> dict:
    """Assemble the full tiered claim set for `symbol` from all four extraction
    sources. Pure — reads persisted rows, emits typed claims. Never raises.

    Returns:
        {
          "ok": bool, "symbol": str, "region": str,
          "claims": [claim, ...],           # deterministic, tiered
          "counts": {"A": n, "B": n, "C": n, "total": n},
          "credibility_band": str|None,     # the guidance track-record band used
        }
    """
    sym = (symbol or "").strip().upper()
    empty = {"ok": True, "symbol": sym, "region": region, "claims": [],
             "counts": {"A": 0, "B": 0, "C": 0, "total": 0},
             "credibility_band": None}
    if not sym:
        return empty

    owns_conn = conn is None
    if owns_conn:
        try:
            eng = get_engine()
            conn = eng.connect()
        except Exception as e:
            log.debug("type_claims(%s) connect failed: %s", sym, e)
            return empty

    try:
        # Guidance credibility band (Tier-B weighting) — best-effort.
        credibility_band = None
        try:
            from ..quant_briefing import get_guidance_track_record
            tr = get_guidance_track_record(sym, conn) or {}
            credibility_band = tr.get("guidance_credibility_band")
        except Exception as e:
            log.debug("type_claims(%s) credibility band failed: %s", sym, e)

        claims: list[dict] = []

        # Risks (negative polarity).
        try:
            from ..risk_factors_engine import get_latest_risks
            risks = get_latest_risks(sym)
            if risks:
                claims += _type_risk_opp_items(
                    sym, risks, _RISK_CATS, polarity="negative",
                    source="risk_factors", credibility_band=credibility_band)
        except Exception as e:
            log.debug("type_claims(%s) risks failed: %s", sym, e)

        # Opportunities (positive polarity).
        try:
            from ..opportunities_engine import get_latest_opportunities
            opps = get_latest_opportunities(sym)
            if opps:
                claims += _type_risk_opp_items(
                    sym, opps, _OPP_CATS, polarity="positive",
                    source="opportunities", credibility_band=credibility_band)
        except Exception as e:
            log.debug("type_claims(%s) opps failed: %s", sym, e)

        # Transcript signals.
        try:
            from ..transcript_extraction import get_latest_transcript_signals
            sig = get_latest_transcript_signals(sym)
            if sig:
                claims += _type_transcript(sym, sig, credibility_band)
        except Exception as e:
            log.debug("type_claims(%s) transcript failed: %s", sym, e)

        # Material 8-Ks (driver-model plan, 2026-09-07): the filings that change
        # a read without a print. Typed here so Seam B tags them like any claim.
        try:
            claims += _type_filing_events(sym, region, conn)
        except Exception as e:
            log.debug("type_claims(%s) filing events failed: %s", sym, e)

        # Cross-entity (non-filing inputs, tier 1): what the customers and
        # suppliers state in their own filings, joined to this name's drivers.
        try:
            claims += _type_cross_entity(sym, region, conn)
        except Exception as e:
            log.debug("type_claims(%s) cross-entity failed: %s", sym, e)

        # Vendor research and sell-side (tier 4): recorded by a person with a
        # source; tier C, labelled as an estimate, lowest weight.
        try:
            claims += _type_vendor(sym, region, conn)
        except Exception as e:
            log.debug("type_claims(%s) vendor failed: %s", sym, e)

        # Segments.
        try:
            from ..segment_engine import get_segment_historicals
            segs = get_segment_historicals(sym, conn=conn, axis="product")
            if segs:
                claims += _type_segments(sym, segs)
        except Exception as e:
            log.debug("type_claims(%s) segments failed: %s", sym, e)

        # De-dup by claim_id (a disclosure surfacing twice maps to one claim).
        seen: dict[str, dict] = {}
        for c in claims:
            cid = c["claim_id"]
            if cid not in seen:
                seen[cid] = c
        deduped = list(seen.values())
        # Deterministic ordering: tier (A<B<C), then claim_id.
        _tier_order = {"A": 0, "B": 1, "C": 2}
        deduped.sort(key=lambda c: (_tier_order.get(c["tier"], 3), c["claim_id"]))

        counts = {"A": 0, "B": 0, "C": 0}
        for c in deduped:
            counts[c["tier"]] = counts.get(c["tier"], 0) + 1
        counts["total"] = len(deduped)

        out = {"ok": True, "symbol": sym, "region": region, "claims": deduped,
               "counts": counts, "credibility_band": credibility_band}
        if with_driver_tags:
            # Seam B (driver-model plan, Phase 5): the driver of the company's
            # own vocabulary each claim moves. Rules and the cache only on this
            # path -- the model runs from tag_claims / the tag route.
            try:
                from ..drivers.tagging import tag_claims
                r = tag_claims(sym, region, conn=conn, run_model=False, persist=False, claims=deduped)
                tags = r.get("tags") or {}
                for c in deduped:
                    t = tags.get(c["claim_id"]) or {}
                    c["driver_id"] = t.get("driver_id")
                    c["driver_polarity"] = t.get("polarity")
                    c["tag_source"] = t.get("source")
                    c["tag_confidence"] = t.get("confidence")
                out["driver_tags"] = r.get("counts") or {}
                out["structure_version"] = r.get("version")
            except Exception as e:
                log.debug("type_claims(%s) driver tags failed: %s", sym, e)
        return out
    except Exception as e:
        log.warning("type_claims(%s) failed: %s", sym, e)
        return empty
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _persist_claims(conn, symbol: str, region: str, run_ts: str,
                    claims: list[dict]) -> int:
    """Upsert claims into evidence_claims. Idempotent per (symbol, claim_id):
    re-extraction refreshes run_ts + payload but the id is stable. Each write
    is savepoint-wrapped so one bad row can't poison the batch transaction on
    Postgres. Returns the count written/updated. Never raises past the caller."""
    import json as _json
    is_sqlite = conn.engine.dialect.name == "sqlite"
    n = 0
    for c in claims:
        params = {
            "cid": c["claim_id"], "sym": symbol.upper(), "reg": region,
            "rts": run_ts, "tier": c["tier"],
            "cap": int(c.get("notch_cap", 1)),
            "src": c["source"], "sref": c.get("source_ref"),
            "drv": c.get("driver"), "pol": c.get("polarity", "neutral"),
            "hz": c.get("horizon"), "cb": c.get("credibility_band"),
            "dat": c.get("dated_at"),
            "ctext": (c.get("claim_text") or "")[:400],
            "cjson": _json.dumps(c.get("claim_json") or {}, default=str),
            "csv": CLAIM_SET_VERSION,
        }
        try:
            with conn.begin_nested():
                if is_sqlite:
                    conn.execute(text("""
                        INSERT INTO evidence_claims
                          (claim_id, symbol, region, run_ts, tier, notch_cap,
                           source, source_ref, driver, polarity, horizon,
                           credibility_band, dated_at, claim_text, claim_json,
                           claim_set_version)
                        VALUES
                          (:cid, :sym, :reg, :rts, :tier, :cap,
                           :src, :sref, :drv, :pol, :hz,
                           :cb, :dat, :ctext, :cjson, :csv)
                        ON CONFLICT(symbol, claim_id) DO UPDATE SET
                          run_ts = excluded.run_ts,
                          tier = excluded.tier,
                          notch_cap = excluded.notch_cap,
                          source = excluded.source,
                          source_ref = excluded.source_ref,
                          driver = excluded.driver,
                          polarity = excluded.polarity,
                          horizon = excluded.horizon,
                          credibility_band = excluded.credibility_band,
                          dated_at = excluded.dated_at,
                          claim_text = excluded.claim_text,
                          claim_json = excluded.claim_json,
                          claim_set_version = excluded.claim_set_version
                    """), params)
                else:
                    conn.execute(text("""
                        INSERT INTO evidence_claims
                          (claim_id, symbol, region, run_ts, tier, notch_cap,
                           source, source_ref, driver, polarity, horizon,
                           credibility_band, dated_at, claim_text, claim_json,
                           claim_set_version)
                        VALUES
                          (:cid, :sym, :reg, :rts, :tier, :cap,
                           :src, :sref, :drv, :pol, :hz,
                           :cb, :dat, :ctext, CAST(:cjson AS jsonb), :csv)
                        ON CONFLICT (symbol, claim_id) DO UPDATE SET
                          run_ts = EXCLUDED.run_ts,
                          tier = EXCLUDED.tier,
                          notch_cap = EXCLUDED.notch_cap,
                          source = EXCLUDED.source,
                          source_ref = EXCLUDED.source_ref,
                          driver = EXCLUDED.driver,
                          polarity = EXCLUDED.polarity,
                          horizon = EXCLUDED.horizon,
                          credibility_band = EXCLUDED.credibility_band,
                          dated_at = EXCLUDED.dated_at,
                          claim_text = EXCLUDED.claim_text,
                          claim_json = EXCLUDED.claim_json,
                          claim_set_version = EXCLUDED.claim_set_version
                    """), params)
            n += 1
        except Exception as e:
            log.debug("_persist_claims(%s/%s) skip: %s", symbol, c.get("claim_id"), e)
    return n


def run_claim_typer(symbols: list[str], region: str = "us") -> dict:
    """Batch entry point (script / nightly job): type + persist claims for each
    symbol. Flag-gated (XE_CLAIM_TYPER_ENABLED). Returns {"ok": bool, ...};
    never raises. Watch the returned `claims_written` vs `total_claims` — a
    silent 0 with total>0 is the Postgres write-failure signature."""
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    total_claims = claims_written = symbols_ok = errored = 0
    try:
        eng = get_engine()
        # Two connections: `read_conn` for the (potentially SQLite-incompatible /
        # error-prone) extraction reads, `write_conn` for the transactional
        # upserts. Keeping them separate means a read that poisons its own
        # transaction (a Postgres UndefinedFunction on a jsonb helper, a missing
        # relation) can NEVER cascade into the write savepoint — the exact
        # transaction-poison class the Phase-1 lesson flags, plus it avoids the
        # nested-savepoint RELEASE conflict from double-wrapping reads+writes.
        with eng.connect() as read_conn, eng.connect() as write_conn:
            for raw in symbols:
                sym = (raw or "").strip().upper()
                if not sym:
                    continue
                # READ (own conn) — type_claims never raises; it returns ok=False
                # on failure. Isolate it fully from the write transaction.
                result = type_claims(sym, region, conn=read_conn)
                if not result.get("ok"):
                    errored += 1
                    continue
                claims = result.get("claims") or []
                total_claims += len(claims)
                # WRITE — one per-symbol savepoint so a bad row can't abort the
                # whole batch on Postgres. _persist_claims wraps each claim in
                # its own nested savepoint (distinct names on PG; on SQLite the
                # write path succeeds so no RELEASE conflict arises here).
                run_ts = datetime.now(timezone.utc).isoformat()
                try:
                    with write_conn.begin_nested():
                        claims_written += _persist_claims(
                            write_conn, sym, region, run_ts, claims)
                    symbols_ok += 1
                except Exception as e:
                    errored += 1
                    log.warning("run_claim_typer(%s) write rolled back: %s", sym, e)
            write_conn.commit()
        return {"ok": True, "symbols": len(symbols), "symbols_ok": symbols_ok,
                "errored": errored, "total_claims": total_claims,
                "claims_written": claims_written}
    except Exception as e:
        log.exception("run_claim_typer failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_claims(symbol: str, region: str = "us",
                 *, tier: str | None = None) -> list[dict]:
    """Read the persisted typed claims for a symbol (grader-seat read path).
    Optional `tier` filter. Returns [] on any failure. Never raises."""
    import json as _json
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            q = ("SELECT claim_id, tier, notch_cap, source, source_ref, driver, "
                 "polarity, horizon, credibility_band, dated_at, claim_text, "
                 "claim_json FROM evidence_claims WHERE symbol = :s AND region = :r")
            params: dict[str, Any] = {"s": sym, "r": region}
            if tier:
                q += " AND tier = :t"
                params["t"] = tier
            q += " ORDER BY tier ASC, claim_id ASC"
            rows = conn.execute(text(q), params).fetchall()
    except Exception as e:
        log.debug("fetch_claims(%s) failed: %s", sym, e)
        return []

    out: list[dict] = []
    for r in rows:
        cj = r[11]
        if isinstance(cj, str):
            try:
                cj = _json.loads(cj)
            except _json.JSONDecodeError:
                cj = {}
        out.append({
            "claim_id": r[0], "tier": r[1], "notch_cap": r[2], "source": r[3],
            "source_ref": r[4], "driver": r[5], "polarity": r[6],
            "horizon": r[7], "credibility_band": r[8],
            "dated_at": (r[9].isoformat() if hasattr(r[9], "isoformat") else r[9]),
            "claim_text": r[10], "claim_json": cj if isinstance(cj, dict) else {},
        })
    return out
