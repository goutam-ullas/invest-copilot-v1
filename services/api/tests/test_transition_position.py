"""Position: seeding the lab from a real portfolio, and the concentration
number a broker statement understates.

The failures worth catching here are not crashes. They are a seeded mix that
silently drops what it could not classify — producing a confident wrong
starting point — and a concentration figure that reads as complete when the
lookthrough could not actually be computed.
"""

from __future__ import annotations

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import position


@pytest.fixture
def holdings():
    return [
        {"symbol": "ACME", "market_value": 40000.0, "weight": 0.40, "quantity": 400.0},
        {"symbol": "VOO", "market_value": 35000.0, "weight": 0.35, "quantity": 70.0},
        {"symbol": "BND", "market_value": 15000.0, "weight": 0.15, "quantity": 150.0},
        {"symbol": "GLD", "market_value": 10000.0, "weight": 0.10, "quantity": 50.0},
    ]


def _snapshot(holdings):
    return {
        "ok": True, "holdings": holdings,
        "total_value": sum(h["market_value"] for h in holdings),
        "holding_count": len(holdings),
    }


def _patch(monkeypatch, holdings, classified, grants=None, lookthrough=None, pooled=()):
    monkeypatch.setattr(position, "_pooled_lookup", lambda syms: {s for s in syms if s in set(pooled)})
    monkeypatch.setattr(position.plan_engine, "build_position_snapshot",
                        lambda *a, **k: _snapshot(holdings))
    monkeypatch.setattr(position.path_engine, "classify_holdings",
                        lambda syms: {"classified": classified,
                                      "unclassified": [s for s in syms if s not in classified]})
    monkeypatch.setattr(position, "_lookthrough_weight", lambda *a, **k: lookthrough)
    if grants is not None:
        import app.engines.equity_grants as eg
        monkeypatch.setattr(eg, "compute_grant_exposure", lambda *a, **k: grants)


# --- Seeding ------------------------------------------------------------------

def test_a_portfolio_becomes_lab_weights(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {
        "ACME": "global_equity", "VOO": "global_equity",
        "BND": "nominal_bonds", "GLD": "gold",
    })
    result = position.seed_weights("u1")
    assert result["ok"] is True
    assert result["weights"] == {"global_equity": 0.75, "nominal_bonds": 0.15, "gold": 0.10}
    assert result["coverage"] == 1.0
    assert result["reliable"] is True


def test_the_seeded_weights_sum_to_one(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {
        "ACME": "global_equity", "VOO": "global_equity",
        "BND": "nominal_bonds", "GLD": "gold",
    })
    weights = position.seed_weights("u1")["weights"]
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-6)


def test_unclassified_holdings_are_named_and_priced_not_dropped(monkeypatch, holdings):
    """The failure this prevents: a mix that quietly excludes 10% of someone's
    money and presents the remainder as their portfolio."""
    _patch(monkeypatch, holdings, {
        "ACME": "global_equity", "VOO": "global_equity", "BND": "nominal_bonds",
    })  # GLD unclassified
    result = position.seed_weights("u1")
    assert result["ok"] is True
    assert [u["symbol"] for u in result["unclassified"]] == ["GLD"]
    assert result["unclassified"][0]["value"] == 10000.0
    assert result["coverage"] == pytest.approx(0.90)
    # And the weights are a share of what WAS classified — the two totals differ,
    # and both are on the payload so a caller can show the gap rather than hide it.
    assert sum(result["weights"].values()) == pytest.approx(1.0, abs=1e-6)
    assert result["classified_value"] == 90000.0
    assert result["total_value"] == 100000.0
    assert result["classified_value"] < result["total_value"]


def test_poor_coverage_is_flagged_rather_than_served_confidently(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {"BND": "nominal_bonds"})  # 15% of the book
    result = position.seed_weights("u1")
    assert result["ok"] is True
    assert result["reliable"] is False
    assert result["note"] and "sketch" in result["note"]


def test_nothing_classifiable_refuses_rather_than_inventing_a_mix(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {})
    result = position.seed_weights("u1")
    assert result["ok"] is False
    assert result["error"] == "nothing_classifiable"


def test_an_empty_portfolio_passes_the_snapshot_error_through(monkeypatch):
    monkeypatch.setattr(position.plan_engine, "build_position_snapshot",
                        lambda *a, **k: {"ok": False, "error": "no_priced_positions"})
    assert position.seed_weights("u1")["error"] == "no_priced_positions"


