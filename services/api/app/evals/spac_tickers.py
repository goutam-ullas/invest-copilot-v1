# app/evals/spac_tickers.py
"""Resolve a SPAC's SHARE ticker in the price panel from its 424B4 unit ticker.

WHY THIS MODULE EXISTS. The first trust-arb measurement derived the share ticker by stripping a
trailing "U" from the unit ticker. That resolved 333 of 733 candidates and the 45% miss was written
up as a coverage gap to be closed by backfilling prices. It was not a coverage gap. The prices were
already in `sharadar_sep`; the DERIVATION was wrong, in four distinct ways:

  1. `.U` suffix  -- "FST.U" -> "FST." (a trailing dot). Pure string bug; the ticker never existed.
  2. renames      -- "AMHCU" -> the shares trade as "AMPL" after the merger closes.
  3. Sharadar numeric suffixes -- when a ticker is REUSED by a later company Sharadar disambiguates
     as VELO/VELO1, TRON/TRON2. The SPAC is often the SUFFIXED row.
  4. collisions   -- and (3) has a nastier face: "VELO" RESOLVES, so the naive strip reports success
     while silently reading a DIFFERENT COMPANY's prices. ROCC's series starts 4 years before its
     own SPAC IPO. Three such names were in the published sample.

Defect 4 is why this module validates rather than guesses. A candidate is only accepted if its price
history is CONSISTENT WITH THE SPAC'S OWN IPO -- a SPAC's shares cannot have traded long before the
SPAC listed. That single check is what separates a resolver from a string transformation, and it is
the reason ticker reuse cannot silently corrupt the measurement again.

`resolve_share_tickers` is the only entry point callers need.
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

log = logging.getLogger(__name__)

# A SPAC's shares may begin trading slightly before the prospectus date in the panel (the unit lists
# first and the share splits off within weeks), so a small negative gap is normal. Beyond this the
# series belongs to an earlier, unrelated company that once held the ticker.
MAX_DAYS_EARLY = 30

# The share must actually appear within a plausible window AFTER the IPO too -- a series starting
# years later is a subsequent reuse of the ticker, the mirror image of the collision above.
MAX_DAYS_LATE = 400

_SUFFIX = re.compile(r"\b(CORPORATION|CORP|COMPANY|CO|INCORPORATED|INC|LIMITED|LTD|PLC|HOLDINGS?|"
                     r"GROUP|LP|LLC|SA|NV|AG)\b\.?", re.I)


def normalise_name(s: object) -> str:
    """Company name -> comparison key. Drops punctuation and legal-form suffixes."""
    t = re.sub(r"[^A-Z0-9 ]", " ", str(s or "").upper())
    return " ".join(_SUFFIX.sub(" ", t).split())


def base_ticker(unit: object) -> str:
    """Unit ticker -> the bare share root.

    Handles both listing conventions: "ABCDU" (NASDAQ, no separator) and "ABCD.U" / "ABCD-U"
    (NYSE). The dot form is the one the original strip got wrong -- removing only the final
    character left "ABCD.", which matches nothing.
    """
    t = str(unit or "").upper().strip()
    if not t:
        return ""
    for sep in (".U", "-U", "/U", " U"):
        if t.endswith(sep):
            return t[: -len(sep)]
    # Bare trailing U, but never reduce to something too short to be a real ticker.
    if len(t) > 2 and t.endswith("U"):
        return t[:-1]
    return t


def _candidates(unit: str, company: str, by_name: dict, siblings: dict) -> list[str]:
    """Every plausible share ticker for one SPAC, best-guess first.

    Order matters only as a tie-break: each candidate is validated against the IPO date by the
    caller, and a candidate that fails validation is never returned regardless of its rank.
    """
    root = base_ticker(unit)
    out: list[str] = []

    def add(t):
        t = (t or "").upper()
        if t and t not in out:
            out.append(t)

    add(root)
    # Sharadar's reuse-disambiguation siblings: VELO -> VELO1, VELO2 ...
    for s in siblings.get(root, ()):
        add(s)
    # THE UNIT TICKER IS DELIBERATELY NOT A CANDIDATE. A unit is a share PLUS a warrant fraction and
    # therefore trades ABOVE trust by construction -- measuring it would manufacture a premium where
    # the strategy needs a discount. An earlier draft of this function added the unit as a fallback
    # when the share was absent; that resolved ~240 extra names, and the share trading below trust
    # fell from 84% to 58% purely because units were being priced as shares. Falling back to the
    # wrong instrument is worse than not resolving the name at all.
    #
    # Name match -- catches post-merger renames (AMHCU -> AMPL) that no string rule can reach.
    for t in by_name.get(normalise_name(company), ()):
        add(t)
    return out


def resolve_share_tickers(conn, events: list[dict]) -> dict:
    """Map each SPAC event to a VALIDATED share ticker in `sharadar_sep`.

    `events` items need `symbol` (unit ticker), `company`, `ipo_date`.
    Returns {"resolved": {accession_or_symbol: ticker}, "rejected": [...], "stats": {...}}.

    A ticker is accepted only when its first price date sits inside
    [ipo - MAX_DAYS_EARLY, ipo + MAX_DAYS_LATE]. Everything else is rejected WITH A REASON so the
    miss rate can be read rather than assumed.
    """
    from sqlalchemy import bindparam, text

    # --- name index and reuse-sibling index, both from sharadar_tickers
    by_name: dict[str, list[str]] = {}
    siblings: dict[str, list[str]] = {}
    for t, nm in conn.execute(text("SELECT ticker, name FROM sharadar_tickers")).fetchall():
        by_name.setdefault(normalise_name(nm), []).append(str(t).upper())
        m = re.match(r"^([A-Z.\-]+?)(\d+)$", str(t).upper())
        if m:
            siblings.setdefault(m.group(1), []).append(str(t).upper())

    cand_map: dict[str, list[str]] = {}
    for e in events:
        key = str(e.get("symbol") or "")
        cand_map[key] = _candidates(key, e.get("company"), by_name, siblings)

    universe = sorted({t for v in cand_map.values() for t in v})
    if not universe:
        return {"resolved": {}, "rejected": [], "stats": {"events": len(events)}}

    # Postgres-only `= ANY(:t)` degraded SILENTLY to zero coverage once before in this programme.
    # Use an expanding bindparam so this runs on SQLite too and FAILS LOUDLY if it cannot.
    q = text("SELECT ticker, min(date) f, max(date) l FROM sharadar_sep "
             "WHERE ticker IN :t GROUP BY ticker").bindparams(bindparam("t", expanding=True))
    span = {str(r[0]).upper(): (str(r[1])[:10], str(r[2])[:10])
            for r in conn.execute(q, {"t": universe}).fetchall()}

    resolved: dict[str, str] = {}
    rejected: list[dict] = []
    reasons: dict[str, int] = {}
    for e in events:
        unit = str(e.get("symbol") or "")
        ipo_s = str(e.get("ipo_date") or "")[:10]
        try:
            ipo = date.fromisoformat(ipo_s)
        except ValueError:
            reasons["bad_ipo_date"] = reasons.get("bad_ipo_date", 0) + 1
            continue
        lo, hi = ipo - timedelta(days=MAX_DAYS_EARLY), ipo + timedelta(days=MAX_DAYS_LATE)
        why = "no_candidate_in_panel"
        for t in cand_map[unit]:
            sp = span.get(t)
            if not sp:
                continue
            first = date.fromisoformat(sp[0])
            if first < lo:
                why = "ticker_reused_by_earlier_company"
                continue
            if first > hi:
                why = "price_history_starts_too_late"
                continue
            resolved[unit] = t
            break
        if unit not in resolved:
            rejected.append({"symbol": unit, "company": e.get("company"),
                             "ipo_date": ipo_s, "reason": why})
            reasons[why] = reasons.get(why, 0) + 1

    return {"resolved": resolved, "rejected": rejected,
            "stats": {"events": len(events), "resolved": len(resolved),
                      "rejected": len(rejected), "reasons": reasons}}
