"""Seam B: each evidence claim tagged to one driver of its company's
vocabulary, with the direction it implies for that driver's value
(driver-model plan, Phase 5).

The answer space is closed and company-specific: the drivers of the structure
that serves for the name, each with a one-line definition. Rules keep
precedence where the claim already names its target:

  segment-mix claims   -> the segment's carrier driver, direction unclear
  guidance claims      -> the consolidated growth or margin driver when the
                          structure has one, else a company-wide scope the
                          evidence read broadcasts to every segment carrier
  capex guidance       -> no driver (capex is not a driver of any archetype)

Everything else (10-K risks and opportunities, call narrative and analyst
concerns) goes to the model, one claim per call, and an answer outside the
vocabulary is recorded as none. The model chosen is the one the Phase 5
harness (scripts/seam_b_tagging_test.py) admitted; DRIVER_TAG_MODEL overrides.

The evidence read is direction only: net weighted polarity of the tagged
claims, weighted by tier and by the guidance credibility band. It never
produces a magnitude.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from . import model as M
from .store import latest_structure

log = logging.getLogger(__name__)

# Chosen by the Phase 5 test (docs/driver-model/seam_b_tagging_test_2026-09-06.json):
# 3 names x 10 replicates, mean Jaccard on (claim, driver, polarity) --
# Sonnet 5 0.934 (0.93 / 0.90 / 0.97), Haiku 4.5 0.832 (0.84 / 0.77 / 0.89);
# gate 0.85. Sonnet 5 abstains more (none 37-50% vs 10-27%) and agrees with
# itself more; Haiku fills more cells and moves between them.
TAG_MODEL = os.getenv("DRIVER_TAG_MODEL", "claude-sonnet-5")
# The read path never calls the model whatever this says; it gates tag_claims'
# default when called without run_model (the tag route and script pass it).
TAGGING_ENABLED = os.getenv("DRIVER_TAGGING_ENABLED", "1").lower() in ("1", "true", "yes")
MIN_CONFIDENCE = float(os.getenv("DRIVER_TAG_MIN_CONFIDENCE", "0.5"))

POLARITIES = ("higher", "lower", "unclear")
NONE_ID = "none"

# Direction weights for the evidence read: tier and credibility, never magnitude.
_TIER_W = {"A": 1.0, "B": 0.6, "C": 0.5}
_BAND_W = {"HIGH": 1.0, "MEDIUM": 0.6, "LOW": 0.3, "INSUFFICIENT": 0.5}
_BROADCAST_W = 0.5      # a company-wide guidance spread over segment carriers
_LEAN_MIN = 0.5         # with claims on BOTH sides, |net| below this reads as mixed; one-sided evidence leans

SYSTEM = """You tag one piece of evidence about a company to the operating model an equity research engine uses for it.

The model's drivers are listed with one-line definitions. They are the ONLY allowed answers. Pick the single driver whose value the claim most directly moves. If the claim moves several, pick the one it names most specifically. If the claim is about the company as a whole, its financing, its valuation, its share price, sentiment, governance, or anything the listed drivers cannot express, answer "none". Do not invent a driver. When the claim is about the PRICE rather than the business -- the multiple it trades on, a premium or discount, the discount rate or rates, buybacks, index inclusion or flows, sentiment or positioning -- answer "none" and set scope to "valuation", so the claim is kept beside the read as being about the price.

Polarity is the direction the claim implies for THAT DRIVER'S VALUE: "higher" if the driver's value would be higher than otherwise, "lower" if lower, "unclear" if the claim describes the driver without a direction. Judge the driver's value, not whether it is good for the company: a cost ratio rising is "higher".

