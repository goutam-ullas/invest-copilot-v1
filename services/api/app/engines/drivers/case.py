"""Seam C v2: the case on driver deltas (driver-model plan, Phase 6).

In: the driver table (what printed, the trend, what the price needs), the
sensitivities, the fragile assumptions the engine ranked, the variant
perception it computed, and the claims Seam B tagged to each driver.
Out: the story, the mechanism behind each fragile assumption, bear and bull
as two weightings over the same table, what would settle each, and the
variant perception narrated. Every field is prose or a driver reference.
No numbers: the engine prints every one beside the words.

Guards, applied per field so one bad field does not discard a good story:
  digit guard          a figure may appear only if the pack or a claim holds it
  word-magnitude guard "double what it has historically compounded" is a figure
  reference guard      a driver_id outside the vocabulary is dropped, logged
The guard log travels with the case; the Phase 6 test counts it.

Cached by case_id -- a digest of what the prose describes (structure version,
each driver's price-implied and trend to the point, the common delta, the
evidence leans) -- so it is regenerated when the read changes and never on a
schedule. A read serves the cache or the latest case flagged stale; it never
spends. Generation is an explicit act: the case route or the script.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

CASE_V2 = os.getenv("XE_CASE_V2", "0").lower() in ("1", "true", "yes")
CASE_MODEL = os.getenv("XE_CASE_V2_MODEL", "claude-opus-5")
# Claims shown per driver, by weight. The 2026-09-06 gate showed the judge
# rewarding v1's evidence breadth (every typed claim) over v2's five-per-driver
# pack, so attempt 2 (register item 7) lifts the cap: 0 means every claim.
MAX_CLAIMS_PER_DRIVER = int(os.getenv("XE_CASE_V2_MAX_CLAIMS", "5") or "5")
PROSE_FIELDS = ("story", "bear_weighting", "bull_weighting", "variant_perception")

CONTRACT = """You write the case for a company whose operating model an engine has already priced.

You are given the model's drivers with what each last printed, its trend, and what today's price needs it to be; how much the price moves when each one moves; the assumptions the engine ranks as most fragile (large sensitivity, price far from trend); the direction the filings and calls lean on each driver, with the claims behind them; and the computed gap between what the price implies and the trend. Every number you need is already computed and will be printed beside your words.

Write, in terms of THESE drivers and nothing else:

1. THE STORY. What the argument about this business actually is, stated as which drivers it turns on. Two or three sentences. Not a summary of the numbers.

2. THE FRAGILE ASSUMPTIONS. For each fragile driver you are given: the MECHANISM -- what concretely has to happen in the business for the price's requirement to hold, and what the tagged claims say about it. A contract renewal, a mix shift, a capacity limit, a customer bringing work in-house. Not "growth slows". Reference the driver by its id.

3. TWO WEIGHTINGS OF THE SAME TABLE. The bear weighting: which drivers a careful bear leans on and why those, given the claims. The bull weighting: which drivers a careful bull leans on and why. Same table, different emphasis. List the driver ids each one rests on.

4. WHAT WOULD SETTLE IT. For up to three drivers: the observable that would tell us -- a print, a disclosure, a customer action -- and why it is decisive.

5. THE VARIANT PERCEPTION. The engine computed where the price sits relative to the trend on the drivers that matter most. Say what a holder of today's price must believe that the trend does not show, and what the trend believer must doubt. Prose only.

