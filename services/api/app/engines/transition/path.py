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
import os
from datetime import date, datetime, timedelta, timezone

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


# --- Wash sales ---------------------------------------------------------------
#
# `tax_engine.detect_wash_sales` scans *realised* history — sells that already
# happened. The path deals in proposed sells, so it needs the forward-looking
# question instead: would this disposal have its loss disallowed?
#
# Two ways that happens, and both are checked:
#   * something bought the same security in the 30 days *before* the sale, so
#     the loss is already disallowed when the sale settles; and
#   * the route itself buys the security back within 30 days *after*, which is
#     a trap a staged plan can walk into on its own.
WASH_SALE_WINDOW_DAYS = 30

# --- Costs --------------------------------------------------------------------
#
# Every figure was gross. A round-trip on a liquid ETF is small but it is not
# zero, and a staged route pays it once per step — three years of rebalancing
# is three sets of costs, which is exactly the trade-off staging is supposed to
# be evaluated on.
#
# This is an assumption, not a measurement: a single all-in cost in basis
# points covering commission and half-spread. It is stated in the output and
# overridable, because the real number depends on a broker this system cannot
# see.
DEFAULT_COST_BPS = float(os.getenv("TRANSITION_COST_BPS", "10"))
COST_NOTE = (
    "Costs are an assumption, not a measurement: {bps} basis points per trade, "
    "covering commission and half the spread. Your broker's real number is the "
    "one that matters, and a staged route pays this once per step rather than "
    "once in total."
)

# The neutral grid for a single-position tax map. These are not model targets
# and do not rank the choices; they are fixed exposure levels a reader can scan
# to see where tax drag starts to bite.
DEFAULT_TAX_MAP_WEIGHTS = (0.25, 0.20, 0.15, 0.10, 0.05, 0.0)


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

    # A symbol the reference data already recognises as a pooled vehicle is a
    # fund, whatever else we know about it. If its declared asset class does
    # not map onto a sleeve, it stays unknown — it must not fall through to
    # the operating-company fallbacks below, which is how GLD (declared
    # "alternatives") was being classified as global equity.
    known_funds: set[str] = set()

    for symbol in symbols:
        record = enriched.get(symbol) or {}
        declared = record.get("asset_class")
        mapped = _map_asset_class(declared)
        if mapped is None:
            if _known(declared):
                known_funds.add(symbol)
            else:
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
    # ETFs carry a `company_profiles` row too — GLD's says sector "Financial
    # Services", industry "Asset Management" — so this fallback would sweep
    # every fund into equity if it were not held back from the ones already
    # known to be funds.
    if unclassified:
        candidates = [s for s in unclassified if s not in known_funds]
        profiled = _profiled_companies(candidates)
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
    if _known(record.get("sector")) or _known(record.get("industry")):
        return "global_equity"
    return None


# The enrichment layer fills a missing sector with the literal string
# "Unknown" rather than leaving it null, and "Unknown" is truthy. That turned
# the sector test above into "has a sector key at all", so every fund without
# reference data — AGGH, VWRL.L — classified as global equity. A bond fund
# counted as equity is the confident wrong answer this module's own comment
# warns about, and it was being computed in the live path.
_ABSENT = {"", "unknown", "n/a", "na", "none", "null", "-"}


def _known(value) -> bool:
    return bool(value) and str(value).strip().lower() not in _ABSENT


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

# --- Currency -----------------------------------------------------------------
#
# A gain is a number in a currency, and the currency that matters is the one
# you are taxed in. A London-listed holding bought in sterling and sold in
# sterling still produces a dollar gain for a US taxpayer, because the two ends
# convert at different rates. That gap is taxable, and it used to be a flag on
# this page rather than a figure in it.
#
# Both ends convert or neither does. A lot whose acquisition-date rate cannot
# be found is left out of the routes and named, because converting only the
# disposal end produces a number that looks converted and is wrong — which is
# the failure worth avoiding.
TAX_CURRENCY_BY_RESIDENCE = {
    "us": "USD", "uk": "GBP", "gb": "GBP", "nl": "EUR",
    "de": "EUR", "fr": "EUR", "ie": "EUR", "es": "EUR", "it": "EUR",
    "ca": "CAD", "au": "AUD", "ch": "CHF", "jp": "JPY",
    "in": "INR", "sg": "SGD", "hk": "HKD",
}
DEFAULT_TAX_CURRENCY = "USD"


def _tax_currency(residence: str | None) -> str:
    return TAX_CURRENCY_BY_RESIDENCE.get((residence or "").lower(), DEFAULT_TAX_CURRENCY)


def _currency_by_symbol(user_id: str, account_id: str | None, symbols: list[str]) -> dict:
    """The currency each position is priced in. Absent means unknown, not USD."""
    if not symbols:
        return {}
    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        uid = "user_id::text = :uid" if is_pg else "user_id = :uid"
        placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
        params = {f"s{i}": s for i, s in enumerate(symbols)}
        params["uid"] = user_id
        acct = ""
        if account_id:
            acct = "AND account_id = :acct"
            params["acct"] = account_id
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT symbol, COALESCE(local_currency, currency) AS ccy "
                    f"FROM portfolio_positions WHERE {uid} "
                    f"AND symbol IN ({placeholders}) {acct}"
                ),
                params,
            ).fetchall()
        return {
            r._mapping["symbol"]: str(r._mapping["ccy"]).upper()
            for r in rows if r._mapping["ccy"]
        }
    except Exception as exc:
        log.warning("_currency_by_symbol failed: %s", exc)
        return {}


def _warm_fx_pairs(lots: list[dict], currencies: dict, tax_ccy: str) -> None:
    """Load the history each foreign currency needs, one fetch per pair."""
    earliest: dict[str, date] = {}
    for lot in lots:
        native = currencies.get(lot["symbol"], "")
        if not native or native == tax_ccy:
            continue
        acquired = _parse_date(lot.get("acquired"))
        if acquired is None:
            continue
        if native not in earliest or acquired < earliest[native]:
            earliest[native] = acquired
    if not earliest:
        return
    from ...data import fx_history
    for native, since in earliest.items():
        fx_history.ensure_pair(native, tax_ccy, since)


def _convert_lot(lot: dict, from_ccy: str, tax_ccy: str) -> dict | None:
    """Restate one lot in the tax currency. None when a needed rate is missing."""
    if not from_ccy or from_ccy == tax_ccy:
        return dict(lot, currency=tax_ccy, fx_converted=False)

    acquired = _parse_date(lot.get("acquired"))
    if acquired is None:
        return None

    from ...data import fx_history

    then = fx_history.rate_on(from_ccy, tax_ccy, acquired)
    now = fx_history.rate_on(from_ccy, tax_ccy, _today())
    if then is None or now is None:
        return None

    cost_basis = lot["cost_basis"] * then
    market_value = lot["market_value"] * now
    return dict(
        lot,
        currency=tax_ccy,
        native_currency=from_ccy,
        fx_converted=True,
        fx_rate_at_acquisition=then,
        fx_rate_now=now,
        cost_per_share=lot["cost_per_share"] * then,
        market_price=lot["market_price"] * now,
        cost_basis=cost_basis,
        market_value=market_value,
        unrealised_gain=market_value - cost_basis,
        native_unrealised_gain=lot["unrealised_gain"],
    )