Confidence is 0 to 1: how sure you are that this driver, not another and not none, is the right tag."""

SCHEMA = {
    # No "list"/"array"/"object" in these hints: _schema_hint_to_tool types by the words.
    "driver_id": "one driver id, exactly as given above, or the string none",
    "polarity": "higher|lower|unclear -- the direction the claim implies for the driver's VALUE",
    "confidence": "float between 0 and 1",
    "reason": "one short clause tying the claim to the driver",
    "scope": "none|valuation -- valuation only when driver_id is none and the claim is about the price, the multiple, rates or flows",
}


# ── vocabulary ─────────────────────────────────────────────────────────────

def vocabulary(structure: dict) -> list[dict[str, Any]]:
    """The closed answer space: every driver with a one-line definition built
    from the structure itself (label, kind, unit, segment)."""
    seg_label = {s.get("id"): s.get("label") or s.get("id") for s in structure.get("segments") or []}
    out = []
    for d in M.all_drivers(structure):
        kind = d.get("kind") or "growth"
        unit = "% change per year" if (d.get("unit") or "pct") == "pct" else "a ratio of revenue"
        seg = d.get("segment")
        where = f"segment: {seg_label.get(seg, seg)}" if seg else "company-wide"
        out.append({"id": d["id"], "label": d.get("label") or d["id"], "kind": kind, "unit": d.get("unit") or "pct",
                    "segment": seg, "definition": f"{d.get('label') or d['id']} ({kind}, {unit}; {where})"})
    return out


def vocabulary_text(vocab: list[dict]) -> str:
    return "\n".join(f"- {v['id']}: {v['definition']}" for v in vocab) + "\n- none: no listed driver expresses this claim"


def _growth_driver(structure: dict) -> str | None:
    ids = {d["id"] for d in M.all_drivers(structure)}
    return "revenue_growth" if "revenue_growth" in ids else None


def _margin_driver(structure: dict) -> str | None:
    md = [d["id"] for d in structure.get("margin_drivers") or []]
    for pref in ("operating_margin", "gross_margin"):
        if pref in md:
            return pref
    return md[0] if md else None


def segment_carriers(structure: dict) -> dict[str, str]:
    """segment id -> its first growth driver (the carrier)."""
    out = {}
    for s in structure.get("segments") or []:
        ds = s.get("drivers") or []
        if ds:
            out[s["id"]] = ds[0]["id"]
    return out


def _norm(s: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _match_segment(structure: dict, name: str) -> str | None:
    n = _norm(name).replace(" member", "").strip()
    if not n:
        return None
    for s in structure.get("segments") or []:
        lab = _norm(s.get("label") or "")
        if n == lab or n == _norm(s.get("id", "").replace("_", " ")):
            return s["id"]
    for s in structure.get("segments") or []:
        lab = _norm(s.get("label") or "")
        if lab and (n in lab or lab in n):
            return s["id"]
    return None


# ── rules ──────────────────────────────────────────────────────────────────

def rule_tag(claim: dict, structure: dict) -> dict[str, Any] | None:
    """Rules keep precedence for segment and guidance claims. Returns a tag or
    None when the claim is the model's to tag."""
    src = claim.get("source")
    if src == "segment":
        seg = _match_segment(structure, claim.get("driver") or "")
        car = segment_carriers(structure).get(seg) if seg else None
        return {"driver_id": car, "polarity": "unclear", "confidence": 1.0 if car else 0.0,
                "scope": None, "source": "rule:segment",
                "reason": f"segment mix claim on {claim.get('driver')}" + ("" if car else " (no matching segment)")}
    if src == "transcript" and (claim.get("claim_json") or {}).get("axis"):
        axis = str(claim["claim_json"].get("axis") or "")
        d = str(claim["claim_json"].get("direction") or "").lower()
        pol = "higher" if d == "raised" else "lower" if d == "lowered" else "unclear"
        if axis.startswith("revenue"):
            did = _growth_driver(structure)
            return {"driver_id": did, "polarity": pol, "confidence": 1.0, "scope": None if did else "growth",
                    "source": "rule:guidance", "reason": "revenue guidance " + d}
        if axis.startswith("margin"):
            did = _margin_driver(structure)
            return {"driver_id": did, "polarity": pol, "confidence": 1.0, "scope": None if did else "margin",
                    "source": "rule:guidance", "reason": "margin guidance " + d}
        return {"driver_id": None, "polarity": "unclear", "confidence": 1.0, "scope": None,
                "source": "rule:guidance", "reason": f"{axis.replace('_', ' ')} is not a driver"}
    return None


