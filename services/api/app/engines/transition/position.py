"""Position — what you actually own, before anyone talks about targets.

Two jobs, both of which existed as parts and neither of which was assembled.

**Seeding.** The lab opened on a researched preset, which meant somebody
arrived holding a real portfolio and was shown a blank slate. The most
useful comparison in the product — *here is what you have, here is what the
research holds* — was the one it could not make. Everything needed for it
was already here: `path.classify_holdings` maps symbols onto the six
sleeves, `presets.SLEEVE_TO_ASSET` maps sleeves onto the lab's assets. This
joins them.

The honesty property that matters in seeding is coverage. A portfolio with
a symbol nobody can classify has to say so rather than quietly dropping it
and renormalising into a confident wrong answer. Weights returned here are
a share of the *classified* value, and the unclassified remainder is named
and priced so the caller can show what was left out.

**True concentration.** A broker reports what has vested. For someone whose
portfolio is mostly employer equity — the customer this is built for — that
understates their single-name risk by whatever is still vesting, and their
index fund quietly holds more of the same company on top. Three numbers
already computed in three different places, which together make the one
sentence that gets someone to act:

    Your broker says 22%. With unvested grants it is 38%. Your funds hold
    another 3%. Your salary and 41% of your savings are the same bet.

Nothing here recommends anything. It is arithmetic on what someone owns,
and the reason it belongs in the product is that nobody has ever shown
them the total.
"""

from __future__ import annotations

import logging

from . import path as path_engine
from . import plan as plan_engine
from ..lab import presets as lab_presets

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_position:v1"

# Below this, a concentration sentence is not worth interrupting anyone with.
NOTABLE_SINGLE_NAME = 0.10

# Coverage below this makes a seeded mix misleading rather than approximate.
MIN_SEED_COVERAGE = 0.60

# How far down the book to look for a company before giving up. Each step can
# reach the ETF register, and nothing below this is a concentration story.
MAX_CONCENTRATION_SCAN = 15

# The ETF register can call out to a data provider per symbol, so only a few
# symbols the enrichment layer has never seen are ever checked against it.
MAX_REGISTER_LOOKUPS = 5

# How many funds to read constituents for. Each is a query and possibly a
# provider call; the largest few hold essentially all of the lookthrough.
MAX_LOOKTHROUGH_FUNDS = 8


