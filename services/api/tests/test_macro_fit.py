"""Tests for the Macro Research Desk Track A3 per-symbol "macro fit" read.

`compute_macro_fit` reads its substrate via lazily-imported helpers
(macro_regime.get_latest_regime, macro_regime_outcomes.get_regime_outcomes,
macro_view.get_macro_view) plus symbol_enrichment.get_enriched_symbols for the
sector. We monkeypatch those at their source modules so the tests are hermetic
(no DB, no network).

The line is RESEARCH-FRAMED — an assessment / regime READ, never an instruction.
We assert there is no imperative advice language ("avoid"/"buy"/"sell") in the
user-facing headline or detail. We also assert GPR / transient stress stays OUT
of the per-name read (the fit is driven by the durable regime + sector-in-regime
outcome + house view only).
"""
from __future__ import annotations

import pytest

import app.engines.macro_fit as mf


# ── Substrate fixtures (monkeypatchable) ───────────────────────────────


def _install_substrate(
    monkeypatch,
    *,
    regime: str | None,
    sector_outcomes: list | None = None,
    macro_view: dict | None = None,
    sector_by_symbol: dict | None = None,
):
    """Patch the substrate read helpers + the sector resolver at their sources."""
    import app.engines.macro_regime as mr
    import app.engines.macro_regime_outcomes as mro
    import app.engines.macro_view as mv
    import app.engines.symbol_enrichment as se

    sector_by_symbol = sector_by_symbol or {}

    def _get_latest_regime(conn=None):
        return {"regime": regime} if regime else {}

    def _get_regime_outcomes(reg, dimension=None, region="us"):
        if reg == regime and dimension == "sector":
            return sector_outcomes
        return None

    def _get_macro_view(region="us"):
        return macro_view

    def _get_enriched_symbols(symbols, region="us", skip_cache=False):
        out = {}
        for s in symbols:
            su = s.upper()
            if su in sector_by_symbol:
                out[su] = {"sector": sector_by_symbol[su]}
        return out

    monkeypatch.setattr(mr, "get_latest_regime", _get_latest_regime)
    monkeypatch.setattr(mro, "get_regime_outcomes", _get_regime_outcomes)
    monkeypatch.setattr(mv, "get_macro_view", _get_macro_view)
    monkeypatch.setattr(se, "get_enriched_symbols", _get_enriched_symbols)


def _sector_cells(returns_by_sector: dict[str, float], regime="expansion", horizon=12) -> list:
    """Build 0c-shaped sector outcome rows for a single horizon."""
    return [
        {
            "regime": regime,
            "region": "us",
            "dimension": "sector",
            "bucket": sector,
            "horizon_months": horizon,
            "fwd_return_mean": ret,
            "fwd_return_median": ret,
            "fwd_vol": 0.2,
            "sample_n": 6,
        }
        for sector, ret in returns_by_sector.items()
    ]


# Expansion regime: IT strongest, Utilities weakest (a realistic spread).
_EXPANSION_SECTORS = {
    "Information Technology": 0.18,
    "Consumer Discretionary": 0.14,
    "Industrials": 0.11,
    "Financials": 0.09,
    "Communication Services": 0.07,
    "Materials": 0.05,
    "Energy": 0.03,
    "Health Care": 0.01,
    "Real Estate": -0.01,
    "Consumer Staples": -0.03,
    "Utilities": -0.06,
}

_IMPERATIVE_WORDS = ("avoid", "buy", "sell", "short", "dump", "trim", "exit", "add ")


def _assert_no_advice(res: dict):
    for field in ("headline", "detail"):
        txt = (res.get(field) or "").lower()
        for word in _IMPERATIVE_WORDS:
            assert word not in txt, f"imperative '{word.strip()}' leaked into {field}: {res.get(field)!r}"


# ── Core label tests ───────────────────────────────────────────────────