def model_eligible(claim: dict, structure: dict) -> bool:
    return rule_tag(claim, structure) is None


# ── the model ──────────────────────────────────────────────────────────────

def _claim_text(claim: dict) -> str:
    cj = claim.get("claim_json") or {}
    parts = [f"Claim ({claim.get('source')}, tier {claim.get('tier')}): {claim.get('claim_text') or ''}"]
    hint = claim.get("driver")
    if hint and claim.get("source") in ("risk_factors", "opportunities", "filing_8k", "cross_entity"):
        parts.append(f"The extractor noted it affects: {hint}")
    if claim.get("source") == "cross_entity" and cj.get("counterparty"):
        parts.append(f"This is a statement by {cj['counterparty']}, a {cj.get('role') or 'counterparty'} of this company, about ITS OWN "
                     f"{cj.get('kind') or 'spending'}; tag the driver of THIS company that the counterparty's {cj.get('kind') or 'spending'} bears on.")
    if claim.get("source") == "filing_8k" and cj.get("kind"):
        parts.append(f"From a material 8-K ({cj.get('kind')}); an agreement or commitment that has not printed yet.")
    if cj.get("supporting_quote"):
        parts.append(f"Quote: {cj['supporting_quote']}")
    return "\n".join(parts)


def validate_tag(out: dict | None, vocab: list[dict]) -> dict[str, Any]:
    """An answer outside the vocabulary is none; a bad polarity is unclear; a
    bad confidence is 0. Deterministic and total."""
    ids = {v["id"] for v in vocab}
    out = out or {}
    did = out.get("driver_id")
    if isinstance(did, (list, tuple)):          # a one-element array is still one answer
        did = did[0] if len(did) == 1 else None
    did = str(did or NONE_ID).strip()
    pol = str(out.get("polarity") or "unclear").strip().lower()
    try:
        conf = float(out.get("confidence"))
    except (TypeError, ValueError):
        conf = 0.0
    conf = max(0.0, min(1.0, conf))
    reason = str(out.get("reason") or "")[:240]
    if did not in ids:
        scope = "valuation" if (did == NONE_ID and str(out.get("scope") or "").strip().lower() == "valuation") else None
        pol = pol if pol in POLARITIES else "unclear"
        return {"driver_id": None, "polarity": pol if scope else "unclear", "confidence": conf if did == NONE_ID else 0.0,
                "scope": scope, "reason": reason if did == NONE_ID else f"answer outside the vocabulary: {did[:40]}"}
    if pol not in POLARITIES:
        pol = "unclear"
    return {"driver_id": did, "polarity": pol, "confidence": conf, "reason": reason}


def model_tag(claim: dict, vocab: list[dict], company: str, model: str | None = None) -> dict[str, Any]:
    """One claim, one call. Never raises: an unavailable model is a tag with
    source 'model:unavailable' and no driver."""
    mdl = model or TAG_MODEL
    user = f"Company: {company}\n\nDrivers:\n{vocabulary_text(vocab)}\n\n{_claim_text(claim)}"
    try:
        from ...integrations.openai_llm import _call_claude
        raw = _call_claude(SYSTEM, user, SCHEMA, mdl)
    except Exception as e:
        log.warning("model_tag(%s): %s", claim.get("claim_id"), e)
        return {"driver_id": None, "polarity": "unclear", "confidence": 0.0, "scope": None,
                "source": "model:unavailable", "model": mdl, "reason": str(e)[:160]}
    t = validate_tag(raw, vocab)
    t.update({"scope": t.get("scope"), "source": "model", "model": mdl})
    return t


# ── persistence ────────────────────────────────────────────────────────────