# --- True concentration -------------------------------------------------------

def test_unvested_grants_raise_the_concentration_above_the_broker_figure(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {}, grants={
        "ok": True, "by_symbol": {"ACME": {"unvested_value": 30000.0}},
        "adjusted_total": 130000.0,
    }, lookthrough=None)
    result = position.true_concentration("u1")
    assert result["ok"] is True
    assert result["symbol"] == "ACME"
    assert result["broker_weight"] == pytest.approx(0.40)
    # 40k held + 30k unvested over a 130k adjusted total.
    assert result["true_weight"] == pytest.approx(70000 / 130000)
    assert result["understated_by"] > 0
    assert "unvested" in result["headline"]


def test_lookthrough_that_could_not_be_computed_is_null_not_zero(monkeypatch, holdings):
    """Reporting 0% when no fund could be read tells the user their index fund
    holds none of their employer — which is a claim, and possibly false."""
    _patch(monkeypatch, holdings, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 100000.0},
           lookthrough=None)
    result = position.true_concentration("u1")
    assert result["via_funds_weight"] is None
    assert result["lookthrough_available"] is False
    assert "funds hold" not in result["headline"]


def test_lookthrough_is_added_when_it_is_known(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 100000.0},
           lookthrough=0.03)
    result = position.true_concentration("u1")
    assert result["via_funds_weight"] == pytest.approx(0.03)
    assert result["combined_weight"] == pytest.approx(0.43)
    assert "funds hold another" in result["headline"]


def test_a_fund_is_never_headlined_as_single_name_concentration(monkeypatch):
    """The bug this pins, found on a real portfolio: the largest line was VTI —
    a total-market fund, the opposite of concentrated — and it was reported as
    "38% in VTI" with a warning tone. Concentration means one company."""
    book = [
        {"symbol": "VTI", "market_value": 400000.0, "weight": 0.40, "quantity": 1.0},
        {"symbol": "VXUS", "market_value": 200000.0, "weight": 0.20, "quantity": 1.0},
        {"symbol": "CCJ", "market_value": 150000.0, "weight": 0.15, "quantity": 1.0},
    ]
    _patch(monkeypatch, book, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 1000000.0},
           lookthrough=None, pooled=("VTI", "VXUS"))
    result = position.true_concentration("u1")
    assert result["symbol"] == "CCJ"
    assert result["broker_weight"] == pytest.approx(0.15)


def test_a_portfolio_of_only_funds_says_so_rather_than_picking_one(monkeypatch):
    book = [
        {"symbol": "VTI", "market_value": 600000.0, "weight": 0.60, "quantity": 1.0},
        {"symbol": "BND", "market_value": 400000.0, "weight": 0.40, "quantity": 1.0},
    ]
    _patch(monkeypatch, book, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 1000000.0},
           lookthrough=None, pooled=("VTI", "BND"))
    result = position.true_concentration("u1")
    assert result["ok"] is True
    assert result["all_pooled"] is True
    assert result["symbol"] is None
    assert result["notable"] is False


def test_the_company_scan_is_bounded(monkeypatch):
    """Each pooled check can reach the ETF register, so a 200-fund book must not
    walk the whole thing."""
    book = [{"symbol": f"F{i}", "market_value": 1000.0, "weight": 0.005, "quantity": 1.0}
            for i in range(200)]
    seen: list[str] = []
    def spy(syms):
        seen.extend(syms)
        return set(syms)
    monkeypatch.setattr(position, "_pooled_lookup", spy)
    monkeypatch.setattr(position.plan_engine, "build_position_snapshot",
                        lambda *a, **k: _snapshot(book))
    result = position.true_concentration("u1")
    assert result["all_pooled"] is True
    assert len(seen) == position.MAX_CONCENTRATION_SCAN