def _open_lots(
    user_id: str,
    account_id: str | None,
    symbols: list[str],
    tax_currency: str = DEFAULT_TAX_CURRENCY,
) -> dict:
    """Open buy lots, restated in the tax currency.

    Returns {"lots": [...], "unconvertible": [...]}. A lot lands in the second
    list when its currency is known but its acquisition-date rate is not; it is
    left out of the routes rather than counted at the wrong rate.
    """
    if not symbols:
        return {"lots": [], "unconvertible": []}
    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        uid_cast = "p.user_id::text" if is_pg else "p.user_id"
        placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
        params = {f"s{i}": s for i, s in enumerate(symbols)}
        params["uid"] = user_id
        params["price_region"] = "us"
        acct_clause = ""
        if account_id:
            acct_clause = "AND l.account_id = :acct"
            params["acct"] = account_id

        with eng.connect() as conn:
            rows = conn.execute(
                text(f"""
                    WITH latest_price AS (
                        SELECT p.symbol, p.close
                        FROM market_price_daily p
                        JOIN (
                            SELECT symbol, MAX(ts) AS max_ts
                            FROM market_price_daily
                            WHERE region = :price_region
                              AND symbol IN ({placeholders})
                            GROUP BY symbol
                        ) latest ON latest.symbol = p.symbol AND latest.max_ts = p.ts
                        WHERE p.region = :price_region
                          AND p.symbol IN ({placeholders})
                    )
                    SELECT l.lot_id, l.account_id, l.symbol, l.price, l.trade_date,
                           COALESCE(l.remaining_qty, l.qty) AS open_qty,
                           COALESCE(
                               NULLIF(lp.close, 0.0),
                               NULLIF(p.mkt_price, 0.0),
                               CASE WHEN p.qty > 0 THEN p.mkt_value / p.qty ELSE NULL END
                           ) AS mkt_price
                    FROM portfolio_lots l
                    LEFT JOIN portfolio_positions p ON {uid_cast} = l.user_id
                        AND p.symbol = l.symbol AND p.account_id = l.account_id
                    LEFT JOIN latest_price lp ON UPPER(lp.symbol) = UPPER(l.symbol)
                    WHERE l.user_id = :uid AND l.action = 'buy'
                      AND COALESCE(l.remaining_qty, l.qty) > 0
                      AND l.symbol IN ({placeholders}) {acct_clause}
                    ORDER BY l.symbol, l.trade_date
                """),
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

        currencies = _currency_by_symbol(user_id, account_id, symbols)

        # Warm each pair once, back to its own oldest purchase, rather than
        # once per lot. Same result, one network call per currency.
        _warm_fx_pairs(lots, currencies, tax_currency)

        converted, unconvertible = [], []
        for lot in lots:
            native = currencies.get(lot["symbol"], "")
            restated = _convert_lot(lot, native, tax_currency)
            if restated is None:
                unconvertible.append({
                    "symbol": lot["symbol"],
                    "lot_id": lot["lot_id"],
                    "native_currency": native or None,
                    "acquired": lot["acquired"],
                    "market_value_native": lot["market_value"],
                    "reason": (
                        "no_acquisition_date" if not lot["acquired"]
                        else "no_fx_rate_for_acquisition_date"
                    ),
                })
            else:
                converted.append(restated)
        return {"lots": converted, "unconvertible": unconvertible}
    except Exception as exc:
        log.warning("_open_lots failed: %s", exc)
        return {"lots": [], "unconvertible": []}


# --- The gap ------------------------------------------------------------------

def name_pool_key(symbol: str) -> str:
    """The route builder draws lots per key; a single-name leg draws from its
    own symbol only, so it gets a key of its own."""
    return f"name:{symbol.upper()}"


def single_name_reductions(
    holdings: list[dict], total: float, classified: dict, limit: float,
    pooled_symbols: set[str] | None = None, lookthrough: dict | None = None,
) -> list[dict]:
    """The names above the policy's single-company limit, and how much of each
    has to go for the name to sit at the limit (register item 34).

    The limit counts what the funds hold of the name too (`lookthrough`, a
    fraction of the portfolio per symbol, where it was measured), so the
    direct position comes down to `limit - via_funds`. Funds themselves are
    never a single name and are skipped. Pure; never raises.
    """
    pooled = {s.upper() for s in (pooled_symbols or set())}
    seen = lookthrough or {}
    out: list[dict] = []
    for h in holdings:
        sym = str(h.get("symbol") or "").upper()
        if not sym or sym in pooled or total <= 0:
            continue
        direct_w = float(h.get("market_value") or 0.0) / total
        via = float(seen.get(sym) or 0.0)
        excess_w = direct_w + via - float(limit)
        if excess_w <= 0.005:
            continue
        reduce_value = min(float(h.get("market_value") or 0.0), excess_w * total)
        out.append({
            "kind": "single_name",
            "symbol": sym,
            "asset_class": name_pool_key(sym),
            "class_of": classified.get(sym),
            "label": f"{sym} above your {float(limit) * 100:.0f}% limit",
            "current_weight": direct_w,
            "lookthrough_weight": via,
            "all_in_weight": direct_w + via,
            "limit_weight": float(limit),
            "current_value": float(h.get("market_value") or 0.0),
            "target_weight": max(0.0, float(limit) - via),
            "target_value": max(0.0, float(h.get("market_value") or 0.0) - reduce_value),
            "delta_value": -reduce_value,
        })
    return sorted(out, key=lambda r: r["delta_value"])


def position_target_reductions(
    holdings: list[dict], total: float, classified: dict,
    targets: dict[str, float] | None,
    pooled_symbols: set[str] | None = None,
    lookthrough: dict | None = None,
) -> list[dict]:
    """Exact named-position targets, kept separate from a portfolio policy.

    Targets are all-in weights. Where fund look-through is known, the direct
    holding is reduced only far enough for direct plus indirect exposure to
    reach the authored target.
    """
    pooled = {s.upper() for s in (pooled_symbols or set())}
    seen = lookthrough or {}
    holdings_by_symbol = {
        str(h.get("symbol") or "").upper(): h for h in holdings if h.get("symbol")
    }
    out: list[dict] = []
    for raw_symbol, raw_target in (targets or {}).items():
        sym = str(raw_symbol or "").upper()
        holding = holdings_by_symbol.get(sym)
        if not holding or sym in pooled or total <= 0:
            continue
        target = max(0.0, min(float(raw_target), 0.999999))
        direct_value = float(holding.get("market_value") or 0.0)
        direct_w = direct_value / total
        via = float(seen.get(sym) or 0.0)
        excess_w = direct_w + via - target
        if excess_w <= 0.0005:
            continue
        reduce_value = min(direct_value, excess_w * total)
        out.append({
            "kind": "position_target",
            "symbol": sym,
            "asset_class": name_pool_key(sym),
            "class_of": classified.get(sym),
            "label": f"{sym} to your {target * 100:.1f}% target",
            "current_weight": direct_w,
            "lookthrough_weight": via,
            "all_in_weight": direct_w + via,
            "target_weight": max(0.0, target - via),
            "target_all_in_weight": target,
            "current_value": direct_value,
            "target_value": max(0.0, direct_value - reduce_value),
            "delta_value": -reduce_value,
        })
    return sorted(out, key=lambda r: r["delta_value"])


def compute_gap(
    position: dict, target_weights: dict, classification: dict,
    single_name_limit: float | None = None,
    position_targets: dict[str, float] | None = None,
    pooled_symbols: set[str] | None = None,
    lookthrough: dict | None = None,
) -> dict:
    """Where the current mix sits against the authored target, by asset class.

    With `single_name_limit` the gap is two gaps: first the names above the
    limit come down to it, then the classes are measured on the book as it
    would be after that, so a target of "global equity 100%" no longer reports
    "already there" while one company is 29% of it.
    """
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

    policy_legs = (
        single_name_reductions(holdings, total, classified, single_name_limit, pooled_symbols, lookthrough)
        if single_name_limit is not None else []
    )
    exact_legs = position_target_reductions(
        holdings, total, classified, position_targets, pooled_symbols, lookthrough,
    )
    # If an exact target and a portfolio ceiling both touch one name, use the
    # stricter resulting reduction once. This prevents selling the same lots
    # through two independently described legs.
    by_symbol: dict[str, dict] = {leg["symbol"]: leg for leg in exact_legs}
    for leg in policy_legs:
        current = by_symbol.get(leg["symbol"])
        if current is None or float(leg["delta_value"]) < float(current["delta_value"]):
            by_symbol[leg["symbol"]] = leg
    name_legs = sorted(by_symbol.values(), key=lambda row: row["delta_value"])
    reduced_by_symbol = {leg["symbol"]: -leg["delta_value"] for leg in name_legs}

    current: dict[str, float] = {}
    for holding in holdings:
        asset_class = classified[holding["symbol"]]
        value = holding["market_value"] - reduced_by_symbol.get(str(holding["symbol"]).upper(), 0.0)
        current[asset_class] = current.get(asset_class, 0.0) + value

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
        "name_reductions": name_legs,
        "single_name_limit": single_name_limit,
        "position_targets": position_targets or {},
        # The names come down first, then the classes: the route sells in this order.
        "reduce": name_legs + [leg for leg in legs if leg["delta_value"] < -1.0],
        "increase": [leg for leg in legs if leg["delta_value"] > 1.0],
        "basis": (
            f"Named targets and names above your {single_name_limit * 100:.0f}% limit are applied first; "
            "the asset classes are then measured on the book as it would be after that."
            if single_name_limit is not None and position_targets else
            f"Names above your {single_name_limit * 100:.0f}% limit come down to it first; the asset classes are then measured against the target."
            if single_name_limit is not None else
            "The named position target is applied first; the asset classes are then measured against the target."
            if position_targets else "Measured by asset class against the target."
        ),
    }