def seed_weights(user_id: str, account_id: str | None = None) -> dict:
    """The user's portfolio, expressed in the lab's asset vocabulary.

    Never raises. Returns {"ok": bool, ...}.
    """
    try:
        snapshot = plan_engine.build_position_snapshot(user_id, account_id=account_id)
        if not snapshot.get("ok"):
            return snapshot

        holdings = snapshot["holdings"]
        total = float(snapshot["total_value"])
        classification = path_engine.classify_holdings([h["symbol"] for h in holdings])
        by_sleeve = classification.get("classified") or {}

        value_by_asset: dict[str, float] = {}
        lines_by_asset: dict[str, list[dict]] = {}
        unclassified: list[dict] = []
        classified_value = 0.0

        for holding in holdings:
            sleeve = by_sleeve.get(holding["symbol"])
            asset = lab_presets.SLEEVE_TO_ASSET.get(sleeve) if sleeve else None
            if asset is None:
                unclassified.append({
                    "symbol": holding["symbol"],
                    "value": round(holding["market_value"], 2),
                    "weight_of_portfolio": round(holding["weight"], 6),
                })
                continue
            value_by_asset[asset] = value_by_asset.get(asset, 0.0) + holding["market_value"]
            classified_value += holding["market_value"]
            # What each class is made of (register item 34): the names behind
            # "global equity 100%", with their weight of the portfolio.
            lines_by_asset.setdefault(asset, []).append({
                "symbol": holding["symbol"], "weight_of_portfolio": round(holding["weight"], 6),
            })

        if classified_value <= 0:
            return {
                "ok": False,
                "error": "nothing_classifiable",
                "detail": (
                    "None of these holdings could be placed in an asset class, so "
                    "there is no mix to start from."
                ),
                "unclassified": unclassified,
            }

        weights = {
            asset: round(value / classified_value, 6)
            for asset, value in sorted(value_by_asset.items(), key=lambda kv: -kv[1])
        }
        coverage = classified_value / total if total else 0.0

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "weights": weights,
            "lines": {a: sorted(v, key=lambda r: -r["weight_of_portfolio"])[:8] for a, v in lines_by_asset.items()},
            "total_value": round(total, 2),
            "classified_value": round(classified_value, 2),
            "coverage": round(coverage, 6),
            "reliable": coverage >= MIN_SEED_COVERAGE,
            "unclassified": sorted(unclassified, key=lambda u: -u["value"]),
            "basis": (
                "Weights are a share of the holdings that could be placed in an "
                "asset class, not of the whole portfolio. Anything unplaced is "
                "listed rather than absorbed."
            ),
            "note": (
                None if coverage >= MIN_SEED_COVERAGE else
                f"Only {coverage * 100:.0f}% of this portfolio could be classified. "
                "Read the starting mix as a sketch."
            ),
        }
    except Exception as exc:
        log.exception("seed_weights failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _pooled_lookup(symbols: list[str]) -> set[str]:
    """Which of these are funds rather than companies.

    One batched enrichment call for the lot: `asset_class` is populated only
    for pooled vehicles, so its presence answers most of the book in a single
    query. `is_etf` is asked only about what is left over, and is capped,
    because it can reach out to a data provider per symbol — which is how the
    first version of this managed to hang a page load on an eight-line
    portfolio.
    """
    pooled: set[str] = set()
    remaining = list(symbols)
    try:
        from ..symbol_enrichment import get_enriched_symbols
        enriched = get_enriched_symbols(list(symbols)) or {}
        for symbol in symbols:
            if path_engine._known((enriched.get(symbol) or {}).get("asset_class")):
                pooled.add(symbol)
        remaining = [s for s in symbols if s not in pooled and s in enriched]
        unknown = [s for s in symbols if s not in enriched]
        remaining = unknown
    except Exception as exc:
        log.warning("_pooled_lookup: enrichment unavailable: %s", exc)

    if remaining:
        try:
            from ..etf_constituents_engine import is_etf
            for symbol in remaining[:MAX_REGISTER_LOOKUPS]:
                if is_etf(symbol):
                    pooled.add(symbol)
        except Exception as exc:
            log.warning("_pooled_lookup: etf register unavailable: %s", exc)
    return pooled


def _largest_company(holdings: list[dict]) -> dict | None:
    """The biggest single *company*, skipping funds.

    A total-market ETF is the largest line in plenty of sensible portfolios and
    is the opposite of a concentration risk. Headlining "38% in VTI" as single-
    name exposure would be alarming and wrong, so pooled vehicles are stepped
    over. The scan is bounded because nothing below the fifteenth line is a
    concentration story.
    """
    scanned = holdings[:MAX_CONCENTRATION_SCAN]
    pooled = _pooled_lookup([h["symbol"] for h in scanned])
    for holding in scanned:
        if holding["symbol"] not in pooled:
            return holding
    return None


def _lookthrough_candidates(holdings: list[dict], symbol: str) -> list[dict]:
    target = symbol.strip().upper()
    candidates = [
        h for h in holdings
        if str(h.get("symbol") or "").strip().upper() != target
    ]
    pooled = _pooled_lookup([str(h["symbol"]).strip().upper() for h in candidates])
    candidates = sorted(
        (h for h in candidates
         if str(h["symbol"]).strip().upper() in pooled),
        key=lambda h: -float(h.get("market_value") or 0.0),
    )[:MAX_LOOKTHROUGH_FUNDS]
    return candidates


def _lookthrough_weight(holdings: list[dict], symbol: str, total: float) -> float | None:
    """How much of `symbol` the funds in this portfolio hold on your behalf.

    Returns None when no fund could be read — which is different from zero and
    must not be rendered as zero.
    """
    try:
        from ..portfolio_overlap import fetch_etf_constituents
    except Exception:
        return None

    target = symbol.strip().upper()

    # Only funds have constituents. Asking the register about operating
    # companies is not merely wasted — `fetch_etf_constituents` falls through to
    # an on-demand provider fetch when it finds no rows, so a 59-holding book of
    # individual stocks made 59 network calls and took half a minute on a
    # surface that renders when the page opens. `_pooled_lookup` answers the
    # whole book in one batched query, and the largest few funds carry
    # essentially all of the lookthrough anyway.
    candidates = _lookthrough_candidates(holdings, target)

    found_any = False
    value = 0.0
    for holding in candidates:
        held = str(holding.get("symbol") or "").strip().upper()
        try:
            constituents = fetch_etf_constituents(held) or []
        except Exception:
            continue
        if not constituents:
            continue
        found_any = True

        # `fetch_etf_constituents` returns {symbol, weight_pct} and weight_pct is
        # a percentage — documented on the function and enforced by the column
        # name. An earlier version of this read `weight`, which does not exist on
        # that row, so every fund silently contributed nothing.
        for row in constituents:
            name = str(row.get("symbol") or row.get("asset") or "").strip().upper()
            if name != target:
                continue
            raw = row.get("weight_pct")
            if raw is None:
                raw = row.get("weight")
            try:
                share = float(raw) / 100.0
            except (TypeError, ValueError):
                continue
            value += float(holding.get("market_value") or 0.0) * share
    if not found_any:
        return None
    return value / total if total else 0.0


def true_concentration(user_id: str, account_id: str | None = None) -> dict:
    """Single-name exposure with the parts a broker statement leaves out.

    Never raises. Returns {"ok": bool, ...}.
    """
    try:
        snapshot = plan_engine.build_position_snapshot(user_id, account_id=account_id)
        if not snapshot.get("ok"):
            return snapshot

        holdings = snapshot["holdings"]
        total = float(snapshot["total_value"])
        if not holdings:
            return {"ok": False, "error": "no_holdings"}

        largest = _largest_company(holdings)
        if largest is None:
            # Every meaningful line is a fund. That is not a failure to measure,
            # it is the answer: this portfolio has no single-company story.
            return {
                "ok": True,
                "engine_version": ENGINE_VERSION,
                "symbol": None,
                "notable": False,
                "all_pooled": True,
                "headline": (
                    "Your largest holdings are funds, so there is no single company "
                    "you are unusually exposed to directly."
                ),
                "basis": (
                    "Concentration here means exposure to one company. A fund is "
                    "many companies, so it is stepped over rather than counted as one."
                ),
            }

        symbol = largest["symbol"]
        broker_weight = float(largest["weight"])

        # Unvested grants — the part the broker cannot see.
        unvested_value = 0.0
        grant_total = total
        try:
            from ..equity_grants import compute_grant_exposure
            exposure = compute_grant_exposure(
                user_id,
                [{"symbol": h["symbol"], "mkt_value": h["market_value"],
                  "qty": h["quantity"], "current_weight": h["weight"]} for h in holdings],
                total,
            )
            if exposure.get("ok"):
                entry = (exposure.get("by_symbol") or {}).get(symbol.upper()) or {}
                unvested_value = float(entry.get("unvested_value") or 0.0)
                grant_total = float(exposure.get("adjusted_total") or total)
        except Exception as exc:
            log.warning("true_concentration: grant exposure unavailable: %s", exc)

        true_weight = (
            (largest["market_value"] + unvested_value) / grant_total
            if grant_total else broker_weight
        )
        via_funds = _lookthrough_weight(holdings, symbol, grant_total)
        lookthrough_status = "available" if via_funds is not None else ("no_funds" if not _lookthrough_candidates(holdings, symbol) else "unavailable")

        combined = true_weight + (via_funds or 0.0)
        parts = [f"Your broker shows {broker_weight * 100:.0f}% in {symbol}"]
        if unvested_value > 0:
            parts.append(f"unvested grants take it to {true_weight * 100:.0f}%")
        if via_funds:
            parts.append(f"your funds hold another {via_funds * 100:.1f}%")

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "symbol": symbol,
            "all_pooled": False,
            "broker_weight": round(broker_weight, 6),
            "unvested_value": round(unvested_value, 2),
            "true_weight": round(true_weight, 6),
            "via_funds_weight": round(via_funds, 6) if via_funds is not None else None,
            "combined_weight": round(combined, 6),
            "notable": combined >= NOTABLE_SINGLE_NAME,
            "understated_by": round(combined - broker_weight, 6),
            "headline": ". ".join(parts) + ".",
            "lookthrough_available": via_funds is not None,
            "lookthrough_status": lookthrough_status,
            "basis": (
                "Broker value plus the unvested share-equivalent of any grants "
                "you have entered, plus what the funds you hold own of the same "
                "company. Options are excluded — they are contingent on strike."
            ),
        }
    except Exception as exc:
        log.exception("true_concentration failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# --- The next step ------------------------------------------------------------
#
# The customer said they want to be disciplined and do not know what that means
# in detail. That is a request for the product to hold the opinion about where
# they are, so they do not have to. There is exactly one next step at any time,
# it is derived rather than stored, and it is the same answer everywhere it is
# asked for.

_STEPS = {
    "import": {
        "step": "import",
        "title": "Bring your portfolio in",
        "why": "Everything else is computed from what you actually hold.",
        "cta": "Import or connect",
    },
    "examine": {
        "step": "examine",
        "title": "Look at what you actually own",
        "why": "Your largest position is bigger than your broker says it is.",
        "cta": "See the concentration",
    },
    "target": {
        "step": "target",
        "title": "Choose what this should be",
        "why": "Start from your own mix and compare it against the researched points.",
        "cta": "Open the lab",
    },
    "policy": {
        "step": "policy",
        "title": "Write down why, and what would change your mind",
        "why": "A target you did not write a reason for is one you will abandon in a drawdown.",
        "cta": "Write the policy",
    },
    "path": {
        "step": "path",
        "title": "See what getting there costs",
        "why": "Lot by lot, after tax — the part that decides whether you actually do it.",
        "cta": "Build the path",
    },
    "review": {
        "step": "review",
        "title": "Your mix has drifted past the band you set",
        "why": "You wrote the band while nothing was happening. That was the point of it.",
        "cta": "Review",
    },
    "hold": {
        "step": "hold",
        "title": "Nothing needs you today",
        "why": "Your mix is inside the band you set and no decision you recorded has expired.",
        "cta": None,
    },
}


def next_step(user_id: str, account_id: str | None = None) -> dict:
    """The single next thing, derived from where this user actually is.

    Never raises; falls back to the first step rather than erroring, because a
    broken guide is worse than a conservative one.
    """
    try:
        snapshot = plan_engine.build_position_snapshot(user_id, account_id=account_id)
        if not snapshot.get("ok"):
            return {"ok": True, "engine_version": ENGINE_VERSION, **_STEPS["import"]}

        plans = plan_engine.list_plans(user_id)
        active = None
        if plans.get("ok"):
            for entry in plans.get("plans") or []:
                if entry.get("archived_at"):
                    continue
                active = entry
                break

        if active is None:
            concentration = true_concentration(user_id, account_id=account_id)
            if concentration.get("ok") and concentration.get("notable"):
                return {
                    "ok": True, "engine_version": ENGINE_VERSION,
                    **_STEPS["examine"],
                    "why": concentration["headline"],
                }
            return {"ok": True, "engine_version": ENGINE_VERSION, **_STEPS["target"]}

        stage = active.get("stage") or "lab"
        if stage == "lab":
            return {"ok": True, "engine_version": ENGINE_VERSION, **_STEPS["policy"]}
        if stage == "target":
            return {"ok": True, "engine_version": ENGINE_VERSION, **_STEPS["path"]}
        return {"ok": True, "engine_version": ENGINE_VERSION, **_STEPS["hold"]}
    except Exception as exc:
        log.warning("next_step failed, falling back: %s", exc)
        return {"ok": True, "engine_version": ENGINE_VERSION, **_STEPS["import"]}
