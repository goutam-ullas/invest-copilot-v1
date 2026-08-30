# app/engines/expectations/expectations_narrator.py
"""Why the required path is or is not plausible — in words, with no new numbers.

The measurements this session drew a clean line through what a language model can
and cannot do here.

  CANNOT: supply a calibrated level. Asked for magnitudes it had no feedback on,
  it reversed sign on all four drivers for AVGO across replicates of identical
  evidence (2.7), and asked only for direction it still failed all three
  stability bars (2.9). The judgement layer does not ship.

  CAN: say which mechanism matters and why, citing evidence. `narrative_
  sensitivity` gets 40/40 agent-supplied driver mappings, and the 2.9 smoke call
  produced "custom ASIC co-development across multi-generational refresh cycles,
  sticky VMware estate" -- specific, business-level, and cited.

So this narrates and never computes. It reads the same price-blind pack the seat
read, and it returns prose that sits BESIDE the deterministic numbers rather than
producing any.

THE ONE HARD RULE: a digit may appear in the narration only if we supplied it --
in a claim the narration cites, or in the pack the engine computed. Not "numbers
are discouraged" -- mechanically checked, and prose that breaks it is dropped
rather than published.

MEASURED, 2026-08-29: across 12 invertible symbols, THREE (NVDA, XOM, UNH)
authored a figure anyway -- '43', '42', '1574' -- none of which appears as a
token in the pack or in any relevant claim, cited or not. A 25% invention rate
against an instruction that says, in the contract text, not to. The boundary
cannot be achieved by asking; it holds because a deterministic validator drops
the prose. That rule exists
because the failure it prevents has already happened twice in this codebase: the
agent invented `magnitude_dollar` until five of eight drivers carried the same
figure tracking the share price, and the narrative composer opened a thesis on
"+46.0% upside" that was a scenario probability. A narrator that cannot author a
number cannot do either.

Engine contract: returns {"ok": bool, ...}; never raises.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

log = logging.getLogger(__name__)

NARRATOR_ENABLED = os.getenv(
    "XE_EXPECTATIONS_NARRATOR_ENABLED", "0").lower() in ("1", "true", "yes")

# Digit runs, with separators, so "29.4" and "1,200" are single tokens.
# Must END on a digit. The greedy `\d[\d,.]*` swallowed trailing
# punctuation -- "revenue of 221, margin 45.2," tokenised to ["221,",
# "45.2,"] -- and a token carrying a comma can never match a clean one in
# the allowed set, so a correctly CITED figure was rejected for standing
# before a comma. It only ever half-worked because the allowed set is
# built with the same regex over JSON, which also has trailing commas, so
# the two sides coincided by luck rather than by construction.
_NUM = re.compile(r"\d[\d,.]*\d|\d")

# Ordinals and small words that read as numbers but carry no quantity.
_BENIGN = {"1", "2", "3", "4", "5", "10"}


def _model() -> str:
    return os.getenv("XE_EXPECTATIONS_NARRATOR_MODEL", "claude-sonnet-4-6")


_CONTRACT = """You explain whether a required business trajectory is plausible.

You are shown the revenue and margin path a company must deliver and how it
compares with what its reference class has historically produced. You are NOT
shown a share price, market capitalisation, discount rate or valuation figure.

Your job is the WHY, in business terms. What would have to go right for this
path? What specifically makes this company different from its reference class,
for better or worse? Name the mechanism -- a contract structure, a customer
concentration, a mix shift, a capacity constraint -- not a direction and not a
number.