def split_name_pools(lots: list[dict], name_legs: list[dict], classified: dict) -> dict[str, list[dict]]:
    """Lots keyed for the route builder: one pool per single-name leg holding
    that symbol's lots only, and one per asset class holding the rest. A lot
    sits in exactly one pool, so a name reduced under its limit cannot be sold
    a second time for the class gap. Pure."""
    named = {leg["symbol"].upper(): leg["asset_class"] for leg in name_legs}
    pools: dict[str, list[dict]] = {}
    for lot in lots:
        sym = str(lot.get("symbol") or "").upper()
        key = named.get(sym) or classified.get(lot["symbol"]) or classified.get(sym)
        if key:
            pools.setdefault(key, []).append(lot)
    return pools


# --- The routes ---------------------------------------------------------------

# --- Wash sales, looking forward ----------------------------------------------

def _recent_purchases(
    user_id: str, account_id: str | None, symbols: list[str], since: date,
) -> dict:
    """Buy dates on or after `since`, by symbol. {} on failure."""
    if not symbols:
        return {}
    try:
        eng = get_engine()
        placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
        params = {f"s{i}": sym for i, sym in enumerate(symbols)}
        params["uid"] = user_id
        params["since"] = since.isoformat()
        acct = ""
        if account_id:
            acct = "AND account_id = :acct"
            params["acct"] = account_id
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT symbol, trade_date, qty, price FROM portfolio_lots "
                    "WHERE user_id = :uid AND action = 'buy' "
                    f"AND symbol IN ({placeholders}) {acct} "
                    "AND trade_date >= :since ORDER BY trade_date DESC"
                ),
                params,
            ).fetchall()
        out: dict[str, list[dict]] = {}
        for row in rows:
            m = dict(row._mapping)
            bought = _parse_date(m.get("trade_date"))
            if bought is None:
                continue
            out.setdefault(m["symbol"], []).append({
                "trade_date": bought.isoformat(),
                "quantity": float(m.get("qty") or 0.0),
                "price": float(m.get("price") or 0.0),
            })
        return out
    except Exception as exc:
        log.warning("_recent_purchases failed: %s", exc)
        return {}