def cached_tags(conn, symbol: str, region: str, version: int) -> dict[str, dict]:
    rows = conn.execute(text("""
        SELECT claim_id, driver_id, polarity, confidence, scope, source, model, reason
        FROM driver_claim_tags WHERE symbol = :s AND region = :r AND structure_version = :v"""),
        {"s": symbol.upper(), "r": region, "v": int(version)}).fetchall()
    return {r[0]: {"driver_id": r[1], "polarity": r[2], "confidence": r[3], "scope": r[4],
                   "source": r[5], "model": r[6], "reason": r[7]} for r in rows}


def carry_forward_tags(conn, symbol: str, region: str, version: int, vocab_ids: set[str],
                       renamed: dict[str, str] | None = None) -> int:
    """A new structure version starts with an empty cache. Where the newest
    earlier version tagged a claim to a driver that still exists (or to none),
    that tag carries forward marked 'model:carried'; a claim tagged to a
    driver the new version dropped is left for the model to re-tag. No spend."""
    sym = symbol.upper()
    try:
        prev = conn.execute(text("SELECT MAX(structure_version) FROM driver_claim_tags WHERE symbol = :s AND region = :r "
                                 "AND structure_version < :v"), {"s": sym, "r": region, "v": int(version)}).scalar()
        if prev is None:
            return 0
        rows = conn.execute(text("""
            SELECT claim_id, driver_id, polarity, confidence, scope, source, model, reason, claim_text
            FROM driver_claim_tags WHERE symbol = :s AND region = :r AND structure_version = :p"""),
            {"s": sym, "r": region, "p": int(prev)}).fetchall()
    except Exception as e:
        conn.rollback()
        log.debug("carry_forward_tags(%s): %s", sym, e)
        return 0
    carried: dict[str, dict] = {}
    claims: dict[str, dict] = {}
    renamed = renamed or {}
    for cid, did, pol, conf, scope, src, mdl, reason, ctext in rows:
        if src in ("pending", "model:unavailable") or src.startswith("rule:"):
            continue                      # rules are recomputed; outages are not answers
        if did in renamed:
            did = renamed[did]            # the same line under a new basis (register 76)
        if did and did not in vocab_ids:
            continue                      # the driver is gone; the model re-tags
        carried[cid] = {"driver_id": did, "polarity": pol, "confidence": conf, "scope": scope,
                        "source": "human" if src == "human" else "model:carried", "model": mdl,
                        "reason": f"carried from v{prev}: {reason or ''}"[:240]}
        claims[cid] = {"claim_text": ctext}
    # A person's tag outranks the model's from ANY earlier version, as long as
    # its driver still exists: Microsoft's LinkedIn correction on v10 was lost
    # when v16 had no LinkedIn driver and v18 carried v16's model answer.
    try:
        humans = conn.execute(text("""
            SELECT claim_id, driver_id, polarity, structure_version, claim_text FROM driver_claim_tags
            WHERE symbol = :s AND region = :r AND structure_version < :v AND source = 'human'
            ORDER BY structure_version DESC"""), {"s": sym, "r": region, "v": int(version)}).fetchall()
    except Exception:
        conn.rollback()
        humans = []
    seen_human: set[str] = set()
    for cid, did, pol, hv, ctext in humans:
        if cid in seen_human:
            continue
        seen_human.add(cid)
        if did in renamed:
            did = renamed[did]
        if did and did not in vocab_ids:
            continue
        if carried.get(cid, {}).get("source") == "human":
            continue
        carried[cid] = {"driver_id": did, "polarity": pol, "confidence": 1.0, "scope": None, "source": "human",
                        "model": None, "reason": f"a person's tag on v{hv}, carried"}
        claims[cid] = {"claim_text": ctext}
    n = persist_tags(conn, sym, region, version, carried, claims) if carried else 0
    if n:
        conn.commit()
    return n


def _recover(conn) -> None:
    """A long model loop outlives the database's idle timeout; SQLAlchemy then
    refuses every statement until the invalid transaction is rolled back.
    Roll back, and the next statement reconnects."""
    try:
        conn.rollback()
    except Exception:
        pass


