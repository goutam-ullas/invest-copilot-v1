"""The path from the position you have to the target you chose.

This is the part nobody else does. A wealth manager will tell you where to
end up; a tax tool will tell you what one sale costs. The gap between them
is the whole problem — the reason people sit on a concentrated position for
years is not that they do not know it is concentrated, it is that every
route out has a bill attached and nobody will show them the routes side by
side.

So this computes routes. It does not choose one.

**The target is not ours.** Everything here reads a target the user
authored and computes what reaching it costs. Nothing in this module can
produce a target, and the path is undefined until one exists.

**Lot ordering is arithmetic, not advice.** Selling the highest-cost-basis
lots first realises the least gain per dollar of exposure removed. That is
a fact about subtraction, and it is presented as the tax-minimising
ordering rather than as what someone should do.

**Staging is shown as alternatives, never as a recommendation.** One year
against three is a trade between tax paid and time spent exposed to the
thing you decided you were over-exposed to. Which of those two you mind
more is not knowable from a database.

**Unclassified holdings stop the computation.** If a symbol's asset class
is unknown, the gap to a target expressed in asset classes is unknown too.
Guessing would make a bond fund into equity and quietly compute the wrong
path with full confidence, so unknowns are named and the caller is asked
to classify them.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone

from sqlalchemy import text

from ...db import get_engine
from ..frontier import spine as frontier_spine
from . import plan as plan_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_path:v1"

# How many tax years a staged route may span. Beyond this the projection is
# dominated by assumptions about future rates, which we do not have.
MAX_STAGE_YEARS = 5
DEFAULT_STAGE_OPTIONS = (1, 2, 3)

# A lot within this many days of long-term treatment is worth surfacing: the
# whole trade-off changes if waiting a few weeks halves the rate.
NEAR_LONG_TERM_DAYS = 90
US_LONG_TERM_DAYS = 366


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _parse_date(value) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, datetime):
        return value.date()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(value)[:19], fmt).date()
        except ValueError:
            continue
    return None


# --- Classification -----------------------------------------------------------

def classify_holdings(symbols: list[str]) -> dict:
    """Map symbols to the asset classes the target is expressed in.

    Returns {"classified": {sym: class}, "unclassified": [...]}. Nothing is
    guessed: an unknown symbol comes back unknown.
    """
    classified: dict[str, str] = {}
    unclassified: list[str] = []
    if not symbols:
        return {"classified": {}, "unclassified": []}

    enriched: dict = {}
    try:
        from ..symbol_enrichment import get_enriched_symbols
        enriched = get_enriched_symbols(symbols) or {}
    except Exception as exc:
        log.warning("classify_holdings: enrichment unavailable: %s", exc)

    for symbol in symbols:
        record = enriched.get(symbol) or {}
        mapped = _map_asset_class(record.get("asset_class"))
        if mapped is None:
            mapped = _class_from_security_type(record)
        if mapped:
            classified[symbol] = mapped
        else:
            unclassified.append(symbol)

    # The enrichment layer is fed by the screening universe, which covers what
    # the product researches rather than what a particular person happens to
    # own. Employer stock is the common miss and it is the single most
    # important holding here, so anything still unresolved gets checked
    # against the company profiles that are fetched per-symbol on demand.
    if unclassified:
        profiled = _profiled_companies(unclassified)
        for symbol in list(unclassified):
            if symbol in profiled:
                classified[symbol] = "global_equity"
                unclassified.remove(symbol)

    return {"classified": classified, "unclassified": sorted(unclassified)}


def _profiled_companies(symbols: list[str]) -> set[str]:
    """Symbols with a company profile — i.e. known operating companies."""
    if not symbols:
        return set()
    try:
        eng = get_engine()
        placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
        params = {f"s{i}": s for i, s in enumerate(symbols)}
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT DISTINCT symbol FROM company_profiles "
                    f"WHERE symbol IN ({placeholders}) AND sector IS NOT NULL"
                ),
                params,
            ).fetchall()
        return {r._mapping["symbol"] for r in rows}
    except Exception as exc:
        log.warning("_profiled_companies failed: %s", exc)
        return set()


def _class_from_security_type(record: dict) -> str | None:
    """A share in a single company is equity. That is a definition, not a guess.

    `asset_class` is only ever populated for pooled vehicles, because it comes
    from the ETF reference data — so relying on it alone rejects every
    portfolio of individual stocks, which is most of the portfolios this
    product exists for.

    A fund is the genuinely ambiguous case: a ticker that is a wrapper could
    hold anything, and the wrapper is exactly what an expense ratio marks. So
    an operating company with a sector and no expense ratio classifies as
    equity, and anything wearing a fund's clothes without saying what it holds
    stays unknown.
    """
    if record.get("expense_ratio") not in (None, ""):
        return None  # a pooled vehicle that did not declare what it holds
    if record.get("sector") or record.get("industry"):
        return "global_equity"
    return None


# The warehouse's asset-class vocabulary, mapped onto the frontier's sleeves.
# Anything not listed stays unknown rather than being forced into the nearest
# bucket: a target expressed in six sleeves is only as good as the mapping,
# and a commodity fund counted as equity computes a confident wrong answer.
_SLEEVE_SYNONYMS = {
    "global_equity": (
        "equity", "equities", "stock", "stocks", "us_equity",
        "international_equity", "global_equity", "reit", "reits",
    ),
    "nominal_bonds": (
        "bond", "bonds", "fixed_income", "fixed income", "government_bond",
        "treasury", "corporate_bond", "aggregate_bond", "nominal_bonds",
    ),
    "inflation_linked_bonds": (
        "tips", "inflation_protected", "inflation-linked", "inflation_linked",
        "index_linked", "linker", "inflation_linked_bonds",
    ),
    "gold": ("gold", "precious_metal", "precious_metals", "bullion"),
    "broad_commodities": ("commodity", "commodities", "broad_commodities", "natural_resources"),
    "cash": (
        "cash", "money_market", "bill", "bills", "cash_equivalent",
        "short_term", "ultrashort",
    ),
}

_SLEEVE_BY_SYNONYM = {
    synonym: sleeve
    for sleeve, synonyms in _SLEEVE_SYNONYMS.items()
    for synonym in synonyms
}


def _map_asset_class(raw) -> str | None:
    """Narrow the warehouse's vocabulary onto the frontier's six sleeves."""
    if not raw:
        return None
    return _SLEEVE_BY_SYNONYM.get(str(raw).strip().lower())


# --- Lots ---------------------------------------------------------------------

def _open_lots(user_id: str, account_id: str | None, symbols: list[str]) -> list[dict]:
    """Open buy lots with their current price attached. [] on failure."""
    if not symbols:
        return []
    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        uid_cast = "p.user_id::text" if is_pg else "p.user_id"
        placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
        params = {f"s{i}": s for i, s in enumerate(symbols)}
        params["uid"] = user_id
        acct_clause = ""
        if account_id:
            acct_clause = "AND l.account_id = :acct"
            params["acct"] = account_id

        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT l.lot_id, l.account_id, l.symbol, l.price, l.trade_date, "
                    "COALESCE(l.remaining_qty, l.qty) AS open_qty, "
                    # Not every source fills mkt_price — CSV imports and the
                    # demo seeder carry value and quantity but no unit price.
                    # Deriving it is exact rather than approximate, and
                    # requiring the column instead would silently drop every
                    # lot for those users and report it as missing history.
                    "COALESCE(p.mkt_price, CASE WHEN p.qty > 0 "
                    "THEN p.mkt_value / p.qty ELSE NULL END) AS mkt_price "
                    "FROM portfolio_lots l "
                    f"LEFT JOIN portfolio_positions p ON {uid_cast} = l.user_id "
                    "AND p.symbol = l.symbol AND p.account_id = l.account_id "
                    "WHERE l.user_id = :uid AND l.action = 'buy' "
                    "AND COALESCE(l.remaining_qty, l.qty) > 0 "
                    f"AND l.symbol IN ({placeholders}) {acct_clause} "
                    "ORDER BY l.symbol, l.trade_date"
                ),
                params,
            ).fetchall()

        today = _today()
        lots = []
        for row in rows:
            m = dict(row._mapping)
            qty = float(m.get("open_qty") or 0.0)
            price = float(m.get("mkt_price") or 0.0)
            cost = float(m.get("price") or 0.0)
            if qty <= 0 or price <= 0:
                continue
            acquired = _parse_date(m.get("trade_date"))
            held_days = (today - acquired).days if acquired else None
            lots.append({
                "lot_id": m["lot_id"],
                "symbol": m["symbol"],
                "account_id": m.get("account_id"),
                "quantity": qty,
                "cost_per_share": cost,
                "market_price": price,
                "market_value": qty * price,
                "cost_basis": qty * cost,
                "unrealised_gain": qty * (price - cost),
                "acquired": acquired.isoformat() if acquired else None,
                "held_days": held_days,
                "term": (
                    None if held_days is None
                    else ("long" if held_days >= US_LONG_TERM_DAYS else "short")
                ),
                "days_to_long_term": (
                    None if held_days is None or held_days >= US_LONG_TERM_DAYS
                    else US_LONG_TERM_DAYS - held_days
                ),
            })
        return lots
    except Exception as exc:
        log.warning("_open_lots failed: %s", exc)
        return []


# --- The gap ------------------------------------------------------------------

def compute_gap(position: dict, target_weights: dict, classification: dict) -> dict:
    """Where the current mix sits against the authored target, by asset class."""
    holdings = position.get("holdings") or []
    total = float(position.get("total_value") or 0.0)
    if total <= 0:
        return {"ok": False, "error": "no_priced_positions"}

    classified = classification["classified"]
    unclassified = classification["unclassified"]
    if unclassified:
        unclassified_value = sum(
            h["market_value"] for h in holdings if h["symbol"] in set(unclassified)
        )
        return {
            "ok": False,
            "error": "unclassified_holdings",
            "symbols": unclassified,
            "value_affected": unclassified_value,
            "share_affected": unclassified_value / total,
            "detail": (
                "These holdings have no asset class on file, so the distance to a "
                "target expressed in asset classes cannot be computed. Classify "
                "them and the path follows."
            ),
        }

    current: dict[str, float] = {}
    for holding in holdings:
        asset_class = classified[holding["symbol"]]
        current[asset_class] = current.get(asset_class, 0.0) + holding["market_value"]

    classes = sorted(set(current) | set(target_weights))
    legs = []
    for asset_class in classes:
        current_value = current.get(asset_class, 0.0)
        target_value = total * float(target_weights.get(asset_class, 0.0))
        legs.append({
            "asset_class": asset_class,
            "current_value": current_value,
            "current_weight": current_value / total,
            "target_weight": float(target_weights.get(asset_class, 0.0)),
            "target_value": target_value,
            "delta_value": target_value - current_value,
        })

    return {
        "ok": True,
        "total_value": total,
        "legs": legs,
        "reduce": [leg for leg in legs if leg["delta_value"] < -1.0],
        "increase": [leg for leg in legs if leg["delta_value"] > 1.0],
    }


# --- The routes ---------------------------------------------------------------

def _make_pool(lots: list[dict]) -> list[dict]:
    """A depletable working copy of the lots.

    Selling has to consume capacity. An earlier version tracked only whether a
    lot had been fully used, which let a partly-sold lot come back at full size
    the following year — so a staged route kept re-selling the cheapest lots and
    never reached the expensive ones. Its total realised gain came out *lower*
    than selling everything at once, which is not a thing staging can do. The
    error flattered the product, which is the direction that matters.
    """
    return [dict(lot, remaining_value=lot["market_value"]) for lot in lots]


def _select_lots_for_reduction(pool: list[dict], amount: float) -> dict:
    """Draw `amount` of exposure from the pool at the least realised gain.

    Ordering by gain-per-dollar-of-proceeds ascending is the tax-minimising
    order by construction: each dollar raised carries as little realised gain
    as it can. Losses sort first, which is why harvesting falls out of the
    same computation rather than being a separate feature.

    Mutates the pool: whatever is drawn is gone.
    """
    if amount <= 0 or not pool:
        return {"selected": [], "proceeds": 0.0, "realised_gain": 0.0, "shortfall": max(0.0, amount)}

    ordered = sorted(
        (lot for lot in pool if lot["remaining_value"] > 0.01),
        key=lambda lot: (
            lot["unrealised_gain"] / lot["market_value"] if lot["market_value"] else 0.0,
            # Among equals prefer the long-term lot: same gain, lower rate.
            0 if lot["term"] == "long" else 1,
        ),
    )

    remaining = amount
    selected = []
    for lot in ordered:
        if remaining <= 0.01:
            break
        take_value = min(lot["remaining_value"], remaining)
        # Gain and quantity travel with value, so a part-sold lot yields its
        # share of both rather than all of either.
        fraction = take_value / lot["market_value"] if lot["market_value"] else 0.0
        selected.append({
            "lot_id": lot["lot_id"],
            "symbol": lot["symbol"],
            "account_id": lot["account_id"],
            "quantity": lot["quantity"] * fraction,
            "proceeds": take_value,
            "cost_basis": lot["cost_basis"] * fraction,
            "realised_gain": lot["unrealised_gain"] * fraction,
            "term": lot["term"],
            "acquired": lot["acquired"],
            "days_to_long_term": lot["days_to_long_term"],
            "fraction_of_lot": fraction,
        })
        lot["remaining_value"] -= take_value
        remaining -= take_value

    return {
        "selected": selected,
        "proceeds": sum(s["proceeds"] for s in selected),
        "realised_gain": sum(s["realised_gain"] for s in selected),
        "shortfall": max(0.0, remaining),
    }


def _tax_for_slice(user_id: str, selected: list[dict], account_type: str | None) -> dict:
    """Estimated tax on one year's realised gains, via the existing engine."""
    short_gain = sum(s["realised_gain"] for s in selected
                     if s["term"] == "short" and s["realised_gain"] > 0)
    short_loss = sum(s["realised_gain"] for s in selected
                     if s["term"] == "short" and s["realised_gain"] < 0)
    long_gain = sum(s["realised_gain"] for s in selected
                    if s["term"] == "long" and s["realised_gain"] > 0)
    long_loss = sum(s["realised_gain"] for s in selected
                    if s["term"] == "long" and s["realised_gain"] < 0)

    summary = {
        "short_term": short_gain + short_loss,
        "long_term": long_gain + long_loss,
        "short_term_gains": short_gain, "short_term_losses": short_loss,
        "long_term_gains": long_gain, "long_term_losses": long_loss,
        "total_realized": short_gain + short_loss + long_gain + long_loss,
    }

    estimate = {"ok": False}
    try:
        from ..tax_engine import estimate_tax_liability
        estimate = estimate_tax_liability(
            user_id, gains_summary=summary, account_type=account_type
        )
    except Exception as exc:
        log.warning("_tax_for_slice: tax engine unavailable: %s", exc)

    return {
        "gains": summary,
        "estimated_tax": (
            float(estimate.get("estimated_total_tax") or 0.0)
            if estimate.get("ok") else None
        ),
        "tax_note": estimate.get("tax_note") if estimate.get("ok") else (
            "Tax could not be estimated for this step. The gain figures above are "
            "still exact; only the liability on them is missing."
        ),
    }