HARD RULES
  * Do NOT state any figure that is not already in a claim you cite. No growth
    rates, no margins, no revenue, no prices, no percentages of your own. The
    numbers are published beside your text; your text explains them.
  * Do NOT say whether the stock is cheap, expensive, a buy or a sell, and do
    not say whether you agree with the path. The reader forms that view.
  * Cite the claim_ids you rely on.
  * Two or three sentences. Specific beats comprehensive."""

_SCHEMA = {
    "why": ("2-3 sentences on what would have to be true for this trajectory, "
            "and what about THIS business makes it more or less attainable than "
            "its reference class. Mechanisms, not directions. No figure that is "
            "not in a cited claim. No view on the price."),
    "cited_claim_ids": "the claim_id strings your explanation rests on",
    "abstained": "true if the evidence does not support any explanation",
}


def _as_id_list(v: Any) -> list[str]:
    """Citations arrive as a list OR as one delimited string.

    The schema hint is a description, not a type contract -- `_schema_hint_to_tool`
    does not enforce shape -- so a field documented as "the claim_id strings"
    came back as "id1, id2, id3". Iterating that yields single CHARACTERS, none
    of which match a claim_id, and the narration was discarded as uncited while
    the model had cited seven claims correctly. Normalise instead of trusting.
    """
    if isinstance(v, str):
        return [t for t in re.split(r"[,\s]+", v) if t]
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            out.extend(_as_id_list(x) if isinstance(x, str) else [])
        return out
    return []


def _variants(tok: str) -> set[str]:
    t = tok.strip(".,")
    out = {t, t.replace(",", "")}
    if "." in t:
        out.add(t.rstrip("0").rstrip("."))          # 29.40 -> 29.4
        out.add(t.split(".")[0])                     # 29.4  -> 29
    return {x for x in out if x}


def _allowed_digits(claims: list[dict], cited: list[str],
                    pack: dict | None = None) -> set[str]:
    """Numbers the narration may restate: those in the claims it cited, plus
    those the ENGINE already published in the pack.

    Both are ours. The rule exists to stop the model AUTHORING a figure, not to
    stop it referring to one we computed -- and the first live run rejected
    perfectly good prose for saying "p95", which is the percentile sitting in
    the pack directly above the text. Restating our own number is the point;
    inventing one is the failure.
    """
    ok = set(_BENIGN)
    by = {c.get("claim_id"): c for c in claims}
    for cid in cited:
        c = by.get(cid)
        if not c:
            continue
        for m in _NUM.findall(str(c.get("claim_text") or "")):
            ok |= _variants(m)
    if pack:
        import json as _json
        for m in _NUM.findall(_json.dumps(pack, default=str)):
            ok |= _variants(m)
            # percentiles render as 0.95 in the pack and read as "p95" in prose
            try:
                f = float(m.replace(",", ""))
            except ValueError:
                continue
            # percentiles render as 0.95 in the pack and read as "p95" in prose
            if 0.0 < f < 1.0:
                ok.add(str(int(round(f * 100))))
                ok.add(f"{f * 100:.1f}")
            # the pack carries revenue in raw dollars (93100000000.0) while
            # prose says "$93.1bn". Rejecting that discards a TRUE restatement
            # of our own figure, which is a false positive the guard was never
            # meant to produce -- it exists to stop AUTHORING, not quoting.
            if f >= 1e6:
                for div in (1e6, 1e9, 1e12):
                    q = f / div
                    if 0.1 <= q < 10000:
                        ok.add(f"{q:.1f}")
                        ok.add(f"{q:.2f}")
                        ok.add(str(int(round(q))))
    return ok


def strip_claim_ids(prose: str, claims: list[dict]) -> str:
    """Remove claim_ids the model wrote inline.

    They are hex strings, so their leading digits look like figures: KO's
    narration was rejected for an "uncited figure '0206409'", which was the
    front of a claim_id. Matching the ACTUAL ids rather than guessing at a
    pattern keeps this exact. They are stripped from the published text too --
    a reference id mid-sentence is noise to a reader, and the citation list is
    carried separately.
    """
    out = prose
    for c in claims:
        cid = str(c.get("claim_id") or "")
        if len(cid) >= 8:
            out = out.replace(f"[{cid}]", "").replace(cid, "")
    # Removing the id leaves its wrapper behind — "(claim )", "(claims, )",
    # "[]" — which reads worse than the id did. Clear the husk too.
    out = re.sub(r"\(\s*claims?\s*[,;]?\s*\)", "", out, flags=re.I)
    out = re.sub(r"\[\s*[,;]?\s*\]", "", out)
    out = re.sub(r"\s+([,.;])", r"\1", out)
    out = re.sub(r"\s{2,}", " ", out)
    return out.strip()


def validate(prose: str, claims: list[dict], cited: list[str],
             pack: dict | None = None) -> tuple[bool, str | None]:
    """A digit may appear only if we supplied it — in a cited claim, or in the
    pack the engine computed. Deterministic; the model cannot author one."""
    if not prose or not prose.strip():
        return False, "empty"
    prose = strip_claim_ids(prose, claims)
    allowed = _allowed_digits(claims, cited, pack)
    for tok in _NUM.findall(prose):
        t = tok.strip(".,")
        if t in allowed or t.rstrip("0").rstrip(".") in allowed:
            continue
        return False, f"uncited figure {tok!r}"
    return True, None


def narrate(pack: dict, claims: list[dict], *, model: str | None = None) -> dict:
    """One completion over the price-blind pack. Never raises."""
    if not NARRATOR_ENABLED:
        return {"ok": False, "reason": "feature_disabled"}
    if not pack or not pack.get("required_path"):
        return {"ok": False, "reason": "no_path"}
    try:
        from .assertion_sizing import relevant_claims
        from .inversion_seat import _pack_text
        from ...integrations.openai_llm import _call_claude

        rel = relevant_claims(claims)
        if not rel:
            return {"ok": False, "reason": "no_relevant_claims"}

        raw = _call_claude(_CONTRACT, _pack_text(pack, rel)
                           + "\n\nExplain the trajectory. Return ONLY the "
                             "structured fields.", _SCHEMA, model or _model())
        if not isinstance(raw, dict):
            return {"ok": False, "reason": "no_structured_output"}
        prose = strip_claim_ids(str(raw.get("why") or "").strip(), claims)
        # A response with real prose has not abstained, whatever it ticked. Seen
        # on the first live call: a full, correct mechanism analysis returned
        # alongside abstained=true, which would have thrown the whole thing away.
        # The seat had the identical contradiction, so the `abstained` field
        # itself is the invitation -- content decides, the flag is advisory.
        if raw.get("abstained") and not prose:
            return {"ok": False, "reason": "abstained"}
        ids = {x.get("claim_id") for x in rel}
        cited = [c for c in _as_id_list(raw.get("cited_claim_ids")) if c in ids]
        if not cited:
            return {"ok": False, "reason": "no_valid_citation"}

        good, why = validate(prose, rel, cited, pack)
        if not good:
            # Dropped, not repaired. A narration that invented a figure has
            # already demonstrated it will, and the numbers it would sit beside
            # are the ones the engine computed.
            log.warning("expectations narrator dropped: %s", why)
            return {"ok": False, "reason": f"rejected:{why}"}

        return {"ok": True, "why": prose, "cited_claim_ids": cited,
                "model": model or _model(),
                "n_relevant_claims": len(rel)}
    except Exception as e:
        log.warning("expectations narrate failed: %s", e)
        return {"ok": False, "reason": "error", "error": str(e)}


# ---------------------------------------------------------------------------
# Cache — keyed by the card, so it expires when the thing it explains changes
# ---------------------------------------------------------------------------

def fetch_cached(symbol: str, card_id: str, region: str = "us",
                 conn: Any = None) -> dict | None:
    """The stored narration for exactly this card, or None. Never raises."""
    if not card_id:
        return None
    from sqlalchemy import text as _t
    own = False
    try:
        if conn is None:
            from ...db import get_engine
            conn = get_engine().connect(); own = True
        row = conn.execute(_t(
            "SELECT why, cited_claim_ids, model, created_at "
            "FROM expectations_narration "
            "WHERE symbol = :s AND region = :r AND card_id = :c LIMIT 1"
        ), {"s": symbol.upper(), "r": region, "c": card_id}).fetchone()
        if not row:
            return None
        cids = row[1]
        if isinstance(cids, str):
            import json as _j
            try:
                cids = _j.loads(cids)
            except Exception:
                cids = []
        return {"ok": True, "why": row[0], "cited_claim_ids": cids or [],
                "model": row[2], "created_at": str(row[3]), "cached": True}
    except Exception as e:
        log.debug("fetch_cached(%s) miss: %s", symbol, e)
        return None
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def store(symbol: str, card_id: str, kernel_id: str | None, result: dict,
          region: str = "us", conn: Any = None) -> bool:
    """Persist a narration against its card. Idempotent. Never raises."""
    if not result.get("ok") or not card_id:
        return False
    from sqlalchemy import text as _t
    import json as _j
    own = False
    try:
        if conn is None:
            from ...db import get_engine
            conn = get_engine().connect(); own = True
        is_sqlite = conn.engine.dialect.name == "sqlite"
        conflict = ("ON CONFLICT (symbol, region, card_id) DO NOTHING"
                    if not is_sqlite else "ON CONFLICT DO NOTHING")
        conn.execute(_t(f"""
            INSERT INTO expectations_narration
              (symbol, region, card_id, kernel_id, why, cited_claim_ids, model)
            VALUES (:s, :r, :c, :k, :w, :ids, :m)
            {conflict}
        """), {"s": symbol.upper(), "r": region, "c": card_id, "k": kernel_id,
               "w": result["why"],
               "ids": _j.dumps(result.get("cited_claim_ids") or []),
               "m": result.get("model")})
        conn.commit()
        return True
    except Exception as e:
        log.warning("store narration(%s) failed: %s", symbol, e)
        return False
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