def _wash_sale_risks(
    routes: list[dict], recent_buys: dict, residence: str | None,
) -> dict:
    """Which proposed loss-sales would have the loss disallowed, and why.

    The US wash-sale rule and the UK bed-and-breakfasting rule are different
    rules with the same shape: sell at a loss, reacquire inside 30 days, lose
    the loss. Both are checked; neither is guessed at for a jurisdiction that
    has no such rule.

    Two things are knowable here and one is not. Purchases already in the lot
    history are a fact, so a loss-sale preceded by one is reported as disallowed
    outright. What the person does *after* the sale is not knowable, so that is
    reported as a constraint the route creates rather than as a problem it has.
    """
    code = (residence or "").lower()
    if code == "us":
        regime, rule = "wash_sale", "US wash-sale rule (IRC §1091)"
    elif code in ("uk", "gb"):
        regime, rule = "bed_and_breakfasting", "UK 30-day (bed-and-breakfasting) rule"
    else:
        return {
            "applies": False,
            "reason": (
                "No 30-day repurchase rule is applied for this residence. That is "
                "not the same as there being none — it means this system does not "
                "model one."
            ),
        }

    today = _today()
    window_opens = today - timedelta(days=WASH_SALE_WINDOW_DAYS)

    disallowed, at_risk = [], []
    seen_symbols = set()
    for route in routes:
        for step in route["steps"]:
            immediate = step["step_index"] == 0
            for sale in step["sales"]:
                if sale["realised_gain"] >= 0:
                    continue
                symbol = sale["symbol"]
                buys = [
                    b for b in recent_buys.get(symbol, [])
                    if _parse_date(b["trade_date"]) and
                    _parse_date(b["trade_date"]) >= window_opens
                ]
                if buys and immediate and symbol not in seen_symbols:
                    seen_symbols.add(symbol)
                    disallowed.append({
                        "symbol": symbol,
                        "loss_at_stake": round(sale["realised_gain"], 2),
                        "purchases_in_window": buys,
                        "consequence": (
                            f"Sold now, this loss is disallowed under the {rule}: "
                            f"{symbol} was bought within the last "
                            f"{WASH_SALE_WINDOW_DAYS} days. The loss is not lost — "
                            "it moves into the cost basis of the shares you kept — "
                            "but it does not reduce this year's tax."
                        ),
                        "earliest_clean_sale_date": max(
                            _parse_date(b["trade_date"]) for b in buys
                        ).isoformat(),
                    })
                elif symbol not in seen_symbols:
                    seen_symbols.add(symbol)
                    at_risk.append({
                        "symbol": symbol,
                        "loss_at_stake": round(sale["realised_gain"], 2),
                        "tax_year": step["tax_year"],
                    })

    return {
        "applies": True,
        "regime": regime,
        "rule": rule,
        "window_days": WASH_SALE_WINDOW_DAYS,
        "already_disallowed": disallowed,
        "losses_to_protect": at_risk,
        "constraint": (
            f"Any loss above is only usable if you stay out of that security for "
            f"{WASH_SALE_WINDOW_DAYS} days after selling — and, in the US, out of "
            "anything substantially identical to it, which can include a different "
            "fund tracking the same index. Automatic dividend reinvestment counts "
            "as a purchase and is the usual way this gets tripped without anyone "
            "deciding to trip it."
        ) if (disallowed or at_risk) else None,
        "not_checked": (
            "Reinvested dividends and purchases in accounts outside this plan are "
            "not visible here, and both can disallow a loss."
        ),
    }


# --- Section 104 --------------------------------------------------------------

def _pool_section_104(lots: list[dict]) -> list[dict]:
    """Collapse lots into one averaged holding per security.

    A UK disposal does not come out of a chosen lot. Every share of a class
    sits in a single pool at one averaged cost, so which shares you sell is not
    a question you get to answer — every share carries the same gain.

    Collapsing to one entry per symbol makes that literal: the selection step
    downstream then chooses between *securities*, which is a real choice, and
    can no longer choose between lots of the same security, which is not.

    Held-period fields are dropped rather than averaged. The UK has no
    short/long distinction to carry, and a plausible-looking average holding
    period would invite exactly the lot-level reasoning that does not apply.
    """
    by_symbol: dict[str, dict] = {}
    for lot in lots:
        entry = by_symbol.setdefault(lot["symbol"], {
            "lot_id": None,
            "symbol": lot["symbol"],
            "account_id": lot.get("account_id"),
            "quantity": 0.0,
            "cost_basis": 0.0,
            "market_value": 0.0,
            "currency": lot.get("currency"),
            "pooled": True,
            "term": None,
            "acquired": None,
            "days_to_long_term": None,
        })
        entry["quantity"] += lot["quantity"]
        entry["cost_basis"] += lot["cost_basis"]
        entry["market_value"] += lot["market_value"]

    pooled = []
    for entry in by_symbol.values():
        if entry["market_value"] <= 0:
            continue
        entry["unrealised_gain"] = entry["market_value"] - entry["cost_basis"]
        entry["cost_per_share"] = (
            entry["cost_basis"] / entry["quantity"] if entry["quantity"] else 0.0
        )
        entry["market_price"] = (
            entry["market_value"] / entry["quantity"] if entry["quantity"] else 0.0
        )
        pooled.append(entry)
    return pooled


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


def _tax_for_slice(
    user_id: str,
    selected: list[dict],
    account_type: str | None,
    residence: str | None = None,
    tax_config: dict | None = None,
) -> dict:
    """Estimated tax on one year's realised gains, via the existing engine.

    Pooled disposals carry no term, because the jurisdiction that pools them
    does not have one. They are summed into the long-term bucket, which is what
    `estimate_tax_liability` adds together before applying a single UK rate — so
    the placement is a plumbing detail, not a claim that the shares were held a
    year. Sorting them into `short` instead would drop them out of the UK path's
    arithmetic entirely.
    """
    pooled = [s for s in selected if s.get("term") is None]
    termed = [s for s in selected if s.get("term") is not None]

    short_gain = sum(s["realised_gain"] for s in termed
                     if s["term"] == "short" and s["realised_gain"] > 0)
    short_loss = sum(s["realised_gain"] for s in termed
                     if s["term"] == "short" and s["realised_gain"] < 0)
    long_gain = sum(s["realised_gain"] for s in termed
                    if s["term"] == "long" and s["realised_gain"] > 0)
    long_loss = sum(s["realised_gain"] for s in termed
                    if s["term"] == "long" and s["realised_gain"] < 0)
    long_gain += sum(s["realised_gain"] for s in pooled if s["realised_gain"] > 0)
    long_loss += sum(s["realised_gain"] for s in pooled if s["realised_gain"] < 0)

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
            user_id,
            gains_summary=summary,
            account_type=account_type,
            tax_residence=(residence or "").upper() or None,
            tax_config=tax_config,
        )
    except Exception as exc:
        log.warning("_tax_for_slice: tax engine unavailable: %s", exc)

    # The jurisdictions report the answer under different keys: the US
    # estimator returns `estimated_total_tax`, the UK one `estimated_tax`.
    # Reading only the first meant a UK route reported zero tax and marked
    # itself fully estimated — a wrong number wearing a confident label, which
    # is worse than the missing one it replaced.
    liability = None
    if estimate.get("ok") and not estimate.get("skipped"):
        for key in ("estimated_total_tax", "estimated_tax"):
            if estimate.get(key) is not None:
                liability = float(estimate[key])
                break

    return {
        "gains": summary,
        "estimated_tax": liability,
        "tax_note": estimate.get("tax_note") if liability is not None else (
            "Tax could not be estimated for this step. The gain figures above are "
            "still exact; only the liability on them is missing."
        ),
    }