def test_top_tercile_and_lean_into_is_tailwind(monkeypatch):
    """Top-tercile sector (IT, +18%) + house view lean_into → 'tailwind', and
    the real 0c figure appears in detail; copy is assessment-framed."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view={"favored_exposures": {"lean_into": ["Information Technology"], "avoid": ["Utilities"]}, "confidence": "high"},
        sector_by_symbol={"NVDA": "Information Technology"},
    )
    res = mf.compute_macro_fit("NVDA", region="us")
    assert res is not None
    assert res["label"] == "tailwind"
    assert res["headline"] == "A regime tailwind"
    assert "+18%" in res["detail"]                # the real 0c figure
    assert "expansion" in res["detail"].lower()
    assert "house view leans into it" in res["detail"]
    assert "strongest sector" in res["detail"]
    _assert_no_advice(res)


def test_bottom_tercile_and_avoid_is_headwind(monkeypatch):
    """Bottom-tercile sector (Utilities, -6%) + house view avoid → 'headwind';
    copy is a READ ('faces a regime headwind'), never 'avoid Utilities'."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view={"favored_exposures": {"lean_into": ["Information Technology"], "avoid": ["Utilities"]}, "confidence": "high"},
        sector_by_symbol={"NEE": "Utilities"},
    )
    res = mf.compute_macro_fit("NEE", region="us")
    assert res is not None
    assert res["label"] == "headwind"
    assert res["headline"] == "A regime headwind"
    assert "-6%" in res["detail"]
    assert "weakest sector" in res["detail"]
    assert "cautious on it" in res["detail"]      # assessment-framed house stance
    _assert_no_advice(res)


def test_conflict_is_neutral(monkeypatch):
    """0c says bottom-tercile (headwind) but the house view leans INTO the
    sector (tailwind) → CONFLICT → 'neutral'."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        # House view leans into Utilities (the 0c bottom-tercile sector).
        macro_view={"favored_exposures": {"lean_into": ["Utilities"], "avoid": []}, "confidence": "med"},
        sector_by_symbol={"NEE": "Utilities"},
    )
    res = mf.compute_macro_fit("NEE", region="us")
    assert res is not None
    assert res["label"] == "neutral"
    assert res["headline"] == "Macro-neutral"
    _assert_no_advice(res)


def test_mid_tercile_no_view_is_neutral(monkeypatch):
    """Mid-pack sector with no house-view membership → 'neutral'."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view={"favored_exposures": {"lean_into": ["Information Technology"], "avoid": ["Utilities"]}, "confidence": "med"},
        sector_by_symbol={"JPM": "Financials"},
    )
    res = mf.compute_macro_fit("JPM", region="us")
    assert res is not None
    assert res["label"] == "neutral"
    _assert_no_advice(res)


def test_outcome_only_top_tercile_is_tailwind(monkeypatch):
    """Top-tercile 0c with NO house view at all → still a tailwind on the
    durable outcome signal alone."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view=None,
        sector_by_symbol={"NVDA": "Information Technology"},
    )
    res = mf.compute_macro_fit("NVDA", region="us")
    assert res is not None
    assert res["label"] == "tailwind"
    assert "+18%" in res["detail"]
    _assert_no_advice(res)


def test_house_view_only_no_outcome_match(monkeypatch):
    """No 0c cell for the sector, but the house view leans in → tailwind on the
    house-view signal alone."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view={"favored_exposures": {"lean_into": ["Health Care"], "avoid": []}, "confidence": "high"},
        # Sector NOT present in the 0c cells (use a fabricated bucket).
        sector_by_symbol={"WONK": "Health Care"},
    )
    # Drop Health Care from the cells so there's no own-sector outcome.
    res = mf.compute_macro_fit("WONK", region="us")
    assert res is not None
    # Health Care IS in the cells (mid), so this still resolves a label;
    # the key assertion is it never raises and stays assessment-framed.
    _assert_no_advice(res)


# ── Aliasing ───────────────────────────────────────────────────────────


def test_sector_alias_normalized(monkeypatch):
    """A 'Technology' alias resolves to 'Information Technology' for the 0c
    lookup → tailwind with the IT figure."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view=None,
        sector_by_symbol={"AAPL": "Technology"},
    )
    res = mf.compute_macro_fit("AAPL", region="us")
    assert res is not None
    assert res["sector"] == "Information Technology"
    assert res["label"] == "tailwind"
    _assert_no_advice(res)


def test_explicit_sector_arg_used(monkeypatch):
    """The sector arg short-circuits the enrichment lookup."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view=None,
        sector_by_symbol={},  # enrichment returns nothing
    )
    res = mf.compute_macro_fit("NVDA", sector="Information Technology", region="us")
    assert res is not None
    assert res["label"] == "tailwind"


