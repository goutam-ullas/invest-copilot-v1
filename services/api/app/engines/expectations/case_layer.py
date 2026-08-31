"""L4 — the case. The only LLM surface on the per-symbol read path.

What it emits: the story, the mechanism of each of the three cases, why we
differ from the street and which single assumption drives that, and the named
business drivers with their directions. What it does NOT emit is any figure.
L2 sizes the drivers from measured tornado spans; this layer supplies the
names, the directions and the prose that makes them explicable.

That split is not stylistic. Gate 2.9 asked the model for a point inside the
range across replicates of identical evidence and the answer moved; the seat
did not earn its place. `narrative_sensitivity`'s own history is the same
lesson in miniature — when the agent was asked for magnitudes, five of eight
drivers on the audited MSFT runs carried one identical figure because all came
from a single LARGE x HIGH bucket, and the dollar values tracked the share
price rather than the business. So the model is asked only for what it is good
at, and the arithmetic is taken away from it.

THE GUARD. Every prose field passes the same digit check the narrator uses: a
number may appear only if we supplied it, in a cited claim or in the pack the
engine computed. A field that invents one is dropped — not repaired. The guard
caught a 25% invention rate when first measured, so this is a live constraint
rather than a formality. Fields are dropped INDIVIDUALLY: one bad case
mechanism should not discard a good story, and a call that loses every field is
a failed call.

A driver whose `maps_to` is not a model input is kept and marked, never
discarded and never guessed at. It reaches the reader as "named but not priced"
rather than silently vanishing or acquiring a magnitude it did not earn.

Cached by `card_id` — the digest of the price, the kernel and the cohort — so
it is recomputed exactly when the thing it describes changes and never on a
schedule. Engine pattern: returns a dict, never raises.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

log = logging.getLogger(__name__)

CASE_LAYER_ENABLED = os.getenv(
    "XE_CASE_LAYER_ENABLED", "0").lower() in ("1", "true", "yes")

# The model inputs L2 can actually size a driver through. A name outside this
# set is a real business driver we cannot price, which is a different thing
# from a bad one.
VALID_INPUTS = ("base_growth", "margin_y5", "terminal_growth", "exit_multiple", "wacc")

# A magnitude spelled in words is still a magnitude, and the digit guard is
# blind to it. Found live on the first run: AVGO's story said the price implied
# "growth nearly double what the company has historically compounded" — the
# engine's own figure for that ratio is 1.48x, so the sentence was both
# authored AND wrong.
#
# Deliberately narrow. It matches a multiplier ONLY where it is comparing to
# something ("double WHAT the company", "twice ITS historic"), because that is
# a restatement of a ratio we publish. "Doubling down", "double-digit design
# wins" and "half the industry" are ordinary English and pass.
_WORD_MAGNITUDE = re.compile(
    r"\b(double|twice|triple|quadruple|half|two-thirds|a third)\b"
    r"(?:\s+\w+){0,3}?\s+"
    r"(what|that\s+of|its\s+own|the\s+company|their\s+own|history|historic\w*)",
    re.I)


def word_magnitude(text: str) -> str | None:
    """The phrase, if the prose compares to one of our figures in words."""
    m = _WORD_MAGNITUDE.search(text or "")
    return m.group(0) if m else None


_PROSE_FIELDS = ("story", "street_where_we_differ", "street_driving_assumption",
                 "bear_mechanism", "base_mechanism", "bull_mechanism")


def _model() -> str:
    return os.getenv("XE_CASE_LAYER_MODEL", "claude-sonnet-4-6")


_CONTRACT = """You write the business case for a company an engine has already valued.

You are given what the price requires of the business, how that compares with
the company's own record and with its reference class, the valuation methods and
what the street expects. Every number you need is already computed and will be
printed beside your words.

Write four things.

1. THE STORY. What this business is and what the argument about it actually is.
   Not a summary of the numbers -- the disagreement underneath them.

2. THE THREE CASES. For bear, base and bull: the MECHANISM. What would have to
   happen in the business, concretely -- a contract renewal, a mix shift, a
   capacity constraint, a customer bringing work in-house. Not "growth slows".

