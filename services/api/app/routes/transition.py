"""Routes for the transition plan and the evidence behind it.

The route layer carries one ordering that the product depends on: **the
target comes from the request body, never from the server.** There is no
endpoint that returns a suggested allocation, no default weights, and no
optimise call. A client that wants a target has to have been given one by
the person using it.

Everything served here passes through ``with_authority`` so the response
states plainly what it is — a computation, not a recommendation, with no
discretionary authority behind it — and ``assert_no_recommendation``
refuses to serve a payload that drifted across that line.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..compliance.perimeter import with_authority
from ..core.user_scope import get_authenticated_user_id
from ..engines.century import allocation as century_allocation
from ..engines.century import returns as century_returns
from ..engines.frontier import custom as frontier_custom
from ..engines.frontier import spine as frontier_spine
from ..engines.lab import backtest as lab_backtest
from ..engines.lab import presets as lab_presets
from ..engines.lab import horizon as lab_horizon
from ..engines.lab import analogue as lab_analogue
from ..engines.lab import dispersion as lab_dispersion
from ..engines.lab import scenario as lab_scenario
from ..engines.lab import shelf as lab_shelf
from ..engines.lab import overlay as lab_overlay
from ..engines.lab import stress as lab_stress
from ..engines.frontier import translation as frontier_translation
from ..engines.transition import path as path_engine
from ..engines.transition import ips as ips_engine
from ..engines.transition import plan as plan_engine
from ..engines.transition import fit as fit_engine
from ..engines.transition import position as position_engine
from ..engines.transition import mirror as mirror_engine
from ..engines.transition import today as today_engine
from ..engines.transition import trigger as trigger_engine

log = logging.getLogger(__name__)

router = APIRouter(prefix="/transition", tags=["transition"])


def _require_feature(user_id: str, feature: str) -> None:
    """403 when a surface that needs an account is reached without one.

    Free during beta — this is about ownership, not payment. The path computes
    routes out of the lots *you* hold; there is nothing to compute for a
    stranger.
    """
    from ..engines.entitlements import feature_denial, has_feature
    if not has_feature(user_id, feature):
        raise HTTPException(status_code=403, detail=feature_denial(feature))


def _served(payload: dict) -> dict:
    """Stamp the authority envelope, refusing anything that reads as advice."""
    return with_authority(payload)


def _or_400(result: dict) -> dict:
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    return _served(result)


# --- The evidence (no plan required) ------------------------------------------

class SketchHolding(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)
    weight: float = Field(..., gt=0, le=1000)


class SketchRequest(BaseModel):
    holdings: list[SketchHolding] = Field(..., min_length=1, max_length=24)


@router.post("/diagnose/sketch")
async def diagnose_sketch_route(payload: SketchRequest = Body(...)) -> dict:
    """Diagnose a portfolio someone typed from memory. No account needed.

    Anonymous on purpose: this is the shortest honest path from arriving to
    learning something true about your own book, and asking for a broker
    connection first inverts that. Deterministic — classification data we
    already hold, no model calls — which is what makes serving it to a
    stranger affordable.
    """
    from ..engines.diagnosis import diagnose_sketch
    result = diagnose_sketch([h.model_dump() for h in payload.holdings])
    return _or_400(result)


@router.get("/evidence/coverage")
async def evidence_coverage() -> dict:
    """What history exists, and what it means. Public shape, no user data."""
    return _served({
        "ok": True,
        "countries": century_returns.available_countries(),
        "series": century_returns.series_definitions(),
        "asset_classes": list(century_returns.INVESTABLE_CLASSES),
        "bases": list(century_returns.BASES),
    })


@router.get("/frontier")
async def frontier() -> dict:
    """The whole risk axis: sleeves, both evidence layers, named episodes."""
    return _or_400(frontier_spine.get_spine())


@router.get("/frontier/{point}")
async def frontier_point(
    point: str,
    residence: str | None = Query(None, max_length=2),
) -> dict:
    """One risk point, optionally translated into what someone could hold."""
    result = frontier_spine.get_point(point)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result)

    # Always translate. What fills a sleeve is a useful answer even with no
    # residence on file — it is the jurisdiction *frictions* that need one, and
    # withholding the whole panel until someone declares a country leaves the
    # most concrete question on the screen unanswered.
    translated = frontier_translation.translate_point(result["point"], residence)
    if translated.get("ok"):
        result["translation"] = translated
        result["translation_error"] = None
    else:
        # A residence we cannot speak for is reported rather than silently
        # downgraded — the frictions are the reason to ask in the first place.
        result["translation"] = frontier_translation.translate_point(result["point"], None)
        result["translation_error"] = translated
    return _served(result)


@router.get("/frontier-scatter")
async def frontier_scatter(
    country: str = Query("USA", max_length=3),
    basis: str = Query("real"),
) -> dict:
    """Risk/return coordinates for every published point, in both layers."""
    return _or_400(frontier_custom.frontier_scatter(country=country, basis=basis))


# --- The strategy lab ---------------------------------------------------------

@router.get("/lab/assets")
async def lab_assets() -> dict:
    """Everything the lab can price, with the span each series actually has."""
    from ..engines.lab.catalog import FAMILY_ORDER, NOT_PRICED

    assets = lab_backtest.list_assets()
    if not assets:
        raise HTTPException(status_code=503, detail={
            "ok": False, "error": "no_assets_ingested",
            "detail": "Run scripts/ingest_lab_series.py to load the instrument history.",
        })
    return _served({
        "ok": True,
        "assets": assets,
        "families": list(FAMILY_ORDER),
        "not_priced": NOT_PRICED,
    })


@router.get("/lab/windows")
async def lab_windows() -> dict:
    """Named stretches worth one click, on both horizons.

    Offered because the interesting windows are exactly the ones a free range
    control makes you hunt for — and because a preset built from a real episode
    is harder to cherry-pick than a round number.
    """
    return _served({
        "ok": True,
        "instruments": lab_backtest.WINDOW_PRESETS,
        "century": lab_horizon.CENTURY_PRESETS,
        "note": (
            "Narrowing a window is the most common way a backtest is made to "
            "flatter a mix, so every result states which named stretches its "
            "range leaves out."
        ),
    })


@router.get("/lab/presets")
async def lab_preset_list() -> dict:
    """The researched points as lab weights — starting points, not answers."""
    return _or_400(lab_presets.all_presets())


class BacktestRequest(BaseModel):
    weights: dict[str, float] = Field(..., description="Asset id to weight; must sum to 1")
    label: str = Field("Your mix", max_length=60)
    include_stress: bool = True
    # A window narrows, never widens: these intersect with what the holdings
    # actually cover rather than replacing it.
    first_month: str | None = Field(None, max_length=7)
    last_month: str | None = Field(None, max_length=7)
    trailing_months: int | None = Field(None, ge=6, le=600)
    # The currency the book is kept in; the Sharpe note names the rate it used.
    book_currency: str | None = Field(None, max_length=3)


@router.post("/lab/backtest")
async def lab_run_backtest(payload: BacktestRequest = Body(...)) -> dict:
    """Measure a mix over the window its own holdings cover."""
    result = lab_backtest.run_backtest(
        payload.weights, label=payload.label,
        first_month=payload.first_month, last_month=payload.last_month,
        trailing_months=payload.trailing_months, book_currency=payload.book_currency,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    if payload.include_stress:
        result["stress"] = lab_stress.run_stress(result.get("monthly_path") or [])
    return _served(result)


# --- Position: what you actually own ------------------------------------------
#
# The three reads a person needs before anyone mentions a target: their mix in
# the lab's own vocabulary, their real single-name exposure, and the one next
# thing to do. All authenticated — there is nothing to compute for a stranger.

@router.get("/position/seed")
async def position_seed(
    account_id: str | None = Query(None),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """The user's portfolio expressed as lab weights — the lab's starting mix."""
    _require_feature(user_id, "transition_path")
    return _or_400(position_engine.seed_weights(user_id, account_id=account_id))


@router.get("/position/concentration")
async def position_concentration(
    account_id: str | None = Query(None),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """Single-name exposure including unvested grants and fund lookthrough."""
    _require_feature(user_id, "transition_path")
    return _or_400(position_engine.true_concentration(user_id, account_id=account_id))


@router.get("/position/next-step")
async def position_next_step(
    account_id: str | None = Query(None),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """The single next thing, derived from where this user actually is."""
    return _served(position_engine.next_step(user_id, account_id=account_id))


# --- Overlays -----------------------------------------------------------------
#
# An overlay is research the fund built, offered for someone else to test. It
# is a dial on a sleeve rather than a twelfth asset, because that is how the
# research measured it. Nothing here is admitted and no dose is selected —
# the payload says so in its own status block rather than in a footnote.

@router.get("/lab/overlays")
async def lab_overlays() -> dict:
    """Every overlay the lab can dose, with what each one is and is not."""
    return _or_400(lab_overlay.list_overlays())


@router.get("/lab/overlay/{overlay_id}")
async def lab_overlay_detail(overlay_id: str) -> dict:
    """One overlay: its active-return record and the measured dose ladder."""
    loaded = lab_overlay.get_overlay()
    if loaded.get("ok") and overlay_id != loaded.get("overlay_id"):
        raise HTTPException(
            status_code=404,
            detail={"error": "unknown_overlay", "supported": [loaded.get("overlay_id")]},
        )
    return _or_400(loaded)


class OverlayRequest(BaseModel):
    weights: dict[str, float] = Field(..., description="Asset id to weight")
    dose: float = Field(..., ge=0.0, le=0.5)
    overlay_id: str = Field("quality_value", max_length=40)


@router.post("/lab/overlay-apply")
async def lab_overlay_apply(payload: OverlayRequest = Body(...)) -> dict:
    """What a dose does to this mix — exposure, measured cell, arithmetic."""
    return _or_400(lab_overlay.apply_overlay(
        payload.weights, payload.dose, overlay_id=payload.overlay_id,
    ))


class LabCompareRequest(BaseModel):
    mixes: list[BacktestRequest] = Field(..., min_length=1, max_length=6)


@router.post("/lab/compare")
async def lab_compare(payload: LabCompareRequest = Body(...)) -> dict:
    """Several mixes, in the order supplied, with no score and no winner."""
    results = []
    for index, mix in enumerate(payload.mixes):
        run = lab_backtest.run_backtest(mix.weights, label=mix.label)
        results.append({"label": mix.label, "position": index, "result": run})

    windows = {
        (r["result"]["window"]["first_month"], r["result"]["window"]["last_month"])
        for r in results if r["result"].get("ok")
    }
    return _served({
        "ok": True,
        "comparisons": results,
        "common_window": len(windows) <= 1,
        "windows_differ_note": (
            None if len(windows) <= 1 else
            "These mixes are measured over different windows, because they hold "
            "series with different histories. Until the windows match, the "
            "figures are not comparable — narrow to the shortest, or drop the "
            "holding that is truncating it."
        ),
        "ranking": None,
        "ranking_note": (
            "Deliberately unranked. Which of these suits you depends on what you "
            "would do in the month the deepest fall happened."
        ),
    })


class HorizonRequest(BaseModel):
    weights: dict[str, float]
    country: str = Field("USA", max_length=3)
    basis: str = Field("real")
    first_year: int | None = Field(None, ge=1870, le=2030)
    last_year: int | None = Field(None, ge=1870, le=2030)


@router.post("/lab/century")
async def lab_century(payload: HorizonRequest = Body(...)) -> dict:
    """The same mix over 150 years, on the three legs that reach back that far."""
    return _or_400(lab_horizon.century_view(
        payload.weights, country=payload.country, basis=payload.basis,
        first_year=payload.first_year, last_year=payload.last_year,
    ))


@router.get("/lab/scenario-templates")
async def lab_scenario_templates() -> dict:
    """Starting shapes, so the blank form is not the only way in."""
    return _served({
        "ok": True,
        "templates": lab_scenario.TEMPLATES,
        "refusals": lab_scenario.REFUSALS,
        "note": (
            "Each template is roughly the shape of a real episode, offered as a "
            "starting point to edit. None of them is a forecast and none carries "
            "a probability."
        ),
    })


class ScenarioRequest(BaseModel):
    weights: dict[str, float]
    shocks: dict[str, float] = Field(default_factory=dict)
    horizon_years: float = Field(1.0, gt=0, le=30)
    inflation: float | None = Field(None, ge=-0.5, le=1.0)
    label: str = Field("Your scenario", max_length=60)
    rates_are_annualised: bool = True
    include_analogue: bool = True


@router.post("/lab/scenario")
async def lab_scenario_run(payload: ScenarioRequest = Body(...)) -> dict:
    """What a mix does *if* the stated returns happen.

    Arithmetic on numbers the caller supplied. Not a forecast, and nothing
    here estimates how likely the scenario is.
    """
    result = lab_scenario.run_scenario(
        payload.weights, payload.shocks,
        horizon_years=payload.horizon_years, inflation=payload.inflation,
        label=payload.label, rates_are_annualised=payload.rates_are_annualised,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    if payload.include_analogue:
        # A hypothetical beside a fact, rather than alone.
        result["historical_analogue"] = lab_scenario.historical_analogue(
            payload.weights, months=max(1, round(payload.horizon_years * 12))
        )
    return _served(result)


class DispersionRequest(BaseModel):
    weights: dict[str, float]
    assumed_annual_return: float = Field(..., ge=-0.5, le=0.5)
    horizon_years: int = Field(10, ge=1, le=30)
    paths: int = Field(2000, ge=200, le=10000)


@router.post("/lab/dispersion")
async def lab_dispersion_run(payload: DispersionRequest = Body(...)) -> dict:
    """The spread of outcomes around a return level the caller supplies.

    The engine contributes only the shape. The historical level is removed
    before resampling, so this is dispersion rather than a forecast.
    """
    return _or_400(lab_dispersion.run_dispersion(
        payload.weights, payload.assumed_annual_return,
        horizon_years=payload.horizon_years, paths=payload.paths,
    ))


class AnalogueRequest(BaseModel):
    weights: dict[str, float]
    field: str = Field("inflation", max_length=24)
    operator: str = Field(">=", max_length=2)
    threshold: float = Field(0.05, ge=-1.0, le=10.0)
    window_years: int = Field(10, ge=1, le=40)
    country: str = Field("USA", max_length=3)


@router.post("/lab/analogue")
async def lab_analogue_run(payload: AnalogueRequest = Body(...)) -> dict:
    """Every stretch in the record that met a condition, and what happened."""
    return _or_400(lab_analogue.find_analogues(
        payload.weights, field=payload.field, operator=payload.operator,
        threshold=payload.threshold, window_years=payload.window_years,
        country=payload.country,
    ))


@router.get("/lab/conditions")
async def lab_conditions() -> dict:
    """Conditions worth searching for, offered so the field is not free-text."""
    return _served({"ok": True, "conditions": lab_analogue.CONDITIONS})


@router.get("/lab/shelf")
async def lab_shelf_list(user_id: str = Depends(get_authenticated_user_id)) -> dict:
    return _or_400(lab_shelf.list_mixes(user_id))


class SaveMixRequest(BaseModel):
    label: str = Field(..., max_length=80)
    weights: dict[str, float]
    note: str | None = Field(None, max_length=500)
    plan_id: int | None = None
    from_preset: str | None = Field(None, max_length=8)


@router.post("/lab/shelf")
async def lab_shelf_save(
    payload: SaveMixRequest = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """Put a mix on the shelf. Cheap, reversible, and means nothing."""
    return _or_400(lab_shelf.save_mix(
        user_id, payload.label, payload.weights, note=payload.note,
        plan_id=payload.plan_id, from_preset=payload.from_preset,
    ))


@router.delete("/lab/shelf/{mix_id}")
async def lab_shelf_remove(
    mix_id: int, user_id: str = Depends(get_authenticated_user_id)
) -> dict:
    return _or_400(lab_shelf.remove_mix(user_id, mix_id))


# --- The policy statement -----------------------------------------------------

@router.get("/plans/{plan_id}/ips")
async def get_ips(
    plan_id: int,
    decision_key: str | None = Query(None, max_length=120),
    decision_id: int | None = Query(None, ge=1),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """A committed decision and the versions of that decision it replaced."""
    _require_feature(user_id, "policy_statement")
    result = ips_engine.get_ips(
        user_id,
        plan_id,
        decision_key=decision_key,
        decision_id=decision_id,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result)
    return _served(result)


@router.get("/plans/{plan_id}/ips/draft")
async def draft_ips(
    plan_id: int, user_id: str = Depends(get_authenticated_user_id)
) -> dict:
    """What the statement would say — restating choices, never proposing them."""
    _require_feature(user_id, "policy_statement")
    return _or_400(ips_engine.draft_ips(user_id, plan_id))


class CommitIpsRequest(BaseModel):
    rationale: str = Field(..., min_length=1, max_length=4000)
    drift_band_pct: float | None = Field(None, ge=0.5, le=25.0)
    # No single company above this share of the portfolio (register item 34).
    single_name_limit_pct: float | None = Field(None, ge=1.0, le=50.0)
    review_cadence: str = Field("annual")
    revisit: list[str] = Field(default_factory=list)
    evidence: dict | None = None


class DecisionStatusRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=32)
    outcome: str | None = Field(None, max_length=32)
    note: str | None = Field(None, max_length=2000)
    decision_id: int | None = Field(None, ge=1)
    decision_key: str | None = Field(None, max_length=120)


@router.post("/plans/{plan_id}/ips")
async def commit_ips(
    plan_id: int,
    payload: CommitIpsRequest = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """Freeze a decision. Supersedes only its own previous version."""
    _require_feature(user_id, "policy_statement")
    return _or_400(ips_engine.commit_ips(
        user_id, plan_id, payload.rationale,
        drift_band_pct=payload.drift_band_pct,
        single_name_limit_pct=payload.single_name_limit_pct,
        review_cadence=payload.review_cadence,
        revisit=payload.revisit,
        evidence=payload.evidence,
    ))


@router.patch("/plans/{plan_id}/ips/status")
async def update_decision_status(
    plan_id: int,
    payload: DecisionStatusRequest = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """Reopen, reaffirm, revise or resolve one Decision Record."""
    _require_feature(user_id, "policy_statement")
    return _or_400(ips_engine.update_decision_status(
        user_id,
        plan_id,
        payload.status,
        outcome=payload.outcome,
        note=payload.note,
        decision_id=payload.decision_id,
        decision_key=payload.decision_key,
    ))


@router.get("/trigger/{symbol}")
async def price_trigger(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """What to put in front of someone before they decide about a price move.

    Not obstruction — the friction is being shown your own previous reasoning
    and asked whether it still holds, which is what the adviser's phone call
    actually does.
    """
    return _or_400(trigger_engine.price_trigger_context(user_id, symbol))


@router.get("/decisions")
async def decision_record(
    region: str = Query("us", max_length=4),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """What you decided, and how it went.

    No hit rate is returned below the sample that could support one — a
    percentage off three decisions is the most confident thing on the screen
    and the least supported.
    """
    return _or_400(mirror_engine.decision_record(user_id, region=region))


@router.get("/today")
async def today_check(
    region: str = Query("us", max_length=4),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """What actually touches this person's money today.

    The best answer is nothing, and `checked` travels with it — an all-clear
    that examined nothing would be reassurance the software has not earned.
    """
    return _or_400(today_engine.daily_check(user_id, region=region))


@router.get("/position/fit/{symbol}")
async def position_symbol_fit(
    symbol: str,
    add_amount: float | None = Query(None, ge=0),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """What this name already is to you, and what more of it would be.

    The join a screener cannot make: the analyst's read on one side, your own
    holdings, fund lookthrough and written policy on the other.
    """
    return _or_400(fit_engine.symbol_fit(user_id, symbol, add_amount=add_amount))


class ReduceCostRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)
    to_weight: float = Field(..., ge=0.0, lt=1.0)
    account_id: str | None = None
    account_type: str | None = None
    residence: str | None = Field(None, max_length=4)


class TaxCostMapRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)
    weights: list[float] | None = Field(None, max_length=16)
    account_id: str | None = None
    account_type: str | None = None
    residence: str | None = Field(None, max_length=4)


@router.post("/position/cost-to-reduce")
async def position_cost_to_reduce(
    payload: ReduceCostRequest = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """What trimming one holding would actually cost, lot by lot.

    The tax path's own front door. `compute_path` needs a target; this needs
    only a position and a number, because "what would it cost me to cut this
    down" is the question that comes first and is the one that stops people
    acting.
    """
    _require_feature(user_id, "transition_path")
    return _or_400(path_engine.cost_to_reduce(
        user_id, payload.symbol, payload.to_weight,
        account_id=payload.account_id,
        account_type=payload.account_type,
        residence=payload.residence,
    ))


@router.post("/position/tax-cost-map")
async def position_tax_cost_map(
    payload: TaxCostMapRequest = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """A lot-backed map of tax drag across possible exposure levels."""
    _require_feature(user_id, "transition_path")
    return _or_400(path_engine.tax_cost_map(
        user_id, payload.symbol,
        weights=payload.weights,
        account_id=payload.account_id,
        account_type=payload.account_type,
        residence=payload.residence,
    ))


@router.get("/plans/{plan_id}/ips/document")
async def ips_document(
    plan_id: int,
    download: bool = Query(False, description="Send as a file rather than JSON"),
    user_id: str = Depends(get_authenticated_user_id),
):
    """The policy statement as a document — the thing worth keeping.

    JSON by default so the app can render it in place; `download=1` returns the
    same markdown as a file, which is the form that survives leaving Dawo.
    """
    _require_feature(user_id, "policy_statement")
    rendered = _or_400(ips_engine.render_markdown(user_id, plan_id))
    if not download:
        return rendered

    from fastapi.responses import Response
    return Response(
        content=rendered["markdown"],
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{rendered["filename"]}"'},
    )


class CustomMixRequest(BaseModel):
    sleeves: dict[str, float] = Field(..., description="Six sleeves; must sum to 1")
    country: str = Field("USA", max_length=3)
    basis: str = Field("real")
    label: str = Field("Your mix", max_length=60)


@router.post("/frontier-custom")
async def frontier_custom_mix(payload: CustomMixRequest = Body(...)) -> dict:
    """A mix the research never ran, on the century series it can be run on.

    The modern layer comes back null by design — it is measured, not modelled,
    and this mix has no measurement.
    """
    return _or_400(frontier_custom.evaluate_custom(
        payload.sleeves, country=payload.country, basis=payload.basis, label=payload.label
    ))


class EvaluateRequest(BaseModel):
    weights: dict[str, float] = Field(..., description="Asset class to weight; must sum to 1")
    country: str = Field("USA", max_length=3)
    basis: str = Field("real", description="'real' or 'nominal'")
    year_min: int | None = None
    year_max: int | None = None


@router.post("/evidence/evaluate")
async def evidence_evaluate(payload: EvaluateRequest = Body(...)) -> dict:
    """What one allocation experienced. The allocation comes from the caller."""
    return _or_400(century_allocation.evaluate_allocation(
        payload.weights, country=payload.country, basis=payload.basis,
        year_min=payload.year_min, year_max=payload.year_max,
    ))


class Candidate(BaseModel):
    label: str = Field(..., max_length=80)
    weights: dict[str, float]


class CompareRequest(BaseModel):
    candidates: list[Candidate] = Field(..., min_length=1, max_length=8)
    country: str = Field("USA", max_length=3)
    basis: str = Field("real")
    year_min: int | None = None
    year_max: int | None = None


@router.post("/evidence/compare")
async def evidence_compare(payload: CompareRequest = Body(...)) -> dict:
    """Several allocations side by side. Returned in the order supplied."""
    return _or_400(century_allocation.compare_allocations(
        [c.model_dump() for c in payload.candidates],
        country=payload.country, basis=payload.basis,
        year_min=payload.year_min, year_max=payload.year_max,
    ))


# --- The plan -----------------------------------------------------------------

@router.get("/plans")
async def list_plans(user_id: str = Depends(get_authenticated_user_id)) -> dict:
    return _or_400(plan_engine.list_plans(user_id))


class CreatePlanRequest(BaseModel):
    account_id: str | None = None
    residence: str | None = Field(None, max_length=2)
    base_currency: str = Field("USD", max_length=3)
    name: str = Field("My strategy", max_length=120)


@router.post("/plans")
async def create_plan(
    payload: CreatePlanRequest = Body(default_factory=CreatePlanRequest),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    return _or_400(plan_engine.create_plan(
        user_id, account_id=payload.account_id, residence=payload.residence,
        base_currency=payload.base_currency, name=payload.name,
    ))


@router.get("/plans/{plan_id}")
async def get_plan(
    plan_id: int, user_id: str = Depends(get_authenticated_user_id)
) -> dict:
    result = plan_engine.get_plan(user_id, plan_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result)
    return _served(result)


class TargetRequest(BaseModel):
    """Either a researched point or a mix of your own — never both invented."""

    risk_point: str | None = Field(None, max_length=4)
    weights: dict[str, float] | None = None
    position_targets: dict[str, float] | None = Field(
        None,
        description="Exact all-in portfolio weights for named holdings; distinct from a portfolio-wide company limit.",
    )
    label: str | None = Field(None, max_length=80)
    rationale: str = Field(..., min_length=1, max_length=4000)


@router.post("/plans/{plan_id}/target")
async def set_target(
    plan_id: int,
    payload: TargetRequest = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """Record the allocation the user chose, with the reason they chose it."""
    return _or_400(plan_engine.set_target(
        user_id, plan_id,
        {
            "risk_point": payload.risk_point,
            "weights": payload.weights,
            "position_targets": payload.position_targets,
            "label": payload.label,
        },
        payload.rationale,
    ))


class StageRequest(BaseModel):
    stage: str


@router.post("/plans/{plan_id}/stage")
async def set_stage(
    plan_id: int,
    payload: StageRequest = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    return _or_400(plan_engine.advance_stage(user_id, plan_id, payload.stage))


@router.delete("/plans/{plan_id}")
async def archive_plan(
    plan_id: int, user_id: str = Depends(get_authenticated_user_id)
) -> dict:
    return _or_400(plan_engine.archive_plan(user_id, plan_id))


# --- The path -----------------------------------------------------------------

@router.get("/plans/{plan_id}/path")
async def get_path(
    plan_id: int,
    years: str = Query("1,2,3", description="Comma-separated staging horizons"),
    account_type: str | None = Query(None),
    user_id: str = Depends(get_authenticated_user_id),
) -> dict:
    """Routes from the current position to the target the user authored."""
    _require_feature(user_id, "transition_path")
    try:
        options = tuple(
            int(part) for part in years.split(",") if part.strip().isdigit()
        )
    except Exception:
        options = path_engine.DEFAULT_STAGE_OPTIONS
    if not options:
        options = path_engine.DEFAULT_STAGE_OPTIONS

    result = path_engine.compute_path(
        user_id, plan_id, stage_options=options, account_type=account_type
    )
    if not result.get("ok"):
        # These are informative refusals — a missing target, unclassified
        # holdings, no lot history — and the body explains what to do next.
        raise HTTPException(status_code=409, detail=result)
    return _served(result)