def _build_route(
    user_id: str, reduce_legs: list[dict], lots_by_class: dict,
    years: int, account_type: str | None,
    residence: str | None = None, cost_bps: float = DEFAULT_COST_BPS,
    pooled: bool = False,
) -> dict:
    """One staged route: the same total reduction spread over `years` tax years."""
    this_year = _today().year
    steps = []
    total_gain = 0.0
    total_tax = 0.0
    total_cost = 0.0
    tax_known = True
    shortfall = 0.0
    cost_rate = max(0.0, cost_bps) / 10_000.0

    # Split evenly by value across the years. Even splitting is the neutral
    # choice: any cleverer schedule optimises against a rate forecast we do
    # not have, and would be a recommendation wearing a spreadsheet.
    remaining_by_class = {
        leg["asset_class"]: abs(leg["delta_value"]) for leg in reduce_legs
    }
    # One pool per class for the whole route, depleted as the years consume it.
    # Under Section 104 the choice is between securities, not between lots of
    # the same security, so the lots collapse before anything selects from them.
    def _pool_for(asset_class: str) -> list[dict]:
        lots = lots_by_class.get(asset_class, [])
        return _make_pool(_pool_section_104(lots) if pooled else lots)

    pools = {asset_class: _pool_for(asset_class) for asset_class in remaining_by_class}

    for offset in range(years):
        year_selected = []
        for asset_class, total_to_reduce in remaining_by_class.items():
            slice_amount = total_to_reduce / years
            picked = _select_lots_for_reduction(pools[asset_class], slice_amount)
            shortfall += picked["shortfall"]
            for entry in picked["selected"]:
                entry["asset_class"] = asset_class
            year_selected.extend(picked["selected"])

        tax = _tax_for_slice(user_id, year_selected, account_type, residence)
        if tax["estimated_tax"] is None:
            tax_known = False
        else:
            total_tax += tax["estimated_tax"]
        total_gain += tax["gains"]["total_realized"]

        # Costs come off the proceeds, and a staged route pays them again each
        # year. That is the point of showing them: the tax saved by spreading a
        # sale is real, and so is the extra trading it takes to spread it.
        gross_proceeds = sum(s["proceeds"] for s in year_selected)
        step_cost = gross_proceeds * cost_rate
        total_cost += step_cost
        for sale in year_selected:
            sale["transaction_cost"] = round(sale["proceeds"] * cost_rate, 2)
            sale["net_proceeds"] = round(sale["proceeds"] - sale["transaction_cost"], 2)

        steps.append({
            "step_index": offset,
            "tax_year": this_year + offset,
            "sales": year_selected,
            "proceeds": gross_proceeds,
            "transaction_cost": round(step_cost, 2),
            "net_proceeds": round(gross_proceeds - step_cost, 2),
            "realised_gain": tax["gains"]["total_realized"],
            "gains_breakdown": tax["gains"],
            "estimated_tax": tax["estimated_tax"],
            "tax_note": tax["tax_note"],
        })

    gross = sum(s["proceeds"] for s in steps)
    return {
        "years": years,
        "label": "All at once" if years == 1 else f"Spread over {years} years",
        "steps": steps,
        "total_proceeds": gross,
        "total_transaction_cost": round(total_cost, 2),
        "total_net_proceeds": round(gross - total_cost, 2),
        "cost_bps": cost_bps,
        "cost_basis_method": "section_104_pool" if pooled else "lot_selection",
        "total_realised_gain": round(total_gain, 2),
        "total_estimated_tax": round(total_tax, 2) if tax_known else None,
        # What the route actually costs you: tax plus trading, together, which
        # is the only figure that lets one route be compared against another.
        "total_cost_of_route": (
            round(total_tax + total_cost, 2) if tax_known else None
        ),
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
    cost_bps: float = DEFAULT_COST_BPS,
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

        # The policy's single-company limit, the funds (never a single name),
        # and what the funds hold of the largest company (register item 34).
        limit = None
        pooled_symbols: set[str] = set()
        lookthrough: dict[str, float] = {}
        try:
            from . import ips as ips_engine
            statement = ips_engine.get_ips(user_id, plan_id, include_history=False)
            if statement.get("ok"):
                raw = (statement.get("current") or {}).get("single_name_limit_pct")
                limit = float(raw) / 100.0 if raw is not None else None
        except Exception as exc:
            log.warning("compute_path: policy unreadable: %s", exc)
        if limit is not None:
            try:
                from . import position as position_engine
                pooled_symbols = position_engine._pooled_lookup(symbols)
                conc = position_engine.true_concentration(user_id, plan.get("account_id"))
                if conc.get("ok") and conc.get("symbol") and conc.get("via_funds_weight") is not None:
                    lookthrough[str(conc["symbol"]).upper()] = float(conc["via_funds_weight"])
            except Exception as exc:
                log.warning("compute_path: look-through unavailable: %s", exc)

        gap = compute_gap(
            position,
            target["weights"],
            classification,
            single_name_limit=limit,
            position_targets=target.get("position_targets") or {},
            pooled_symbols=pooled_symbols,
            lookthrough=lookthrough,
        )
        if not gap.get("ok"):
            return gap

        if not gap["reduce"]:
            return {
                "ok": True, "engine_version": ENGINE_VERSION, "plan_id": plan_id,
                "gap": gap, "routes": [],
                "already_at_target": True,
                "note": "Nothing needs to be sold to reach this target.",
            }

        residence = plan.get("residence")
        tax_currency = _tax_currency(residence)
        pooled = (residence or "").lower() in ("uk", "gb")

        opened = _open_lots(user_id, plan.get("account_id"), symbols, tax_currency)
        lots = opened["lots"]
        unconvertible = opened["unconvertible"]
        if not lots:
            return {
                "ok": False, "error": "no_lot_history",
                "detail": (
                    "A tax-cost map needs purchase dates and prices. Import your "
                    "transaction history and the routes can be computed; without it "
                    "only the gap above is knowable."
                ),
                "gap": gap,
            }

        classified = classification["classified"]
        lots_by_class = split_name_pools(lots, gap.get("name_reductions") or [], classified)

        years_list = sorted({
            y for y in stage_options if isinstance(y, int) and 1 <= y <= MAX_STAGE_YEARS
        })
        if not years_list:
            return {"ok": False, "error": "no_valid_stage_options", "limit": MAX_STAGE_YEARS}

        routes = [
            _build_route(
                user_id, gap["reduce"], lots_by_class, years, account_type,
                residence=residence, cost_bps=cost_bps, pooled=pooled,
            )
            for years in years_list
        ]

        wash_sales = _wash_sale_risks(
            routes,
            _recent_purchases(
                user_id, plan.get("account_id"), symbols,
                _today() - timedelta(days=WASH_SALE_WINDOW_DAYS),
            ),
            residence,
        )

        # Lots about to change treatment: the single most actionable fact here,
        # and one that is invisible in every rebalancing tool we looked at.
        # A tax date only belongs in this decision when at least one compared
        # route can actually sell that lot. The previous implementation swept
        # every open lot into this list, which could attach an AAPL date to a
        # META-only decision and then persist that unrelated date as a watch
        # condition. Use the union of route sales so the timing evidence keeps
        # the same scope as the route the user is comparing.
        routed_lot_ids = {
            str(sale.get("lot_id"))
            for route in routes
            for step in route.get("steps", [])
            for sale in step.get("sales", [])
            if sale.get("lot_id") is not None
        }
        crossing = [] if pooled else sorted(
            (
                {
                    "symbol": lot["symbol"], "lot_id": lot["lot_id"],
                    "market_value": lot["market_value"],
                    "unrealised_gain": lot["unrealised_gain"],
                    "days_to_long_term": lot["days_to_long_term"],
                    "acquired": lot["acquired"],
                }
                for lot in lots
                if str(lot["lot_id"]) in routed_lot_ids
                and lot["days_to_long_term"] is not None
                and 0 < lot["days_to_long_term"] <= NEAR_LONG_TERM_DAYS
                and lot["unrealised_gain"] > 0
            ),
            key=lambda entry: entry["days_to_long_term"],
        )


        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "plan_id": plan_id,
            "residence": residence,
            "tax_currency": tax_currency,
            "target": target,
            "target_translation": _target_translation(target, residence),
            "gap": gap,
            "routes": routes,
            "already_at_target": False,
            "single_name_limit": limit,
            "lots_approaching_long_term": crossing,
            "wash_sales": wash_sales,
            "cost_assumption": {
                "bps": cost_bps,
                "note": (
                    f"Costs are an assumption, not a measurement: {cost_bps:g} basis "
                    "points per trade, covering commission and half the spread. Your "
                    "broker's real number is the one that matters, and a staged route "
                    "pays this once per step rather than once in total."
                ),
                "excluded": (
                    "Bid-ask spread beyond the half already assumed, market impact, "
                    "stamp duty or transfer taxes, and FX conversion spreads are not "
                    "in this figure."
                ),
            },
            "currency": {
                "tax_currency": tax_currency,
                "converted": sorted({
                    lot["native_currency"] for lot in lots if lot.get("fx_converted")
                }),
                "excluded_lots": unconvertible,
                "note": (
                    "Foreign holdings are restated in your tax currency at the rate "
                    "on the day you bought and the rate today, so a position can be "
                    "flat in its own currency and still carry a gain here."
                ) if any(lot.get("fx_converted") for lot in lots) else None,
                "excluded_note": (
                    f"{len(unconvertible)} lot(s) are left out of every route because "
                    "no exchange rate could be found for the day they were bought. "
                    "Converting only the selling end would produce a gain figure that "
                    "looks right and is not."
                ) if unconvertible else None,
            },
            "cross_border_flags": _cross_border_flags(residence, holdings),
            "measurement_notes": [
                "Tax figures are estimates from your stated residence and rates. "
                "They are not a filing position and do not replace an accountant.",
                (
                    "Every share of a security sits in one pooled cost under "
                    "Section 104, so there are no lots to choose between. The "
                    "ordering below picks between securities, which is a real "
                    "choice, and cannot pick between shares of one, which is not."
                ) if pooled else (
                    "Lots are ordered so each dollar raised carries as little "
                    "realised gain as possible. That is arithmetic about your own "
                    "cost basis."
                ),
                "Routes are shown side by side and deliberately unranked. The "
                "interface compares the computed costs before describing whether "
                "staging lowers explicit tax cost or mainly changes exposure time.",
                "Proceeds are shown gross and net of an assumed trading cost. The "
                "cost is an assumption; the gain figures are not.",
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
                "lots, so every share of a security carries the same gain and "
                "there is nothing to select between."
            ),
            "applied": True,
            "how": (
                "Applied. The routes above pool each security to one averaged cost "
                "before choosing anything, so the ordering picks between securities "
                "rather than between lots."
            ),
            "not_applied": (
                "The same-day and 30-day matching rules that run ahead of the pool "
                "are not modelled. If you have bought the same security in the last "
                "30 days, those shares match first and the pooled figure understates "
                "the gain."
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
            "applied": True,
            "how": (
                "Applied. Cost converts at the rate on the day you bought and value "
                "at the rate today, so the currency move is inside the gain figure "
                "rather than beside it."
            ),
            "not_applied": (
                "The spread your broker charges to convert is not included, and a "
                "lot whose purchase-date rate cannot be found is excluded from the "
                "routes rather than converted at today's."
            ),
            "computed_by": "data.fx_history",
        })
    return flags