def test_the_etf_register_is_only_asked_about_symbols_enrichment_never_saw(monkeypatch):
    """The register can call a data provider per symbol. The first version asked
    it about every line and hung an eight-holding portfolio."""
    import app.engines.symbol_enrichment as se
    import app.engines.etf_constituents_engine as ec
    known = {f"K{i}": {"asset_class": "equity"} for i in range(10)}
    asked: list[str] = []
    monkeypatch.setattr(se, "get_enriched_symbols", lambda syms: {s: known[s] for s in syms if s in known})
    monkeypatch.setattr(ec, "is_etf", lambda sym: (asked.append(sym), False)[1])

    symbols = list(known) + [f"U{i}" for i in range(20)]
    position._pooled_lookup(symbols)
    # Nothing enrichment answered is re-asked, and the leftovers are capped.
    assert not any(a.startswith("K") for a in asked)
    assert len(asked) == position.MAX_REGISTER_LOOKUPS


def test_pooled_lookup_uses_enrichment_asset_class_as_the_fund_signal(monkeypatch):
    import app.engines.symbol_enrichment as se
    import app.engines.etf_constituents_engine as ec
    monkeypatch.setattr(se, "get_enriched_symbols", lambda syms: {
        "VTI": {"asset_class": "equity"},      # populated => pooled
        "NVDA": {"asset_class": None},         # a company
    })
    monkeypatch.setattr(ec, "is_etf", lambda sym: False)
    assert position._pooled_lookup(["VTI", "NVDA"]) == {"VTI"}


def test_a_diversified_portfolio_is_not_flagged(monkeypatch):
    flat = [{"symbol": f"S{i}", "market_value": 5000.0, "weight": 0.05, "quantity": 10.0}
            for i in range(20)]
    _patch(monkeypatch, flat, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 100000.0},
           lookthrough=None)
    assert position.true_concentration("u1")["notable"] is False


# --- The lookthrough itself ---------------------------------------------------
#
# The tests above stub `_lookthrough_weight` to exercise its callers. These
# exercise the function, because its whole job is a distinction — unknown
# versus zero — that a stub cannot check.

def _funds(monkeypatch, table):
    """Wire the constituent register, and declare which symbols are funds.

    `_pooled_lookup` is stubbed rather than left live: the lookthrough now asks
    it which holdings are worth querying, and a test that let it reach the real
    enrichment layer would be both slow and dependent on warehouse contents.
    """
    import app.engines.portfolio_overlap as po
    monkeypatch.setattr(po, "fetch_etf_constituents", lambda sym: table.get(sym, []))
    monkeypatch.setattr(position, "_pooled_lookup",
                        lambda syms: {s for s in syms if s in table})


def test_lookthrough_returns_none_when_no_fund_can_be_read(monkeypatch, holdings):
    _funds(monkeypatch, {})
    assert position._lookthrough_weight(holdings, "ACME", 100000.0) is None


def test_lookthrough_returns_zero_when_funds_are_read_and_hold_none(monkeypatch, holdings):
    """Read a fund, find no ACME: zero is now a real finding, not an absence."""
    _funds(monkeypatch, {"VOO": [{"symbol": "MSFT", "weight_pct": 7.0}]})
    assert position._lookthrough_weight(holdings, "ACME", 100000.0) == 0.0


def test_lookthrough_reads_weight_pct_as_a_percentage(monkeypatch, holdings):
    """The contract is {symbol, weight_pct} and weight_pct is a percentage.
    Reading the wrong field, or treating it as a fraction, silently returns
    zero or a figure 100x too large — both of which look plausible on screen."""
    # VOO is 35,000 of a 100,000 book; 2% of it in ACME is 700 → 0.7%.
    _funds(monkeypatch, {"VOO": [{"symbol": "ACME", "weight_pct": 2.0}]})
    assert position._lookthrough_weight(holdings, "ACME", 100000.0) == pytest.approx(0.007)


def test_lookthrough_does_not_count_the_direct_holding_again(monkeypatch, holdings):
    """ACME is held directly. If it also resolved as its own 'fund' the 40%
    would be counted twice and the headline would double-charge them."""
    _funds(monkeypatch, {"ACME": [{"symbol": "ACME", "weight_pct": 100.0}],
                         "VOO": [{"symbol": "ACME", "weight_pct": 1.0}]})
    # Only VOO contributes: 35,000 x 1% = 350 → 0.35%.
    assert position._lookthrough_weight(holdings, "ACME", 100000.0) == pytest.approx(0.0035)