def _build_route(
    user_id: str, reduce_legs: list[dict], lots_by_class: dict,
    years: int, account_type: str | None,
) -> dict:
    """One staged route: the same total reduction spread over `years` tax years."""
    this_year = _today().year
    steps = []
    total_gain = 0.0
    total_tax = 0.0
    tax_known = True
    shortfall = 0.0

    # Split evenly by value across the years. Even splitting is the neutral
    # choice: any cleverer schedule optimises against a rate forecast we do
    # not have, and would be a recommendation wearing a spreadsheet.
    remaining_by_class = {
        leg["asset_class"]: abs(leg["delta_value"]) for leg in reduce_legs
    }
    # One pool per class for the whole route, depleted as the years consume it.
    pools = {
        asset_class: _make_pool(lots_by_class.get(asset_class, []))
        for asset_class in remaining_by_class
    }

    for offset in range(years):
        year_selected = []
        for asset_class, total_to_reduce in remaining_by_class.items():
            slice_amount = total_to_reduce / years
            picked = _select_lots_for_reduction(pools[asset_class], slice_amount)
            shortfall += picked["shortfall"]
            for entry in picked["selected"]:
                entry["asset_class"] = asset_class
            year_selected.extend(picked["selected"])

        tax = _tax_for_slice(user_id, year_selected, account_type)
        if tax["estimated_tax"] is None:
            tax_known = False
        else:
            total_tax += tax["estimated_tax"]
        total_gain += tax["gains"]["total_realized"]

        steps.append({
            "step_index": offset,
            "tax_year": this_year + offset,
            "sales": year_selected,
            "proceeds": sum(s["proceeds"] for s in year_selected),
            "realised_gain": tax["gains"]["total_realized"],
            "gains_breakdown": tax["gains"],
            "estimated_tax": tax["estimated_tax"],
            "tax_note": tax["tax_note"],
        })

    return {
        "years": years,
        "label": "All at once" if years == 1 else f"Spread over {years} years",
        "steps": steps,
        "total_proceeds": sum(s["proceeds"] for s in steps),
        "total_realised_gain": round(total_gain, 2),
        "total_estimated_tax": round(total_tax, 2) if tax_known else None,
        "tax_fully_estimated": tax_known,
        "unfilled_amount": round(shortfall, 2),
        "exposure_note": (
            "Reaching the target immediately." if years == 1 else
            f"You stay above your chosen target for {years - 1} more "
            f"year{'s' if years > 2 else ''} on this route."
        ),
    }