# --- One position, on its own --------------------------------------------------
#
# `compute_path` answers "how do I get from here to the target I chose", which
# needs a target. The question that actually stops this customer acting is
# smaller and comes first: *what would it cost me to cut this down?* They know
# their employer stock is too large. What they do not know is the tax bill, and
# not knowing it is why the position is still there.
#
# It reuses the same lot selection and tax arithmetic as the full path, so the
# two cannot disagree — the difference is only that this one needs no target
# and answers in one number.

def _if_waited(
    user_id: str,
    selected: list[dict],
    account_type: str | None,
    residence: str | None,
    trading_cost: float,
    tax_config: dict | None = None,
) -> dict | None:
    """The same sale costed after its near-term lots turn long-term.

    Returns None when no selected lot is short-term and within
    NEAR_LONG_TERM_DAYS of crossing, or when the tax cannot be estimated.
    """
    crossing = [
        s for s in selected
        if s.get("term") == "short"
        and s.get("days_to_long_term") is not None
        and 0 < s["days_to_long_term"] <= NEAR_LONG_TERM_DAYS
    ]
    if not crossing:
        return None
    days = max(int(s["days_to_long_term"]) for s in crossing)
    waited = [
        dict(s, term="long", days_to_long_term=0)
        if s.get("term") == "short" and s.get("days_to_long_term") is not None
        and 0 < s["days_to_long_term"] <= NEAR_LONG_TERM_DAYS
        else s
        for s in selected
    ]
    tax = _tax_for_slice(user_id, waited, account_type, residence=residence, tax_config=tax_config)
    liability = tax.get("estimated_tax")
    if liability is None:
        liability = tax.get("estimated_total_tax")
    if liability is None:
        return None
    return {
        "days": days,
        "lots_crossing": len(crossing),
        "estimated_tax": round(float(liability), 2),
        "total_cost": round(float(liability) + trading_cost, 2),
        "basis": (
            f"{len(crossing)} lot{'s' if len(crossing) != 1 else ''} cross into "
            f"long-term treatment within {days} days; this is the same sale at "
            "today's prices with those lots taxed as long-term."
        ),
    }