def persist_tags(conn, symbol: str, region: str, version: int, tags: dict[str, dict], claims: dict[str, dict]) -> int:
    n = 0
    now = datetime.now(timezone.utc).isoformat()
    for cid, t in tags.items():
        if t.get("source") == "model:unavailable":
            continue      # never cache an outage as an answer
        p = {"s": symbol.upper(), "r": region, "c": cid, "v": int(version), "d": t.get("driver_id"),
             "p": t.get("polarity") or "unclear", "cf": t.get("confidence"), "sc": t.get("scope"),
             "src": t.get("source") or "model", "m": t.get("model"), "rs": (t.get("reason") or "")[:240],
             "ct": ((claims.get(cid) or {}).get("claim_text") or "")[:400], "now": now}
        for attempt in (1, 2):
            try:
                with conn.begin_nested():
                    conn.execute(text("""
                        DELETE FROM driver_claim_tags WHERE symbol = :s AND region = :r AND claim_id = :c
                          AND structure_version = :v"""), p)
                    conn.execute(text("""
                        INSERT INTO driver_claim_tags (symbol, region, claim_id, structure_version, driver_id, polarity,
                          confidence, scope, source, model, reason, claim_text, created_at)
                        VALUES (:s, :r, :c, :v, :d, :p, :cf, :sc, :src, :m, :rs, :ct, :now)"""), p)
                n += 1
                break
            except Exception as e:
                msg = str(e)
                if attempt == 1 and ("rolled back" in msg or "invalid transaction" in msg or "closed" in msg or "SSL" in msg):
                    _recover(conn)            # the connection died under a long loop; reconnect and retry this row once
                    continue
                (log.warning if n == 0 else log.debug)("persist_tags(%s/%s): %s", symbol, cid, msg[:160])
                break
    return n


# ── the seam ───────────────────────────────────────────────────────────────