def _target_translation(target: dict, residence: str | None) -> dict | None:
    """The target expressed as things a person could actually hold.

    Six institutional sleeves are not an answer to "what do I buy instead".
    The translation says what fills each sleeve and what governs it where the
    person lives — categories, never a named fund.
    """
    try:
        code = (target or {}).get("risk_point")
        if not code:
            return None
        loaded = frontier_spine.get_point(code)
        if not loaded.get("ok"):
            return None
        from ..frontier import translation as frontier_translation
        result = frontier_translation.translate_point(loaded["point"], residence)
        return result if result.get("ok") else None
    except Exception as exc:
        log.warning("_target_translation failed: %s", exc)
        return None


def compute_path(
    user_id: str,
    plan_id: int,
    stage_options: tuple[int, ...] = DEFAULT_STAGE_OPTIONS,
    account_type: str | None = None,
) -> dict:
    """Routes from the current position to the plan's authored target.

    Always returns {"ok": bool, ...}; never raises.
    """
    try:
        loaded = plan_engine.get_plan(user_id, plan_id)
        if not loaded.get("ok"):
            return loaded
        plan = loaded["plan"]

        target = plan.get("target")
        if not target or not target.get("weights"):
            return {
                "ok": False, "error": "target_not_set",
                "detail": "There is no path until you have chosen where you are going.",
            }

        position = plan.get("position") or {}
        holdings = position.get("holdings") or []
        if not holdings:
            return {"ok": False, "error": "no_positions_in_snapshot"}

        symbols = sorted({h["symbol"] for h in holdings})
        classification = classify_holdings(symbols)
        gap = compute_gap(position, target["weights"], classification)
        if not gap.get("ok"):
            return gap

        if not gap["reduce"]:
            return {
                "ok": True, "engine_version": ENGINE_VERSION, "plan_id": plan_id,
                "gap": gap, "routes": [],
                "already_at_target": True,
                "note": "Nothing needs to be sold to reach this target.",
            }

        lots = _open_lots(user_id, plan.get("account_id"), symbols)
        if not lots:
            return {
                "ok": False, "error": "no_lot_history",
                "detail": (
                    "A tax-aware path needs purchase dates and prices. Import your "
                    "transaction history and the routes can be computed; without it "
                    "only the gap above is knowable."
                ),
                "gap": gap,
            }

        classified = classification["classified"]
        lots_by_class: dict[str, list[dict]] = {}
        for lot in lots:
            asset_class = classified.get(lot["symbol"])
            if asset_class:
                lots_by_class.setdefault(asset_class, []).append(lot)

        years_list = sorted({
            y for y in stage_options if isinstance(y, int) and 1 <= y <= MAX_STAGE_YEARS
        })
        if not years_list:
            return {"ok": False, "error": "no_valid_stage_options", "limit": MAX_STAGE_YEARS}

        routes = [
            _build_route(user_id, gap["reduce"], lots_by_class, years, account_type)
            for years in years_list
        ]

        # Lots about to change treatment: the single most actionable fact here,
        # and one that is invisible in every rebalancing tool we looked at.
        crossing = sorted(
            (
                {
                    "symbol": lot["symbol"], "lot_id": lot["lot_id"],
                    "market_value": lot["market_value"],
                    "unrealised_gain": lot["unrealised_gain"],
                    "days_to_long_term": lot["days_to_long_term"],
                    "acquired": lot["acquired"],
                }
                for lot in lots
                if lot["days_to_long_term"] is not None
                and 0 < lot["days_to_long_term"] <= NEAR_LONG_TERM_DAYS
                and lot["unrealised_gain"] > 0
            ),
            key=lambda entry: entry["days_to_long_term"],
        )

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "plan_id": plan_id,
            "residence": plan.get("residence"),
            "target": target,
            "target_translation": _target_translation(target, plan.get("residence")),
            "gap": gap,
            "routes": routes,
            "already_at_target": False,
            "lots_approaching_long_term": crossing,
            "cross_border_flags": _cross_border_flags(plan.get("residence"), holdings),
            "measurement_notes": [
                "Tax figures are estimates from your stated residence and rates. "
                "They are not a filing position and do not replace an accountant.",
                "Lots are ordered so each dollar raised carries as little realised "
                "gain as possible. That is arithmetic about your own cost basis.",
                "Routes are shown side by side and deliberately unranked. Paying "
                "less tax and reaching your target sooner pull against each other, "
                "and which you mind more is yours to weigh.",
            ],
        }
    except Exception as exc:
        log.exception("compute_path failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _cross_border_flags(residence: str | None, holdings: list[dict]) -> list[dict]:
    """Jurisdiction-specific consequences that change what a sale costs.

    Flags, not calculations: each names a regime that applies and points at
    the surface that computes it. Silently applying US capital-gains logic to
    a UK resident holding a non-reporting fund would be wrong by a factor.
    """
    if not residence:
        return []
    flags = []
    code = residence.lower()
    currencies = {h.get("currency") for h in holdings}

    if code == "us":
        flags.append({
            "regime": "pfic",
            "applies_to": "Non-US pooled funds, including Indian mutual funds and UCITS ETFs.",
            "consequence": (
                "Gains fall under the excess-distribution regime rather than capital "
                "gains: allocated across the whole holding period, taxed at each "
                "year's top ordinary rate, with interest."
            ),
            "computed_by": "pfic_calculator",
        })
    if code in ("uk", "gb"):
        flags.append({
            "regime": "non_reporting_offshore_fund",
            "applies_to": "Offshore funds without UK reporting status.",
            "consequence": (
                "The gain is charged to income tax rather than capital gains tax, "
                "with no annual exempt amount available against it."
            ),
            "computed_by": "uk_offshore_income_gain",
        })
        flags.append({
            "regime": "section_104_pooling",
            "applies_to": "All holdings of the same share class.",
            "consequence": (
                "Shares pool into a single averaged cost rather than identifiable "
                "lots, so lot-level selection does not apply the same way."
            ),
            "computed_by": "tax_engine.compute_section_104_pools",
        })
    if code == "nl":
        flags.append({
            "regime": "box_3",
            "applies_to": "Investment assets held on the reference date.",
            "consequence": (
                "Tax follows the asset value rather than the realised gain, so "
                "selling to rebalance does not itself create a taxable event the "
                "way it does elsewhere. The timing question is the reference date."
            ),
            "computed_by": "box_3_reference_date",
        })

    if len(currencies) > 1:
        flags.append({
            "regime": "currency",
            "applies_to": f"Holdings priced in {', '.join(sorted(c for c in currencies if c))}.",
            "consequence": (
                "Gains are computed in your tax currency, so a position can be flat "
                "in its own currency and still carry a taxable gain."
            ),
            "computed_by": None,
        })
    return flags
