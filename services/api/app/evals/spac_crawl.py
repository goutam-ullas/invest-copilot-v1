# app/evals/spac_crawl.py
"""SPAC trust-arb: the EventSpec for 424B4 IPO prospectuses. Second caller of the 4A engine.

THE ONE PHASE-4 MECHANISM THE SCOUT DID NOT REFUTE. The small-cap merger scout showed that
capacity-constrained situations are not systematically underpriced — small deals earn the widest
spread and break so much more that the Sharpe ordering inverts (S250 0.239 < FULL 0.404 < LARGE
0.504). Merger arb's downside is a PROBABILISTIC deal break, so "smaller ⇒ riskier" holds there.

A SPAC's downside is CONTRACTUAL: cash sits in a trust and a holder may redeem at trust value per
share at the deal vote or an extension. That floor does not care how small the SPAC is. So this is a
genuinely different test rather than a repeat, and — per `plan-event-quadrant-v2.md` — the last one
standing before the programme kill fires.

`trust_per_share` is the load-bearing field. If it is wrong, the strategy is measuring a floor that
does not exist, which is worse than measuring nothing. Hence the validation protocol below.

COST. Narrow by design: 424B4 only. At the engine's measured $0.0037/filing that is ~$15 for ~4,000
filings, and the 8,000-char window cap is what makes a 300-page prospectus affordable at all.

    from .spac_crawl import SPEC, validate
    validate(n=20)          # ~7 cents — inspect extractions BEFORE the full crawl
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

WANT_FORMS = {"424B4"}

# Centres for the bounded extraction window. A SPAC prospectus states the trust amount within a few
# hundred characters of these phrases, and the cover page carries the unit price. Ordered by how
# reliably each one sits next to the number we actually need.
# The window must reach BOTH load-bearing fields. `under the symbol` is listed FIRST because the
# ticker is what joins this table to prices, and without it the strategy cannot be measured at all.
#
# Measured, and the reason this list changed: with trust-account phrases alone the extractor returned
# a ticker for 1 filing in 30. The symbol is stated in every prospectus -- GCACU at char 7,604, VENAU
# at 14,624, TCACU at 8,284 -- all far past the 3,500-char cover slice, and the word "symbol" never
# appeared in the assembled window. The extraction was not failing; it was never shown the field.
# SECOND MEASURED CHANGE, from the 2024-2026 holdout crawl. ~6% of filings were rejected as
# `no_trust_value` -- a tenfold rise on the 0.4% of 2019-2023, so systematic rather than noise.
# The cause was the SAME failure as the ticker fix above: not a model failure, a WINDOW failure.
# The windows were 2.6-4.1k chars against an 8k budget -- not a budget problem -- and "$10.00 per
# unit" was present in the document but OUTSIDE the window. The generic "trust account" centre
# matched redemption boilerplate ("the aggregate amount then on deposit in our trust account")
# hundreds of characters from any number, while post-2023 prospectuses state the floor as
# "pro rata redemption price to be approximately $10.00 per public share" at ~160-390k chars.
#
# This matters beyond recall: the rejects skewed to Cayman-domiciled SPACs ("ordinary shares"),
# so the filter was dropping a SUBGROUP rather than a random sample.
KEYWORDS = (
    "under the symbol",
    "per share held in the trust account",
    "will be deposited into the trust account",
    "redemption price to be approximately",   # post-2023: states the floor outright
    "per public share",                       # post-2023 phrasing of the same figure
    "will be placed in a",                    # "...($10.00 per unit in either case), will be placed"
    "will be placed into a",
    "has an offering price of",               # cover page
    "trust account",
    "$10.00 per unit",
    "per unit",
)

SCHEMA = {
    "is_spac_ipo": "true if this is the IPO prospectus of a blank-check / special purpose acquisition "
                   "company (SPAC) raising money into a trust account; false for any other offering",
    "company_name": "the SPAC's legal name",
    "ticker": "the exchange trading symbol, as stated in phrases like 'under the symbol \"XYZU\"'. "
              "Return the bare symbol only (e.g. XYZU), no quotes. Null if not stated",
    "unit_price": "the IPO price per unit as a plain number, usually 10.0; null if not stated",
    "trust_per_share": "the amount PER SHARE deposited into the trust account, as a plain number "
                       "(e.g. 10.00 or 10.20). This is the redemption floor. Null if not stated",
    "units_offered": "the number of units offered as a plain number (e.g. 20000000); null if not stated",
    "deadline_months": "the number of MONTHS the SPAC has to complete an initial business combination "
                       "before it must redeem (commonly 18, 21 or 24); null if not stated",
}

SYSTEM_PROMPT = (
    "You extract terms from SPAC (blank-check company) IPO prospectuses. The single most important "
    "field is the amount PER SHARE deposited into the trust account — the redemption floor — which is "
    "usually stated as a dollar figure per unit or per share, commonly between 10.00 and 10.50. "
    "Report it as a plain number. Do NOT report the total trust size; report the PER-SHARE amount. "
    "If the filing is not a blank-check/SPAC IPO, set is_spac_ipo false and leave the rest null."
)

# A trust floor outside this band is not a SPAC trust value — it is the model reading the wrong
# number (a total, a warrant strike, a share count). Rejected rather than stored, because a wrong
# floor is worse than a missing one: it would silently define a downside that does not exist.
TRUST_MIN, TRUST_MAX = 8.0, 12.0

# SPACs are named with near-perfect regularity, and 424B4 is the form for EVERY prospectus rather
# than blank-check IPOs specifically. Measured over 2021: 1,360 424B4 filings, of which 450 match
# this pattern — so the filter avoids 910 model calls in that year alone while the matches
# ("Growth Capital Acquisition Corp", "Venus Acquisition Corp") are unmistakably SPACs and the
# non-matches ("Option Care Health", "Energy Transfer LP") unmistakably are not.
#
# It is a RECALL/COST trade and it is deliberately loose: a SPAC named without "Acquisition" is
# missed. That is acceptable for a scout deciding whether the mechanism exists at all; it would need
# revisiting before any book claimed complete coverage.
_SPAC_NAME = re.compile(
    r"\b(ACQUISITION|ACQUISITIONS)\b.*\b(CORP|CORPORATION|CO|COMPANY|INC|LTD|LIMITED|HOLDINGS)\b"
    r"|\bBLANK CHECK\b", re.I)


def _name_looks_like_spac(filing: dict) -> bool:
    return bool(_SPAC_NAME.search(str(filing.get("company") or "")))


def _write(conn, filing: dict, terms: dict) -> str:
    """Persist one extracted SPAC IPO. Returns the log status. Never raises."""
    from sqlalchemy import text
    from . import edgar_event_crawl as gen
    if not gen.as_bool(terms.get("is_spac_ipo")):
        return "not_spac"
    tps = terms.get("trust_per_share")
    try:
        tps = float(tps) if tps is not None else None
    except (TypeError, ValueError):
        tps = None
    if tps is None or not (TRUST_MIN <= tps <= TRUST_MAX):
        # The load-bearing field is missing or implausible -> refuse the row entirely.
        return "no_trust_value"

    def _num(v):
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    is_sqlite = conn.engine.dialect.name == "sqlite"
    sql = ("INSERT OR REPLACE INTO spac_trust_events"
           "(symbol,cik,company,region,ipo_date,filing_date,trust_per_share,unit_price,"
           "units_offered,deadline_months,source_form,source_accession) "
           "VALUES(:sym,:cik,:co,'us',:ipo,:fd,:tps,:up,:uo,:dm,:form,:acc)"
           if is_sqlite else
           "INSERT INTO spac_trust_events"
           "(symbol,cik,company,region,ipo_date,filing_date,trust_per_share,unit_price,"
           "units_offered,deadline_months,source_form,source_accession) "
           "VALUES(:sym,:cik,:co,'us',:ipo,:fd,:tps,:up,:uo,:dm,:form,:acc) "
           "ON CONFLICT (source_accession) DO UPDATE SET trust_per_share=EXCLUDED.trust_per_share, "
           "symbol=EXCLUDED.symbol, unit_price=EXCLUDED.unit_price, "
           "units_offered=EXCLUDED.units_offered, deadline_months=EXCLUDED.deadline_months")
    conn.execute(text(sql), {
        "sym": (gen.clean(terms.get("ticker")) or "").upper() or None,
        "cik": filing.get("cik"), "co": gen.clean(terms.get("company_name")) or filing.get("company"),
        "ipo": filing.get("date"), "fd": filing.get("date"),
        "tps": tps, "up": _num(terms.get("unit_price")),
        "uo": _num(terms.get("units_offered")), "dm": _num(terms.get("deadline_months")),
        "form": filing.get("form"), "acc": filing.get("accession"),
    })
    return "written"


def _ensure(conn) -> None:
    from ..migrations.runner import run_migrations
    try:
        run_migrations(engine=conn.engine)
    except Exception as e:  # noqa: BLE001
        log.warning("spac_crawl ensure table failed: %s", e)


def spec():
    from . import edgar_event_crawl as gen
    return gen.EventSpec(
        name="spac",
        forms=WANT_FORMS,
        keywords=KEYWORDS,
        schema=SCHEMA,
        system_prompt=SYSTEM_PROMPT,
        writer=_write,
        dedupe_window_days=0,          # every 424B4 is its own IPO; no collapsing
        require_price_history=False,   # a SPAC has NO price history before its IPO -- the merger
                                       # crawl's pre-filter would reject 100% of them
        name_prefilter=_name_looks_like_spac,
        extra_ensure=_ensure,
        notes="424B4 only; trust_per_share is the redemption floor and the load-bearing field",
    )