def tag_claims(symbol: str, region: str = "us", *, conn=None, model: str | None = None,
               run_model: bool | None = None, persist: bool = True, claims: list[dict] | None = None,
               structure_row: dict | None = None, max_model_calls: int = 200) -> dict[str, Any]:
    """Tag every typed claim for a name against the structure that serves.
    Rules first, then the cache, then the model for what is left (only when
    run_model, default DRIVER_TAGGING_ENABLED). Returns the tags keyed by
    claim id and the counts. Never raises."""
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = structure_row or latest_structure(conn, sym, region)
        if not row:
            return {"ok": False, "symbol": sym, "reason": "no structure", "tags": {}, "counts": {}}
        structure, version = row["structure"], int(row["version"])
        if claims is None:
            from ..expectations.claim_typer import type_claims
            claims = (type_claims(sym, region, conn=conn) or {}).get("claims") or []
        by_id = {c["claim_id"]: c for c in claims}
        vocab = vocabulary(structure)
        company = _company_name(sym, conn)
        use_model = TAGGING_ENABLED if run_model is None else bool(run_model)
        try:
            cache = cached_tags(conn, sym, region, version)
            if not cache and persist:
                if carry_forward_tags(conn, sym, region, version, {v["id"] for v in vocab}):
                    cache = cached_tags(conn, sym, region, version)
        except Exception as e:
            log.debug("tag_claims(%s): cache read failed: %s", sym, e)
            conn.rollback()
            cache = {}
        tags: dict[str, dict] = {}
        counts = {"rule": 0, "cached": 0, "model": 0, "pending": 0, "unavailable": 0}
        fresh: dict[str, dict] = {}
        flushed: set[str] = set()
        persisted_running = [0]
        calls = 0
        for cid, c in by_id.items():
            r = rule_tag(c, structure)
            if r is not None:
                tags[cid] = dict(r, model=None); counts["rule"] += 1
                if cid not in cache:
                    fresh[cid] = tags[cid]
                continue
            if cid in cache and cache[cid].get("source") != "model:unavailable":
                tags[cid] = cache[cid]; counts["cached"] += 1
                continue
            if not use_model or calls >= max_model_calls:
                tags[cid] = {"driver_id": None, "polarity": "unclear", "confidence": 0.0, "scope": None,
                             "source": "pending", "model": None, "reason": "not yet tagged"}
                counts["pending"] += 1
                continue
            t = model_tag(c, vocab, company, model)
            # Persist as we go: a batch of two hundred calls outlives the
            # database's idle timeout, and an answer paid for is not lost.
            if persist and len(fresh) and len(fresh) % 20 == 0:
                try:
                    persisted_so_far = persist_tags(conn, sym, region, version, {k: v for k, v in fresh.items() if k not in flushed}, by_id)
                    flushed.update(k for k in fresh if k not in flushed)
                    conn.commit()
                    persisted_running[0] += persisted_so_far
                except Exception as e:
                    log.warning("tag_claims(%s): interim persist failed: %s", sym, str(e)[:120])
                    _recover(conn)
            calls += 1
            tags[cid] = t
            if t["source"] == "model":
                counts["model"] += 1; fresh[cid] = t
            else:
                counts["unavailable"] += 1
        persisted = persisted_running[0]
        if persist and fresh:
            try:
                persisted += persist_tags(conn, sym, region, version, {k: v for k, v in fresh.items() if k not in flushed}, by_id)
                conn.commit()
            except Exception as e:
                log.warning("tag_claims(%s): persist failed: %s", sym, e)
                conn.rollback()
            if persisted < len(fresh):
                # A model answer that did not reach the cache is spend lost; say so loudly.
                log.warning("tag_claims(%s): %d of %d fresh tags persisted", sym, persisted, len(fresh))
        counts["persisted"] = persisted
        counts["fresh"] = len(fresh)
        return {"ok": True, "symbol": sym, "version": version, "tags": tags, "counts": counts,
                "model": model or TAG_MODEL, "n_claims": len(by_id)}
    except Exception as e:
        log.exception("tag_claims(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200], "tags": {}, "counts": {}}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def _company_name(symbol: str, conn) -> str:
    try:
        from ..symbol_enrichment import get_enriched_symbols
        e = (get_enriched_symbols([symbol]) or {}).get(symbol) or {}
        name = e.get("name") or e.get("company_name")
        return f"{name} ({symbol})" if name else symbol
    except Exception:
        return symbol


def override_tag(conn, symbol: str, region: str, claim_id: str, driver_id: str | None, polarity: str,
                 reviewer: str, claim_text: str | None = None) -> dict[str, Any]:
    """A person's tag replaces the model's for this structure version. The
    read path serves the cache, so the override is live at once."""
    sym = symbol.upper()
    row = latest_structure(conn, sym, region)
    if not row:
        return {"ok": False, "reason": "no structure"}
    vocab = {v["id"] for v in vocabulary(row["structure"])}
    if driver_id and driver_id not in vocab:
        return {"ok": False, "reason": f"driver outside the vocabulary: {driver_id}"}
    pol = polarity if polarity in POLARITIES else "unclear"
    tag = {"driver_id": driver_id or None, "polarity": pol, "confidence": 1.0, "scope": None,
           "source": "human", "model": None, "reason": f"reviewed by {reviewer}"}
    n = persist_tags(conn, sym, region, int(row["version"]), {claim_id: tag}, {claim_id: {"claim_text": claim_text or ""}})
    conn.commit()
    return {"ok": n == 1, "claim_id": claim_id, "tag": tag, "version": row["version"]}


# ── the evidence read ──────────────────────────────────────────────────────

def _weight(claim: dict) -> float:
    w = _TIER_W.get(claim.get("tier"), 0.5)
    if claim.get("tier") == "B":
        w *= _BAND_W.get(str(claim.get("credibility_band") or "INSUFFICIENT").upper(), 0.5)
    return w


def evidence_by_driver(structure: dict, claims: list[dict], tags: dict[str, dict]) -> dict[str, dict[str, Any]]:
    """Direction only. For each driver: the claims tagged to it (confidence at
    or above the floor), their weighted net direction, and a lean word."""
    carriers = segment_carriers(structure)
    per: dict[str, dict] = {d["id"]: {"net": 0.0, "for": 0, "against": 0, "unclear": 0, "claims": []}
                            for d in M.all_drivers(structure)}
    # A counterparty states its capex in every release; counting each one is
    # not more evidence, it is the same evidence again. Cross-entity claims
    # enter the lean once per (counterparty, kind): the newest.
    newest: dict[tuple, str] = {}
    for c in claims:
        if c.get("source") != "cross_entity":
            continue
        cj = c.get("claim_json") or {}
        key = (cj.get("counterparty"), cj.get("kind"))
        d = str(c.get("dated_at") or "")
        if key not in newest or d > newest[key][0]:
            newest[key] = (d, c["claim_id"])
    keep_xe = {cid for _, cid in newest.values()}
    valuation = {"for": 0, "against": 0, "unclear": 0, "claims": []}
    for c in claims:
        t = tags.get(c["claim_id"])
        if not t or t.get("source") in ("pending", "model:unavailable"):
            continue
        if (t.get("confidence") or 0.0) < MIN_CONFIDENCE:
            continue
        if not t.get("driver_id") and t.get("scope") == "valuation":
            # about the price, not the business (register 78, phase 4): kept beside the read
            pol = t.get("polarity") or "unclear"
            valuation["for" if pol == "higher" else "against" if pol == "lower" else "unclear"] += 1
            valuation["claims"].append({"claim_id": c["claim_id"], "polarity": pol, "tier": c.get("tier"), "source": c.get("source"),
                                        "text": (c.get("claim_text") or "")[:160]})
            continue
        if c.get("source") == "cross_entity" and c["claim_id"] not in keep_xe:
            continue
        targets: list[tuple[str, float]] = []
        if t.get("driver_id"):
            targets = [(t["driver_id"], 1.0)]
        elif t.get("scope") == "growth":
            targets = [(car, _BROADCAST_W) for car in carriers.values()]
        elif t.get("scope") == "margin":
            targets = [(m["id"], _BROADCAST_W) for m in structure.get("margin_drivers") or []]
        for did, bw in targets:
            if did not in per:
                continue
            w = _weight(c) * bw
            pol = t.get("polarity") or "unclear"
            sign = 1.0 if pol == "higher" else -1.0 if pol == "lower" else 0.0
            per[did]["net"] += w * sign
            per[did]["for" if sign > 0 else "against" if sign < 0 else "unclear"] += 1
            per[did]["claims"].append({"claim_id": c["claim_id"], "polarity": pol, "tier": c.get("tier"),
                                       "source": c.get("source"), "tag_source": t.get("source"),
                                       "confidence": t.get("confidence"), "weight": round(w, 2),
                                       "text": (c.get("claim_text") or "")[:160],
                                       "broadcast": bw < 1.0})
    out: dict[str, dict] = {}
    for did, p in per.items():
        lean, basis = _lean(p)
        out[did] = {"driver_id": did, "lean": lean, "basis": basis, "net": round(p["net"], 2), "for": p["for"],
                    "against": p["against"], "unclear": p["unclear"], "claims": p["claims"]}
    if valuation["claims"]:
        out["_valuation"] = {"driver_id": None, "scope": "valuation", **valuation,
                             "basis": f"{len(valuation['claims'])} claim{'s' if len(valuation['claims']) != 1 else ''} about the price, not the business"}
    return out


def _lean(p: dict) -> tuple[str | None, str]:
    n = p["for"] + p["against"] + p["unclear"]
    if n == 0:
        return None, "no tagged claims"
    if p["for"] and not p["against"] or p["net"] >= _LEAN_MIN:
        return "higher", f"{p['for']} claim{'s' if p['for'] != 1 else ''} for, {p['against']} against"
    if p["against"] and not p["for"] or p["net"] <= -_LEAN_MIN:
        return "lower", f"{p['against']} claim{'s' if p['against'] != 1 else ''} against, {p['for']} for"
    if p["for"] or p["against"]:
        return "mixed", f"{p['for']} for, {p['against']} against; no net direction"
    return "noted", f"{p['unclear']} claim{'s' if p['unclear'] != 1 else ''} without a direction"


def driver_signs(structure: dict, seg_id: str) -> dict[str, float]:
    """Which way each of a segment's drivers moves the segment's growth: the
    sign of a numerical partial of growth_expr at a neutral point. A drag
    driver (higher drag, lower growth) comes out negative."""
    seg = next((s for s in structure.get("segments") or [] if s.get("id") == seg_id), None)
    if not seg or not seg.get("growth_expr"):
        return {}
    ids = [d["id"] for d in seg.get("drivers") or []]
    base = {i: 0.05 for i in ids}
    g0 = M.evaluate(seg["growth_expr"], base)
    out: dict[str, float] = {}
    for i in ids:
        g1 = M.evaluate(seg["growth_expr"], dict(base, **{i: 0.06}))
        out[i] = 1.0 if g0 is None or g1 is None or g1 >= g0 else -1.0
    return out


def aggregate_evidence(parts: list[dict], label: str, signs: dict[str, float] | None = None) -> dict[str, Any]:
    """A carrier row stands for a segment whose decomposition is unobserved:
    its evidence is the union of its drivers' evidence, one claim counted
    once, each claim's direction read through the driver's sign in the
    segment's growth (higher drag is lower growth)."""
    p = {"net": 0.0, "for": 0, "against": 0, "unclear": 0}
    seen: set[str] = set()
    claims: list[dict] = []
    for e in parts:
        ds = (signs or {}).get(e.get("driver_id"), 1.0)
        for k in e.get("claims") or []:
            if k["claim_id"] in seen:
                continue
            sign = (1.0 if k["polarity"] == "higher" else -1.0 if k["polarity"] == "lower" else 0.0) * ds
            seen.add(k["claim_id"])
            claims.append(dict(k, via=e.get("driver_id"), polarity=("higher" if sign > 0 else "lower" if sign < 0 else "unclear")))
            p["net"] += (k.get("weight") or 0.0) * sign
            p["for" if sign > 0 else "against" if sign < 0 else "unclear"] += 1
    lean, basis = _lean(p)
    return {"lean": lean, "basis": (basis + f"; {label}") if lean else basis, "net": round(p["net"], 2),
            "for": p["for"], "against": p["against"], "unclear": p["unclear"], "claims": claims, "aggregated": True}


def evidence_for_table(symbol: str, conn, structure: dict, version: int, region: str = "us",
                       claims: list[dict] | None = None) -> dict[str, dict[str, Any]]:
    """The read path: rules plus the cache, never the model. A new structure
    version inherits the previous version's tags where the driver survives
    (a write, but not a spend). Empty on any failure."""
    try:
        if claims is None:
            from ..expectations.claim_typer import type_claims
            claims = (type_claims(symbol, region, conn=conn) or {}).get("claims") or []
        try:
            if not cached_tags(conn, symbol, region, version):
                carry_forward_tags(conn, symbol, region, version, {d["id"] for d in M.all_drivers(structure)})
        except Exception as e:
            conn.rollback()
            log.debug("evidence_for_table(%s): carry forward: %s", symbol, e)
        r = tag_claims(symbol, region, conn=conn, run_model=False, persist=False, claims=claims,
                       structure_row={"structure": structure, "version": version})
        if not r.get("ok"):
            return {}
        ev = evidence_by_driver(structure, claims, r["tags"])
        pending = (r.get("counts") or {}).get("pending", 0)
        if pending:
            for v in ev.values():
                v["pending"] = pending
        return ev
    except Exception as e:
        log.debug("evidence_for_table(%s): %s", symbol, e)
        return {}