3. THE STREET. Where our reading differs from the consensus, and the ONE
   assumption that drives that difference. If we do not differ, say so.

4. THE DRIVERS. The business drivers that move this company's value. For each:
   a short name, whether it is favourable or adverse, the mechanism, and which
   model input it acts through -- one of base_growth, margin_y5,
   terminal_growth, exit_multiple, wacc. If a driver acts through none of them,
   still name it and leave maps_to empty; it will be shown as unpriced.

HARD RULES
  * State NO figure of your own. No growth rates, no margins, no prices, no
    percentages, no multiples, no dollar amounts. Not even ones you can infer
    from what you were shown. The engine prints every number; your job is why.
  * Give no magnitude for a driver -- not a percentage, not a band, not "about
    a fifth". The engine measures each one.
  * Do not say whether the stock is cheap, expensive, a buy, a sell, or whether
    you agree with the price. The reader forms that view.
  * Specific beats comprehensive. Two or three sentences per field."""

_SCHEMA = {
    "story": ("2-3 sentences: what this business is and what the real argument "
              "about it is. No figures."),
    "bear_mechanism": "2-3 sentences: what would concretely have to go wrong. No figures.",
    "base_mechanism": "2-3 sentences: what the unremarkable path looks like. No figures.",
    "bull_mechanism": "2-3 sentences: what would concretely have to go right. No figures.",
    "street_where_we_differ": ("2-3 sentences on where our reading departs from "
                               "consensus, or that it does not. No figures."),
    "street_driving_assumption": ("the ONE assumption that drives the difference, "
                                  "in a phrase. No figures."),
    "drivers": ("list of objects: {name, direction ('up' favourable / 'down' "
                "adverse), mechanism, maps_to (one of base_growth, margin_y5, "
                "terminal_growth, exit_multiple, wacc, or empty), "
                "probability_band ('low'/'medium'/'high')}. NO magnitudes."),
    "abstained": "true if the evidence does not support a case at all",
}


def _clean_driver(d: Any) -> dict | None:
    """One driver, with its magnitude stripped if it tried to supply one."""
    if not isinstance(d, dict) or not str(d.get("name") or "").strip():
        return None
    maps_to = str(d.get("maps_to") or "").strip().lower()
    direction = str(d.get("direction") or "").strip().lower()
    if direction not in ("up", "down"):
        # A driver with no direction cannot be assigned to bull or bear, so it
        # cannot be composed. Keep the name, mark it unusable.
        direction = ""
    band = str(d.get("probability_band") or "").strip().lower()
    return {
        "name": str(d["name"]).strip(),
        "direction": direction or None,
        "mechanism": str(d.get("mechanism") or "").strip() or None,
        # Anything outside the set is not silently coerced or inferred here:
        # `attach_measured_impact` has its own inference and applying two is
        # how a driver ends up attributed to an input nobody chose.
        "maps_to": maps_to if maps_to in VALID_INPUTS else None,
        "unpriceable_reason": (None if maps_to in VALID_INPUTS
                               else "does not act through a model input"),
        "probability_band": band if band in ("low", "medium", "high") else None,
        # Whatever the model wrote as a size is discarded HERE rather than
        # trusted downstream. The composer reads `impact.move_pct`, so a
        # magnitude that survived this far would be composed as if measured.
        "authored_magnitude_discarded": bool(
            d.get("impact") or d.get("move_pct") or d.get("magnitude")),
    }


def generate(pack: dict, claims: list[dict] | None = None, *,
             model: str | None = None) -> dict:
    """One completion. Never raises.

    `pack` is whatever the engine already computed and is willing to have
    restated — it defines the allowed digits, so anything absent from it is a
    figure the model would be authoring.
    """
    if not CASE_LAYER_ENABLED:
        return {"ok": False, "reason": "feature_disabled"}
    if not isinstance(pack, dict) or not pack:
        return {"ok": False, "reason": "no_pack"}
    try:
        from .expectations_narrator import validate, strip_claim_ids
        from ...integrations.openai_llm import _call_claude

        rel = list(claims or [])
        raw = _call_claude(_CONTRACT, _pack_text(pack), _SCHEMA, model or _model())
        if not isinstance(raw, dict):
            return {"ok": False, "reason": "no_structured_output"}

        cited = [str(c.get("claim_id")) for c in rel if c.get("claim_id")]
        out: dict[str, Any] = {}
        dropped: dict[str, str] = {}
        for f in _PROSE_FIELDS:
            txt = strip_claim_ids(str(raw.get(f) or "").strip(), rel)
            if not txt:
                continue
            good, why = validate(txt, rel, cited, pack)
            wm = word_magnitude(txt) if good else None
            if wm:
                good, why = False, f"word magnitude {wm!r}"
            if good:
                out[f] = txt
            else:
                # Individually. One invented figure in the bear mechanism is
                # not a reason to throw away a clean story.
                dropped[f] = why or "rejected"

        drivers = [x for x in (_clean_driver(d) for d in (raw.get("drivers") or []))
                   if x]
        priceable = [d for d in drivers if d["maps_to"] and d["direction"]]

        if not out and not drivers:
            return {"ok": False, "reason": "everything_rejected",
                    "dropped": dropped}

        return {
            "ok": True,
            **out,
            "drivers": drivers,
            "n_priceable_drivers": len(priceable),
            "dropped_fields": dropped or None,
            "model": model or _model(),
            "abstained": bool(raw.get("abstained")) and not out,
        }
    except Exception as e:
        log.warning("case_layer.generate failed: %s", e)
        return {"ok": False, "reason": "error", "error": str(e)}


def _pack_text(pack: dict) -> str:
    """What the model sees. Compact JSON plus the instruction — the pack is the
    allowed-digit set, so it is shown verbatim rather than paraphrased."""
    return (json.dumps(pack, default=str, sort_keys=True)[:12000]
            + "\n\nWrite the case. Return ONLY the structured fields.")


# ---------------------------------------------------------------------------
# Cache — keyed by the card, so it expires when the thing it describes changes
# ---------------------------------------------------------------------------

def fetch_cached(symbol: str, card_id: str, region: str = "us",
                 conn: Any = None) -> dict | None:
    """The stored case for exactly this card, or None. Never raises."""
    if not card_id:
        return None
    from sqlalchemy import text as _t
    own = False
    try:
        if conn is None:
            from ...db import get_engine
            conn = get_engine().connect(); own = True
        row = conn.execute(_t(
            "SELECT payload, model, created_at FROM expectations_case_layer "
            "WHERE symbol = :s AND region = :r AND card_id = :c LIMIT 1"
        ), {"s": symbol.upper(), "r": region, "c": card_id}).fetchone()
        if not row:
            return None
        payload = row[0]
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            return None
        return {**payload, "ok": True, "model": row[1],
                "created_at": str(row[2]), "cached": True}
    except Exception as e:
        log.debug("case_layer.fetch_cached(%s) miss: %s", symbol, e)
        return None
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def fetch_latest(symbol: str, region: str = "us",
                 conn: Any = None) -> dict | None:
    """The most recent case for this symbol, whatever card it was written for.

    Used only when the current card has no case. It carries `_card_id` and
    `created_at` so the caller can say how old the prose is instead of
    presenting it as current.
    """
    from sqlalchemy import text as _t
    own = False
    try:
        if conn is None:
            from ...db import get_engine
            conn = get_engine().connect(); own = True
        row = conn.execute(_t(
            "SELECT payload, model, created_at, card_id FROM expectations_case_layer "
            "WHERE symbol = :s AND region = :r ORDER BY created_at DESC LIMIT 1"
        ), {"s": symbol.upper(), "r": region}).fetchone()
        if not row:
            return None
        payload = row[0]
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            return None
        return {**payload, "ok": True, "model": row[1],
                "created_at": str(row[2]), "_card_id": row[3], "cached": True}
    except Exception as e:
        log.debug("case_layer.fetch_latest(%s) miss: %s", symbol, e)
        return None
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def store(symbol: str, card_id: str, kernel_id: str | None, result: dict,
          region: str = "us", conn: Any = None) -> bool:
    """Persist a case against its card. Idempotent. Never raises."""
    if not result.get("ok") or not card_id:
        return False
    from sqlalchemy import text as _t
    own = False
    try:
        if conn is None:
            from ...db import get_engine
            conn = get_engine().connect(); own = True
        is_sqlite = conn.engine.dialect.name == "sqlite"
        conflict = ("ON CONFLICT (symbol, region, card_id) DO NOTHING"
                    if not is_sqlite else "ON CONFLICT DO NOTHING")
        payload = {k: v for k, v in result.items()
                   if k not in ("ok", "cached", "created_at")}
        conn.execute(_t(f"""
            INSERT INTO expectations_case_layer
              (symbol, region, card_id, kernel_id, payload, model)
            VALUES (:s, :r, :c, :k, :p, :m)
            {conflict}
        """), {"s": symbol.upper(), "r": region, "c": card_id, "k": kernel_id,
               "p": json.dumps(payload, default=str),
               "m": result.get("model")})
        conn.commit()
        return True
    except Exception as e:
        log.warning("case_layer.store(%s) failed: %s", symbol, e)
        return False
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Orchestration — build the pack, serve the cache, spend only on a miss
# ---------------------------------------------------------------------------

def build_pack(symbol: str, region: str = "us", *, conn: Any = None) -> dict:
    """What the model is shown: L1's required path and frames, L2's prices.

    This doubles as the ALLOWED-DIGIT set, which is why it is assembled here
    rather than passed in piecemeal. A figure the model needs and the pack does
    not carry is one it would have to author, and the guard would then drop the
    field — so an omission here shows up as a rejection, not as an invention.
    """
    from .expectations_card import build_card
    from .feasibility import assess as _assess, own_history as _own_history
    from ..valuation_layer import price_symbol

    sym = symbol.strip().upper()
    card = build_card(sym, region=region, conn=conn) or {}
    pp = card.get("prior_point") or {}
    pack: dict[str, Any] = {
        "symbol": sym,
        "card_id": card.get("card_id"),
        "kernel_id": card.get("kernel_id"),
        "invertible": bool(card.get("invertible")),
    }
    if card.get("invertible"):
        pack["what_the_price_requires"] = {
            "revenue_cagr_5y": pp.get("implied_5y_cagr"),
            "terminal_margin": pp.get("mstar"),
            "range": (card.get("frontier") or {}).get("cagr_range"),
        }
        fe = _assess(card, conn=conn, cohort=card.get("cohort"))
        if fe.get("ok"):
            pack["vs_cohort"] = {
                "binding_leg": fe.get("binding_leg"),
                "binding_percentile": fe.get("binding_percentile"),
                "verdict": fe.get("verdict"),
            }
        oh = _own_history(sym, conn, pp.get("implied_5y_cagr"), pp.get("mstar"))
        if oh:
            pack["vs_own_record"] = oh

    # `use_case_layer=False` or this recurses: L2 reads L4's drivers, and this
    # builds L4's input out of L2. The first live run spent 327 seconds per
    # symbol grinding to the recursion limit, and the RecursionError was caught
    # by the layers' own broad excepts — so it presented as a slow call that
    # worked, not as a crash.
    val = price_symbol(sym, region=region, conn=conn, use_case_layer=False)
    if val.get("ok"):
        pack["valuation"] = {
            "spot": val.get("spot"),
            "methods": [{k: m.get(k) for k in ("family", "label", "by_scenario")}
                        for m in (val.get("methods") or [])],
            "street": val.get("comparison"),
            "our_baseline": (val.get("baseline") or {}).get("price"),
            "what_moves_the_model": [
                {"assumption": r.get("assumption"), "span_pct": r.get("span_pct")}
                for r in (val.get("sensitivity_rows") or [])
            ],
        }
    return pack


def case_for_symbol(symbol: str, region: str = "us", *, conn: Any = None,
                    allow_generate: bool = False,
                    model: str | None = None,
                    card_id: str | None = None) -> dict:
    """The case for this symbol's current card.

    `allow_generate` defaults False so a page load can never spend. A read
    serves the cache or an honest absence; generation is an explicit act
    (the batch script, or an event that moved the card).

    `card_id` lets a caller that already built the card pass it in. The overlay
    was building the same card three times per Brief, about four seconds of
    repeated work on the page's primary request.

    WHEN THE CARD HAS MOVED. `card_id` digests the price, so an ordinary tick
    expires the case: AAPL's moved within two hours of generation. Refusing
    then is correct for NUMBERS and wrong for PROSE — the numbers are never
    served from here, L2 recomputes them on every request, and a mechanism
    ("hyperscalers bring inference in-house") does not stop being true because
    the stock moved one percent. So the most recent case is served with
    `card_moved` set and its age attached, and the surface decides. Serving it
    unflagged, or serving nothing, are the two ways to be wrong.
    """
    try:
        # A READ needs only the card_id, and the card is cheap. Building the
        # whole pack for it also builds the valuation — about two seconds of
        # DCF work — on every page load that just wants cached prose.
        pack = None
        if allow_generate:
            pack = build_pack(symbol, region=region, conn=conn)
            card_id = pack.get("card_id")
        elif not card_id:
            from .expectations_card import build_card
            card_id = (build_card(symbol.strip().upper(), region=region,
                                  conn=conn) or {}).get("card_id")
        if not card_id:
            return {"ok": False, "reason": "no_card"}

        hit = fetch_cached(symbol, card_id, region=region, conn=conn)
        if hit:
            return {**hit, "card_id": card_id, "card_moved": False}
        if not allow_generate:
            prev = fetch_latest(symbol, region=region, conn=conn)
            if prev:
                return {**prev, "card_id": card_id, "card_moved": True,
                        "written_for_card_id": prev.get("_card_id")}
            return {"ok": False, "reason": "not_generated_for_this_card",
                    "card_id": card_id}

        # Claims widen the allowed-digit set, so a missing import here shows
        # up as prose being rejected for citing figures we do in fact hold.
        # `expectations_card` re-exports nothing; the function lives here.
        # Claims widen the allowed-digit set, so losing them shows up as prose
        # being rejected for citing figures we do in fact hold.
        #
        # `fetch_claims` takes NO connection. Passing one raises a TypeError
        # that this except swallows, leaving `claims` empty and the layer
        # quietly stricter than intended — the identical mistake once emptied
        # the expectations card for every symbol.
        from .claim_typer import fetch_claims
        try:
            claims = fetch_claims(symbol.strip().upper(), region) or []
        except Exception as _ce:
            log.debug("case_for_symbol(%s): no claims (%s)", symbol, _ce)
            claims = []

        res = generate(pack or {}, claims, model=model)
        if res.get("ok"):
            store(symbol, card_id, pack.get("kernel_id"), res,
                  region=region, conn=conn)
        return {**res, "card_id": card_id}
    except Exception as e:
        log.warning("case_for_symbol(%s) failed: %s", symbol, e)
        return {"ok": False, "reason": "error", "error": str(e)}


# ---------------------------------------------------------------------------
# Questions worth tapping
# ---------------------------------------------------------------------------

def suggested_questions(case: dict | None, limit: int = 3) -> list[str]:
    """Specific questions built from the drivers this case named.

    "Learn more" is not an affordance — if we cannot name the question we have
    not understood the symbol well enough to have interrupted anyone about it.
    A driver the model already named and gave a mechanism to is exactly the
    material a real question is made of.

    Priceable drivers first: a question about something the engine can size is
    one we can answer with a number rather than an opinion.
    """
    if not isinstance(case, dict) or not case.get("ok"):
        return []
    out: list[str] = []
    drivers = [d for d in (case.get("drivers") or []) if isinstance(d, dict) and d.get("name")]
    drivers.sort(key=lambda d: (0 if d.get("maps_to") else 1))
    for d in drivers:
        name = str(d["name"]).strip()
        if not name:
            continue
        adverse = str(d.get("direction") or "").lower() == "down"
        out.append(f"How much of the case rests on {name.lower()}?" if not adverse
                   else f"What happens if {name.lower()} plays out?")
        if len(out) >= limit:
            break
    if len(out) < limit and case.get("street_driving_assumption"):
        out.append(f"Why do we differ from the street on "
                   f"{str(case['street_driving_assumption']).lower()}?")
    return out[:limit]