def test_a_fund_that_raises_does_not_sink_the_lookthrough(monkeypatch, holdings):
    import app.engines.portfolio_overlap as po
    def flaky(sym):
        if sym == "BND":
            raise RuntimeError("provider down")
        return [{"symbol": "ACME", "weight_pct": 1.0}] if sym == "VOO" else []
    monkeypatch.setattr(po, "fetch_etf_constituents", flaky)
    assert position._lookthrough_weight(holdings, "ACME", 100000.0) == pytest.approx(0.0035)


def test_only_funds_are_queried_for_constituents(monkeypatch, holdings):
    """The bug this pins, measured in production at 29.5 seconds: the
    lookthrough asked the constituent register about every holding, including
    individual stocks. That register falls through to an on-demand provider
    fetch when it finds no rows, so a 59-line book of single names made 59
    network calls on a surface that renders at page load."""
    import app.engines.portfolio_overlap as po
    asked: list[str] = []
    monkeypatch.setattr(po, "fetch_etf_constituents",
                        lambda sym: (asked.append(sym), [{"symbol": "ACME", "weight_pct": 1.0}])[1])
    monkeypatch.setattr(position, "_pooled_lookup", lambda syms: {"VOO"})
    position._lookthrough_weight(holdings, "ACME", 100000.0)
    assert asked == ["VOO"]          # not BND, not GLD, and never ACME itself


def test_the_number_of_funds_queried_is_capped(monkeypatch):
    book = [{"symbol": f"F{i}", "market_value": float(100 - i), "weight": 0.01, "quantity": 1.0}
            for i in range(40)]
    import app.engines.portfolio_overlap as po
    asked: list[str] = []
    monkeypatch.setattr(po, "fetch_etf_constituents", lambda sym: (asked.append(sym), [])[1])
    monkeypatch.setattr(position, "_pooled_lookup", lambda syms: set(syms))
    position._lookthrough_weight(book, "ACME", 100000.0)
    assert len(asked) == position.MAX_LOOKTHROUGH_FUNDS
    # And it spends them on the largest funds, which carry the exposure.
    assert asked[0] == "F0"


# --- The next step ------------------------------------------------------------

def test_no_portfolio_means_import(monkeypatch):
    monkeypatch.setattr(position.plan_engine, "build_position_snapshot",
                        lambda *a, **k: {"ok": False, "error": "no_priced_positions"})
    assert position.next_step("u1")["step"] == "import"


def test_a_concentrated_portfolio_with_no_plan_is_sent_to_look_at_it(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 100000.0},
           lookthrough=None)
    monkeypatch.setattr(position.plan_engine, "list_plans", lambda *a, **k: {"ok": True, "plans": []})
    step = position.next_step("u1")
    assert step["step"] == "examine"
    assert "ACME" in step["why"]          # the reason is their own number


def test_stages_advance_the_step(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 100000.0},
           lookthrough=None)
    for stage, expected in (("lab", "policy"), ("target", "path"), ("path", "hold")):
        monkeypatch.setattr(position.plan_engine, "list_plans",
                            lambda *a, s=stage, **k: {"ok": True, "plans": [{"stage": s}]})
        assert position.next_step("u1")["step"] == expected


def test_archived_plans_are_skipped(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {}, grants={"ok": True, "by_symbol": {}, "adjusted_total": 100000.0},
           lookthrough=None)
    monkeypatch.setattr(position.plan_engine, "list_plans", lambda *a, **k: {
        "ok": True, "plans": [{"stage": "path", "archived_at": "2026-01-01"}]})
    assert position.next_step("u1")["step"] == "examine"


def test_next_step_never_raises(monkeypatch):
    def boom(*a, **k): raise RuntimeError("db down")
    monkeypatch.setattr(position.plan_engine, "build_position_snapshot", boom)
    step = position.next_step("u1")
    assert step["ok"] is True and step["step"] == "import"


# --- Perimeter ----------------------------------------------------------------

def test_no_payload_reads_as_a_recommendation(monkeypatch, holdings):
    _patch(monkeypatch, holdings, {"ACME": "global_equity", "BND": "nominal_bonds"},
           grants={"ok": True, "by_symbol": {}, "adjusted_total": 100000.0}, lookthrough=0.02)
    monkeypatch.setattr(position.plan_engine, "list_plans", lambda *a, **k: {"ok": True, "plans": []})
    assert_no_recommendation(position.seed_weights("u1"))
    assert_no_recommendation(position.true_concentration("u1"))
    assert_no_recommendation(position.next_step("u1"))