def _cost_to_reduce_from_state(
    user_id: str,
    symbol: str,
    to_weight: float,
    *,
    total: float,
    current_value: float,
    current_weight: float,
    lots: list[dict],
    unconvertible: list[dict],
    recent_purchases: dict | None,
    account_type: str | None,
    residence: str | None,
    cost_bps: float,
    tax_ccy: str,
    tax_config: dict | None = None,
) -> dict:
    if to_weight >= current_weight:
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "symbol": symbol,
            "currency": tax_ccy,
            "current_weight": round(current_weight, 6),
            "current_value": round(current_value, 2),
            "to_weight": round(to_weight, 6),
            "nothing_to_do": True,
            "detail": "That is at or above what you already hold, so nothing is sold.",
        }

    if not lots:
        return {
            "ok": False,
            "error": "no_lots",
            "detail": (
                "No purchase history on file for this holding, so the tax on "
                "selling it cannot be computed. Import your transactions to "
                "get this number."
            ),
            "unconvertible": unconvertible,
        }

    # Selling changes the denominator: raising P from a book of T leaves the
    # position at (V-P) of (T-P) only if the proceeds leave the portfolio.
    # They do not — this is a reallocation, so the total stays and the
    # arithmetic is the simple one.
    target_value = to_weight * total
    amount = current_value - target_value

    lots_for_sale = _pool_section_104(lots) if (residence or "").lower() in ("uk", "gb") else lots
    drawn = _select_lots_for_reduction(_make_pool(lots_for_sale), amount)
    tax = _tax_for_slice(user_id, drawn["selected"], account_type, residence=residence, tax_config=tax_config)
    cost = drawn["proceeds"] * (cost_bps / 10000.0)
    estimated_tax = float(tax.get("estimated_tax") or tax.get("estimated_total_tax") or 0.0)

    wash = _wash_sale_risks(
        [{"steps": [{
            "step_index": 0,
            "tax_year": _today().year,
            "sales": drawn["selected"],
        }]}],
        recent_purchases or {},
        residence,
    )

    lots_out = [{
        "acquired": s.get("acquired"),
        "quantity": round(float(s["quantity"]), 4),
        "proceeds": round(float(s["proceeds"]), 2),
        "realised_gain": round(float(s["realised_gain"]), 2),
        "term": s.get("term"),
        "days_to_long_term": s.get("days_to_long_term"),
        "fraction_of_lot": round(float(s.get("fraction_of_lot") or 1.0), 4),
    } for s in drawn["selected"]]

    if_waited = _if_waited(
        user_id, drawn["selected"], account_type, residence, cost, tax_config=tax_config,
    )

    return {
        "ok": True,
        "engine_version": ENGINE_VERSION,
        "symbol": symbol,
        "currency": tax_ccy,
        "current_weight": round(current_weight, 6),
        "current_value": round(current_value, 2),
        "to_weight": round(to_weight, 6),
        "nothing_to_do": False,
        "lots": lots_out,
        "if_waited": if_waited,
        "sell_value": round(drawn["proceeds"], 2),
        "shortfall": round(drawn["shortfall"], 2),
        "realised_gain": round(drawn["realised_gain"], 2),
        "estimated_tax": round(estimated_tax, 2),
        "trading_cost": round(cost, 2),
        "total_cost": round(estimated_tax + cost, 2),
        "cost_per_pound_moved": (
            round((estimated_tax + cost) / drawn["proceeds"], 4)
            if drawn["proceeds"] > 0 else None
        ),
        "lots_used": len(drawn["selected"]),
        "tax_detail": tax,
        "wash_sale_risks": wash,
        "unconvertible_lots": unconvertible,
        "basis": (
            "Lots are drawn cheapest-gain-first, which is the tax-minimising "
            "order. The tax figure is an estimate on this year's realised "
            "gains at your stated residence, not a filing."
        ),
    }