HARD RULES
  * State NO figure of your own. No growth rates, no margins, no prices, no percentages, no multiples, no dollar amounts, no counts of claims. Not even ones you can infer from what you were shown. The engine prints every number; your job is why.
  * Give no magnitude for anything -- not a band, not "about a fifth", not "double".
  * Refer to drivers ONLY by the ids in the list. Do not invent a driver.
  * Do not say whether the stock is cheap, expensive, a buy, a sell, or whether you agree with the price. The reader forms that view.
  * Specific beats comprehensive. Two or three sentences per field."""

SCHEMA = {
    "story": "2-3 sentences: what the argument turns on, in terms of the drivers. No figures.",
    "fragile": "list of {driver_id, mechanism, what_the_claims_say} -- one per fragile driver given. No figures.",
    "bear_weighting": "2-3 sentences: which drivers a careful bear leans on and why. No figures.",
    "bear_drivers": "list of str: the driver ids the bear weighting rests on",
    "bull_weighting": "2-3 sentences: which drivers a careful bull leans on and why. No figures.",
    "bull_drivers": "list of str: the driver ids the bull weighting rests on",
    "watch": "list of {driver_id, observable, why} -- up to three. No figures.",
    "variant_perception": "2-3 sentences: what the price believes that the trend does not show. No figures.",
    "abstained": "true only if the evidence does not support a case at all",
}


# ── the pack ───────────────────────────────────────────────────────────────

def _r(x: Any, nd: int = 3) -> Any:
    try:
        return round(float(x), nd) if x is not None else None
    except (TypeError, ValueError):
        return None


def build_pack(consultation: dict, claims_by_driver: dict[str, list[dict]] | None = None, *,
               max_claims: int | None = None) -> dict[str, Any]:
    """What the model is shown, which is also the allowed-digit set. Built from
    the consultation read so the words describe exactly what the page prints.
    `max_claims` caps the claims per driver (default MAX_CLAIMS_PER_DRIVER; 0 = all)."""
    c = consultation
    cap = MAX_CLAIMS_PER_DRIVER if max_claims is None else max_claims
    drivers = c.get("drivers") or {}
    sens = {s["driver_id"]: s for s in c.get("sensitivities") or []}
    ev = c.get("evidence") or {}
    rows = []
    for did, row in drivers.items():
        validity = row.get("issuer_driver_validity") or {}
        if validity and not validity.get("case_allowed", False):
            continue
        e = ev.get(did) or {}
        claims = [{"text": k.get("text"), "polarity": k.get("polarity"), "tier": k.get("tier"), "source": k.get("source")}
                  for k in (sorted(e.get("claims") or [], key=lambda k: -(k.get("weight") or 0))[:cap] if cap else sorted(e.get("claims") or [], key=lambda k: -(k.get("weight") or 0)))]
        price_allowed = True if not validity else bool(validity.get("price_needs_allowed"))
        rows.append({
            "driver_id": did, "label": row.get("label"), "unit": row.get("unit"), "kind": row.get("kind"),
            "segment": row.get("segment"), "carrier": bool(row.get("carrier")),
            "last_printed": _r((row.get("reported") or {}).get("value")),
            "n_observations": (row.get("reported") or {}).get("n_observations"),
            "trend": _r(((row.get("trend") or {}).get("path") or [None])[0]),
            "unpriceable": bool((row.get("trend") or {}).get("unpriceable")),
            "price_needs": _r((row.get("price_implied") or {}).get("value")) if price_allowed else None,
            "price_needs_basis": (row.get("price_implied") or {}).get("basis"),
            "price_move_for_1sd": _r(sens.get(did, {}).get("span_pct")),
            "evidence_lean": e.get("lean"), "claims_for": e.get("for"), "claims_against": e.get("against"),
            "claims": claims,
        })
    st = c.get("structure") or {}
    pr = c.get("price") or {}
    return {
        "symbol": c.get("symbol"),
        "structure": {"archetype": st.get("archetype"), "version": st.get("version"), "status": st.get("status"),
                      "segments": [{"id": s.get("id"), "label": s.get("label"), "weight": _r(s.get("weight")),
                                    "growth_expr": s.get("growth_expr")} for s in st.get("segments") or []],
                      "margin_expr": st.get("margin_expr")},
        "price": {"spot": _r(pr.get("spot"), 2), "at_trend": _r(pr.get("at_trend"), 2),
                  "common_growth_delta": _r((pr.get("needs_common_growth_delta") or {}).get("value"))},
        "drivers": rows,
        "fragile": [{"driver_id": f["driver_id"], "label": f.get("label"), "trend": _r(f.get("trend")),
                     "price_needs": _r(f.get("price_implied")), "delta": _r(f.get("delta")),
                     "price_move_for_1sd": _r(f.get("span_pct"))} for f in c.get("fragile") or []],
        "variant_perception": {k: {"price_implied": _r(v.get("price_implied")), "trend": _r(v.get("trend")), "delta": _r(v.get("delta"))}
                               for k, v in (c.get("variant_perception") or {}).items()},
    }


def case_id_for(pack: dict) -> str:
    key = {"v": (pack.get("structure") or {}).get("version"),
           "d": {r["driver_id"]: (_r(r.get("price_needs"), 2), _r(r.get("trend"), 2), r.get("evidence_lean"))
                 for r in pack.get("drivers") or []},
           "cg": _r((pack.get("price") or {}).get("common_growth_delta"), 2)}
    return hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:20]


def _pack_text(pack: dict) -> str:
    ids = [r["driver_id"] for r in pack.get("drivers") or []]
    return (f"Driver ids you may reference: {', '.join(ids)}\n\n"
            + json.dumps(pack, default=str, sort_keys=True)[:16000]
            + "\n\nWrite the case. Return ONLY the structured fields.")


# ── guards ─────────────────────────────────────────────────────────────────

def _flat_claims(pack: dict) -> list[dict]:
    """The pack's claims in the shape the narrator's guard reads (claim_text)."""
    out = []
    for r in pack.get("drivers") or []:
        for i, k in enumerate(r.get("claims") or []):
            out.append({"claim_id": f"{r['driver_id']}:{i}", "claim_text": k.get("text") or ""})
    return out


def guard(raw: dict, pack: dict) -> tuple[dict[str, Any], list[dict]]:
    """Apply the three guards field by field. Returns (kept, guard_log)."""
    from ..expectations.case_layer import word_magnitude
    from ..expectations.expectations_narrator import validate
    vocab = {r["driver_id"] for r in pack.get("drivers") or []}
    claims = _flat_claims(pack)
    cited = [c["claim_id"] for c in claims]
    kept: dict[str, Any] = {}
    glog: list[dict] = []

    def prose_ok(field: str, txt: str) -> str | None:
        txt = (txt or "").strip()
        if not txt:
            return None
        ok, why = validate(txt, claims, cited, pack)
        if ok:
            wm = word_magnitude(txt)
            if wm:
                ok, why = False, f"word magnitude {wm!r}"
        if not ok:
            glog.append({"field": field, "kind": "digit" if "figure" in (why or "") else "magnitude", "why": why})
            return None
        return txt

    for f in PROSE_FIELDS:
        t = prose_ok(f, str(raw.get(f) or ""))
        if t:
            kept[f] = t
    fr = []
    for i, item in enumerate(raw.get("fragile") or []):
        if not isinstance(item, dict):
            continue
        did = str(item.get("driver_id") or "").strip()
        if did not in vocab:
            glog.append({"field": f"fragile[{i}]", "kind": "reference", "why": f"driver outside the vocabulary: {did[:40]}"})
            continue
        mech = prose_ok(f"fragile[{i}].mechanism", str(item.get("mechanism") or ""))
        says = prose_ok(f"fragile[{i}].what_the_claims_say", str(item.get("what_the_claims_say") or ""))
        if mech or says:
            fr.append({"driver_id": did, "mechanism": mech, "what_the_claims_say": says})
    kept["fragile"] = fr
    for side in ("bear_drivers", "bull_drivers"):
        ids = []
        for d in raw.get(side) or []:
            d = str(d or "").strip()
            if d in vocab:
                if d not in ids:
                    ids.append(d)
            else:
                glog.append({"field": side, "kind": "reference", "why": f"driver outside the vocabulary: {d[:40]}"})
        kept[side] = ids
    bear = re.sub(r"[^a-z0-9]+", " ", str(kept.get("bear_weighting") or "").lower()).strip()
    bull = re.sub(r"[^a-z0-9]+", " ", str(kept.get("bull_weighting") or "").lower()).strip()
    if bear and bear == bull:
        kept.pop("bear_weighting", None)
        kept.pop("bull_weighting", None)
        kept["bear_drivers"] = []
        kept["bull_drivers"] = []
        glog.append({"field": "case_balance", "kind": "symmetry", "why": "bear and bull cases repeat the same mechanism"})
    watch = []
    for i, item in enumerate(raw.get("watch") or []):
        if not isinstance(item, dict):
            continue
        did = str(item.get("driver_id") or "").strip()
        if did not in vocab:
            glog.append({"field": f"watch[{i}]", "kind": "reference", "why": f"driver outside the vocabulary: {did[:40]}"})
            continue
        obs = prose_ok(f"watch[{i}].observable", str(item.get("observable") or ""))
        why = prose_ok(f"watch[{i}].why", str(item.get("why") or ""))
        if obs:
            watch.append({"driver_id": did, "observable": obs, "why": why})
    kept["watch"] = watch[:3]
    return kept, glog


# ── generation ─────────────────────────────────────────────────────────────

def generate(pack: dict, *, model: str | None = None) -> dict[str, Any]:
    """One completion, guarded. Never raises."""
    mdl = model or CASE_MODEL
    try:
        from ...integrations.openai_llm import _call_claude
        raw = _call_claude(CONTRACT, _pack_text(pack), SCHEMA, mdl)
    except Exception as e:
        log.warning("case.generate(%s): %s", pack.get("symbol"), e)
        return {"ok": False, "reason": "llm_unavailable", "error": str(e)[:200]}
    if not isinstance(raw, dict):
        return {"ok": False, "reason": "no_structured_output"}
    kept, glog = guard(raw, pack)
    has_prose = any(kept.get(f) for f in PROSE_FIELDS) or kept.get("fragile")
    if not has_prose:
        return {"ok": False, "reason": "everything_rejected", "guard_log": glog}
    return {"ok": True, "version": 2, **kept, "abstained": bool(raw.get("abstained")) and not kept.get("story"),
            "guard_log": glog, "leaks_caught": len(glog), "model": mdl, "case_id": case_id_for(pack)}


def _label_for(pack: dict, driver_id: str) -> str:
    row = next((r for r in (pack.get("drivers") or []) if r.get("driver_id") == driver_id), None) or {}
    return str(row.get("label") or driver_id).strip() or driver_id


def _choose_focus_driver(pack: dict, focus_driver_id: str | None = None) -> str | None:
    rows = [r for r in (pack.get("drivers") or []) if r.get("driver_id")]
    ids = {str(r.get("driver_id")) for r in rows}
    if focus_driver_id and focus_driver_id in ids:
        return str(focus_driver_id)
    for item in pack.get("fragile") or []:
        did = str((item or {}).get("driver_id") or "")
        if did in ids:
            return did
    ranked = sorted(
        rows,
        key=lambda r: abs(float(r.get("price_move_for_1sd") or 0.0)),
        reverse=True,
    )
    return str((ranked[0] if ranked else {}).get("driver_id") or "") or None


def _support_driver_ids(pack: dict, focus: str | None, limit: int = 3) -> list[str]:
    ids: list[str] = []
    if focus:
        ids.append(focus)
    for item in pack.get("fragile") or []:
        did = str((item or {}).get("driver_id") or "")
        if did and did not in ids:
            ids.append(did)
    rows = sorted(
        [r for r in (pack.get("drivers") or []) if r.get("driver_id")],
        key=lambda r: abs(float(r.get("price_move_for_1sd") or 0.0)),
        reverse=True,
    )
    for row in rows:
        did = str(row.get("driver_id") or "")
        if did and did not in ids:
            ids.append(did)
    return ids[:limit]


def deterministic_case(pack: dict, *, focus_driver_id: str | None = None,
                       reason: str = "integrity_repair") -> dict[str, Any]:
    """A no-credit bridge case for integrity repair.

    This is deliberately narrower than the LLM-authored case. It does not add
    sourced color or new facts; it makes the load-bearing driver explicit across
    the same case fields the product surfaces, so a missing or stale cache does
    not force a paid model call before the read can be evaluated.
    """
    focus = _choose_focus_driver(pack, focus_driver_id)
    if not focus:
        return {"ok": False, "reason": "no_driver_vocabulary"}
    support = _support_driver_ids(pack, focus)
    focus_label = _label_for(pack, focus)
    other = [d for d in support if d != focus]
    other_text = ", ".join(other) if other else "the remaining drivers"
    case = {
        "ok": True,
        "version": 2,
        "story": (
            f"The argument turns on {focus}: whether {focus_label} can follow the path the model is testing. "
            f"The rest of the table matters because it either confirms that path or offsets it through {other_text}."
        ),
        "fragile": [
            {
                "driver_id": did,
                "mechanism": (
                    f"{did} has to move in a way that is consistent with the read's priced operating path."
                ),
                "what_the_claims_say": (
                    f"The sourced evidence attached to {did} should be read as the support or pressure on that path."
                ),
            }
            for did in support
        ],
        "bear_weighting": (
            f"A careful bear starts with {focus}, because that driver carries the clearest decision load in this read. "
            f"The bear then checks {other_text} for confirmation that pressure on {focus} is not being offset elsewhere."
        ),
        "bear_drivers": support,
        "bull_weighting": (
            f"A careful bull also starts with {focus}, because improvement there is the cleanest way for the read to clear "
            f"the market-implied hurdle. The bull treats {other_text} as durability checks rather than separate theses."
        ),
        "bull_drivers": support,
        "watch": [
            {
                "driver_id": focus,
                "observable": f"the next sourced print for {focus}",
                "why": f"it directly tests whether {focus} is moving toward or away from the priced path",
            }
        ],
        "variant_perception": (
            f"What the price believes is mostly a view on {focus}: whether the evidence supports the priced path, "
            f"or whether {focus_label} fades back toward its own trend."
        ),
        "abstained": False,
        "guard_log": [],
        "leaks_caught": 0,
        "model": "deterministic_case_bridge",
        "case_id": case_id_for(pack),
        "repair_reason": reason,
    }
    return case


# ── cache ──────────────────────────────────────────────────────────────────

def fetch(conn, symbol: str, region: str, case_id: str) -> dict | None:
    row = conn.execute(text("SELECT payload, model, created_at, guard_log FROM driver_cases "
                            "WHERE symbol = :s AND region = :r AND case_id = :c"),
                       {"s": symbol.upper(), "r": region, "c": case_id}).fetchone()
    return _row(row, stale=False) if row else None


def fetch_latest(conn, symbol: str, region: str) -> dict | None:
    row = conn.execute(text("SELECT payload, model, created_at, guard_log, case_id FROM driver_cases "
                            "WHERE symbol = :s AND region = :r ORDER BY created_at DESC, id DESC LIMIT 1"),
                       {"s": symbol.upper(), "r": region}).fetchone()
    return _row(row, stale=True) if row else None


def _row(row, *, stale: bool) -> dict:
    payload = row[0]
    if isinstance(payload, str):
        payload = json.loads(payload)
    out = {**payload, "ok": True, "model": row[1], "created_at": str(row[2]), "cached": True, "stale": stale}
    if stale and len(row) > 4:
        out["written_for_case_id"] = row[4]
    return out


def store(conn, symbol: str, region: str, version: int, result: dict) -> bool:
    if not result.get("ok"):
        return False
    payload = {k: v for k, v in result.items() if k not in ("ok", "cached", "stale", "created_at")}
    p = {"s": symbol.upper(), "r": region, "c": result["case_id"], "v": int(version),
         "p": json.dumps(payload, default=str), "m": result.get("model"),
         "g": json.dumps(result.get("guard_log") or [], default=str), "now": datetime.now(timezone.utc).isoformat()}
    try:
        with conn.begin_nested():
            conn.execute(text("DELETE FROM driver_cases WHERE symbol = :s AND region = :r AND case_id = :c"), p)
            conn.execute(text("INSERT INTO driver_cases (symbol, region, case_id, structure_version, payload, model, guard_log, created_at) "
                              "VALUES (:s, :r, :c, :v, :p, :m, :g, :now)"), p)
        conn.commit()
        return True
    except Exception as e:
        log.warning("case.store(%s): %s", symbol, e)
        conn.rollback()
        return False


# ── the seam ───────────────────────────────────────────────────────────────

def case_for_consultation(consultation: dict, *, conn, region: str = "us", allow_generate: bool = False,
                          model: str | None = None) -> dict[str, Any]:
    """The v2 case for this read. Cache hit, else the latest flagged stale,
    else (only when allowed) one generation. Never raises."""
    sym = str(consultation.get("symbol") or "").upper()
    try:
        pack = build_pack(consultation)
        cid = case_id_for(pack)
        version = int((consultation.get("structure") or {}).get("version") or 0)
        hit = fetch(conn, sym, region, cid)
        if hit:
            return {**hit, "case_id": cid}
        if not allow_generate:
            res = deterministic_case(pack, reason="current_read_no_credit_bridge")
            if res.get("ok"):
                store(conn, sym, region, version, res)
                return {**res, "cached": False, "stale": False}
            prev = fetch_latest(conn, sym, region)
            if prev:
                return {**prev, "case_id": cid}
            return {"ok": False, "reason": "not_generated_for_this_read", "case_id": cid}
        res = generate(pack, model=model)
        if res.get("ok"):
            store(conn, sym, region, version, res)
        return res
    except Exception as e:
        log.exception("case_for_consultation(%s): %s", sym, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return {"ok": False, "reason": "error", "error": str(e)[:200]}


def generate_for_symbol(symbol: str, region: str = "us", *, conn=None, model: str | None = None,
                        force: bool = False) -> dict[str, Any]:
    """Build the read, then the case for it. The route and the script."""
    from .consultation import consult
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        c = consult(symbol, region, conn=conn, persist=False)
        if not c.get("ok"):
            return {"ok": False, "reason": c.get("reason") or "no consultation"}
        if force:
            pack = build_pack(c)
            res = generate(pack, model=model)
            if res.get("ok"):
                store(conn, symbol, region, int((c.get("structure") or {}).get("version") or 0), res)
            return res
        return case_for_consultation(c, conn=conn, region=region, allow_generate=True, model=model)
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def render_text(case: dict) -> str:
    """The case as plain text, for a reader or a judge."""
    if not case or not case.get("ok"):
        return ""
    parts = []
    if case.get("story"):
        parts.append(case["story"])
    for f in case.get("fragile") or []:
        parts.append(f"{f['driver_id'].replace('_', ' ')}: {f.get('mechanism') or ''} {f.get('what_the_claims_say') or ''}".strip())
    if case.get("bear_weighting"):
        parts.append("Bear weighting: " + case["bear_weighting"])
    if case.get("bull_weighting"):
        parts.append("Bull weighting: " + case["bull_weighting"])
    for w in case.get("watch") or []:
        parts.append(f"Watch {w['driver_id'].replace('_', ' ')}: {w.get('observable') or ''} {w.get('why') or ''}".strip())
    if case.get("variant_perception"):
        parts.append(case["variant_perception"])
    return "\n\n".join(parts)