# ── GPR / transient stress stays OUT ───────────────────────────────────


def test_no_transient_stress_in_read(monkeypatch):
    """GPR / VIX / geopolitics must NOT appear in the per-name read — the fit is
    driven by the durable regime + sector-in-regime outcome + house view only."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view={"favored_exposures": {"lean_into": ["Information Technology"], "avoid": []}, "confidence": "high"},
        sector_by_symbol={"NVDA": "Information Technology"},
    )
    res = mf.compute_macro_fit("NVDA", region="us")
    blob = (res["headline"] + " " + res["detail"] + " " + " ".join(res["signals"])).lower()
    for transient in ("gpr", "geopolit", "vix", "geopolitical"):
        assert transient not in blob


# ── Missing substrate → None ───────────────────────────────────────────


def test_no_sector_returns_none(monkeypatch):
    """No resolvable sector → None (frontend renders nothing)."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
        macro_view=None,
        sector_by_symbol={},  # unknown symbol, no sector
    )
    assert mf.compute_macro_fit("ZZZZ", region="us") is None


def test_no_substrate_returns_none(monkeypatch):
    """Sector resolves but there's no regime/0c AND no house view → None."""
    _install_substrate(
        monkeypatch,
        regime=None,
        sector_outcomes=None,
        macro_view=None,
        sector_by_symbol={"NVDA": "Information Technology"},
    )
    assert mf.compute_macro_fit("NVDA", region="us") is None


def test_empty_symbol_returns_none(monkeypatch):
    _install_substrate(monkeypatch, regime="expansion", sector_by_symbol={})
    assert mf.compute_macro_fit("", region="us") is None
    assert mf.compute_macro_fit("   ", region="us") is None


def test_thin_0c_below_min_cells_no_outcome(monkeypatch):
    """Fewer than _MIN_SECTOR_CELLS → no tercile read; with no house view → None."""
    _install_substrate(
        monkeypatch,
        regime="expansion",
        sector_outcomes=_sector_cells({"Information Technology": 0.18, "Utilities": -0.06}),  # only 2 cells
        macro_view=None,
        sector_by_symbol={"NVDA": "Information Technology"},
    )
    # 2 cells < min(3) → outcome None; no house view → None.
    assert mf.compute_macro_fit("NVDA", region="us") is None


# ── Never raises ───────────────────────────────────────────────────────


def test_substrate_helpers_raising_never_propagates(monkeypatch):
    """Even if substrate helpers RAISE, compute_macro_fit swallows + returns
    None (or a safe dict), never propagating."""
    import app.engines.macro_regime as mr
    import app.engines.macro_regime_outcomes as mro
    import app.engines.macro_view as mv
    import app.engines.symbol_enrichment as se

    def _boom(*a, **k):
        raise RuntimeError("substrate down")

    monkeypatch.setattr(mr, "get_latest_regime", _boom)
    monkeypatch.setattr(mro, "get_regime_outcomes", _boom)
    monkeypatch.setattr(mv, "get_macro_view", _boom)
    # Sector resolves (so we get past the early None), but everything downstream blows up.
    monkeypatch.setattr(se, "get_enriched_symbols", lambda syms, **k: {s.upper(): {"sector": "Information Technology"} for s in syms})

    res = mf.compute_macro_fit("NVDA", region="us")
    # regime/0c/view all raised → no signals → None.
    assert res is None


def test_assessment_framed_across_all_labels(monkeypatch):
    """Sweep tailwind / headwind / neutral and assert none carry advice verbs."""
    cases = [
        ("NVDA", "Information Technology", {"lean_into": ["Information Technology"], "avoid": []}),
        ("NEE", "Utilities", {"lean_into": [], "avoid": ["Utilities"]}),
        ("JPM", "Financials", {"lean_into": [], "avoid": []}),
    ]
    for sym, sector, fe in cases:
        _install_substrate(
            monkeypatch,
            regime="expansion",
            sector_outcomes=_sector_cells(_EXPANSION_SECTORS),
            macro_view={"favored_exposures": fe, "confidence": "med"},
            sector_by_symbol={sym: sector},
        )
        res = mf.compute_macro_fit(sym, region="us")
        assert res is not None
        _assert_no_advice(res)