def cost_to_reduce(
    user_id: str,
    symbol: str,
    to_weight: float,
    account_id: str | None = None,
    account_type: str | None = None,
    residence: str | None = None,
    cost_bps: float = DEFAULT_COST_BPS,
) -> dict:
    """What trimming one holding to `to_weight` of the portfolio would cost.

    Always returns {"ok": bool, ...}; never raises.
    """
    try:
        from . import plan as plan_engine

        symbol = (symbol or "").strip().upper()
        if not symbol:
            return {"ok": False, "error": "no_symbol"}
        if not (0.0 <= to_weight < 1.0):
            return {"ok": False, "error": "bad_target_weight"}

        snapshot = plan_engine.build_position_snapshot(user_id, account_id=account_id)
        if not snapshot.get("ok"):
            return snapshot

        holdings = snapshot["holdings"]
        total = float(snapshot["total_value"])
        held = next((h for h in holdings if h["symbol"].upper() == symbol), None)
        if held is None:
            return {"ok": False, "error": "not_held", "symbol": symbol}

        tax_ccy = _tax_currency(residence)
        current_value = float(held["market_value"])
        current_weight = current_value / total if total else 0.0
        opened = _open_lots(user_id, account_id, [symbol], tax_currency=tax_ccy)
        lots = opened.get("lots") or []
        unconvertible = opened.get("unconvertible") or []
        recent = _recent_purchases(
            user_id, account_id, [symbol],
            _today() - timedelta(days=WASH_SALE_WINDOW_DAYS),
        )
        return _cost_to_reduce_from_state(
            user_id, symbol, to_weight,
            total=total,
            current_value=current_value,
            current_weight=current_weight,
            lots=lots,
            unconvertible=unconvertible,
            recent_purchases=recent,
            account_type=account_type,
            residence=residence,
            cost_bps=cost_bps,
            tax_ccy=tax_ccy,
            tax_config=None,
        )
    except Exception as exc:
        log.exception("cost_to_reduce failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _tax_map_weights(current_weight: float, weights: list[float] | None = None) -> list[float]:
    """A stable scan grid at or below the current position weight."""
    raw = weights if weights is not None else list(DEFAULT_TAX_MAP_WEIGHTS)
    if len(raw) > 16:
        raise ValueError("too_many_weights")
    out = [current_weight, 0.0]
    for value in raw:
        try:
            weight = float(value)
        except (TypeError, ValueError):
            raise ValueError("bad_weight") from None
        if not (0.0 <= weight < 1.0):
            raise ValueError("bad_weight")
        if weight <= current_weight + 0.0005:
            out.append(max(0.0, min(weight, current_weight)))
    return sorted({round(weight, 6) for weight in out}, reverse=True)


def _tax_map_data_quality(current_value: float, lots: list[dict], unconvertible: list[dict]) -> dict:
    mapped = sum(max(0.0, float(lot.get("market_value") or 0.0)) for lot in lots)
    unmapped = max(0.0, current_value - mapped)
    overmapped = max(0.0, mapped - current_value)
    coverage = min(1.0, mapped / current_value) if current_value > 0 else 0.0
    status = "pass"
    if not lots:
        status = "missing_lots"
    elif unconvertible or unmapped > max(1.0, current_value * 0.005):
        status = "partial"
    elif overmapped > max(1.0, current_value * 0.02):
        status = "stale_lots"
    return {
        "status": status,
        "holding_value": round(current_value, 2),
        "mapped_lot_value": round(mapped, 2),
        "unmapped_value": round(unmapped, 2),
        "overmapped_value": round(overmapped, 2),
        "lot_coverage": round(coverage, 4),
        "lot_count": len(lots),
        "unconvertible_lots": len(unconvertible),
    }


def _tax_map_point_summary(point: dict, current_weight: float) -> dict:
    moved = max(0.0, (float(current_weight) - float(point.get("to_weight") or 0.0)) * 100.0)
    total_cost = float(point.get("total_cost") or 0.0)
    return {
        "to_weight": point.get("to_weight"),
        "nothing_to_do": bool(point.get("nothing_to_do")),
        "sell_value": point.get("sell_value", 0.0),
        "realised_gain": point.get("realised_gain", 0.0),
        "estimated_tax": point.get("estimated_tax", 0.0),
        "trading_cost": point.get("trading_cost", 0.0),
        "total_cost": point.get("total_cost", 0.0),
        "shortfall": point.get("shortfall", 0.0),
        "lots_used": point.get("lots_used", 0),
        "cost_per_pound_moved": point.get("cost_per_pound_moved"),
        "exposure_points_moved": round(moved, 2),
        "cost_per_weight_point": round(total_cost / moved, 2) if moved > 0 else None,
    }


def tax_cost_map(
    user_id: str,
    symbol: str,
    weights: list[float] | None = None,
    account_id: str | None = None,
    account_type: str | None = None,
    residence: str | None = None,
    cost_bps: float = DEFAULT_COST_BPS,
) -> dict:
    """A position-level map of tax drag across exposure levels.

    This is deliberately an orchestration layer over ``cost_to_reduce``. The
    single point and the visible frontier are therefore the same arithmetic:
    same lot order, same tax engine, same missing-lot treatment.
    """
    try:
        from . import plan as plan_engine

        symbol = (symbol or "").strip().upper()
        if not symbol:
            return {"ok": False, "error": "no_symbol"}

        snapshot = plan_engine.build_position_snapshot(user_id, account_id=account_id)
        if not snapshot.get("ok"):
            return snapshot

        holdings = snapshot["holdings"]
        total = float(snapshot["total_value"])
        held = next((h for h in holdings if h["symbol"].upper() == symbol), None)
        if held is None:
            return {"ok": False, "error": "not_held", "symbol": symbol}

        current_value = float(held["market_value"])
        current_weight = current_value / total if total else 0.0
        try:
            grid = _tax_map_weights(current_weight, weights)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        tax_ccy = _tax_currency(residence)
        tax_config = None
        try:
            from ..tax_engine import get_tax_config
            tax_config = get_tax_config(user_id)
        except Exception as exc:
            log.warning("tax_cost_map: tax config cache unavailable: %s", exc)
        opened = _open_lots(user_id, account_id, [symbol], tax_currency=tax_ccy)
        lots = opened.get("lots") or []
        unconvertible = opened.get("unconvertible") or []
        data_quality = _tax_map_data_quality(current_value, lots, unconvertible)
        recent = _recent_purchases(
            user_id, account_id, [symbol],
            _today() - timedelta(days=WASH_SALE_WINDOW_DAYS),
        )
        if not lots:
            return {
                "ok": False,
                "error": "no_lots",
                "symbol": symbol,
                "currency": tax_ccy,
                "current_weight": round(current_weight, 6),
                "current_value": round(current_value, 2),
                "data_quality": data_quality,
                "detail": (
                    "No purchase history on file for this holding, so the tax "
                    "map cannot be computed. Import transactions to map the "
                    "sale cost across exposure levels."
                ),
                "unconvertible_lots": unconvertible,
            }

        points = []
        for weight in grid:
            if weight >= current_weight - 0.0005:
                point = {
                    "ok": True,
                    "engine_version": ENGINE_VERSION,
                    "symbol": symbol,
                    "currency": tax_ccy,
                    "current_weight": round(current_weight, 6),
                    "current_value": round(current_value, 2),
                    "to_weight": round(current_weight, 6),
                    "nothing_to_do": True,
                    "sell_value": 0.0,
                    "shortfall": 0.0,
                    "realised_gain": 0.0,
                    "estimated_tax": 0.0,
                    "trading_cost": 0.0,
                    "total_cost": 0.0,
                    "cost_per_pound_moved": None,
                    "lots_used": 0,
                    "lots": [],
                    "if_waited": None,
                    "detail": "Current exposure; nothing is sold at this point on the map.",
                }
            else:
                point = _cost_to_reduce_from_state(
                    user_id, symbol, weight,
                    total=total,
                    current_value=current_value,
                    current_weight=current_weight,
                    lots=lots,
                    unconvertible=unconvertible,
                    recent_purchases=recent,
                    account_type=account_type,
                    residence=residence,
                    cost_bps=cost_bps,
                    tax_ccy=tax_ccy,
                    tax_config=tax_config,
                )
                if not point.get("ok"):
                    return {
                        "ok": False,
                        "error": "map_point_failed",
                        "symbol": symbol,
                        "to_weight": round(weight, 6),
                        "detail": point,
                        "data_quality": data_quality,
                    }
            points.append(point)

        frontier = [_tax_map_point_summary(point, current_weight) for point in points]
        deepest = next((point for point in reversed(points) if not point.get("nothing_to_do")), None)
        timing = []
        for point in points:
            waited = point.get("if_waited")
            if not waited:
                continue
            today = float(point.get("total_cost") or 0.0)
            later = float(waited.get("total_cost") or 0.0)
            timing.append({
                "to_weight": point.get("to_weight"),
                "days": waited.get("days"),
                "lots_crossing": waited.get("lots_crossing"),
                "total_cost_today": round(today, 2),
                "total_cost_if_waited": round(later, 2),
                "delta": round(today - later, 2),
                "basis": waited.get("basis"),
            })

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "map_version": "tax_cost_map:v1",
            "symbol": symbol,
            "currency": tax_ccy,
            "current_weight": round(current_weight, 6),
            "current_value": round(current_value, 2),
            "points": points,
            "frontier": frontier,
            "lot_waterfall": (deepest or {}).get("lots") or [],
            "timing_cliffs": timing,
            "data_quality": data_quality,
            "cost_assumption": {
                "basis_points": cost_bps,
                "basis": COST_NOTE.format(bps=cost_bps),
            },
            "basis": (
                "Each row is the same lot-selection and tax calculation run at "
                "a different exposure level. Lots are drawn cheapest-gain-first; "
                "rows are computations, not ranked choices."
            ),
        }
    except Exception as exc:
        log.exception("tax_cost_map failed: %s", exc)
        return {"ok": False, "error": str(exc)}
