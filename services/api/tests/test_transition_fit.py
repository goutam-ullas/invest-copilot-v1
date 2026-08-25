"""What a name would do to *you* — the join that separates an adviser from a
screener.

The failures worth catching are all failures of honesty rather than of
arithmetic: telling someone their funds hold none of a company when the data
was simply unavailable, measuring them against a band they never chose, and
— the expensive one — asking the classifier once per holding.
"""

from __future__ import annotations

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import fit


HOLDINGS = [
    {"symbol": "VOO", "market_value": 60000.0, "weight": 0.60, "quantity": 120.0},
    {"symbol": "NVDA", "market_value": 25000.0, "weight": 0.25, "quantity": 100.0},
    {"symbol": "BND", "market_value": 15000.0, "weight": 0.15, "quantity": 150.0},
]


def _wire(monkeypatch, *, holdings=HOLDINGS, lookthrough=None, policy=None,
          classified=None):
    monkeypatch.setattr(fit.plan_engine, "build_position_snapshot", lambda *a, **k: {
        "ok": True, "holdings": holdings,
        "total_value": sum(h["market_value"] for h in holdings),
        "holding_count": len(holdings),
    })
    monkeypatch.setattr(fit.position_engine, "_lookthrough_weight", lambda *a, **k: lookthrough)
    table = classified if classified is not None else {
        "VOO": "global_equity", "NVDA": "global_equity", "BND": "nominal_bonds",
    }
    calls: list[int] = []
    def classify(symbols):
        calls.append(len(symbols))
        return {"classified": {s: table[s] for s in symbols if s in table},
                "unclassified": [s for s in symbols if s not in table]}
    monkeypatch.setattr(fit.path_engine, "classify_holdings", classify)
    monkeypatch.setattr(fit, "_policy", lambda uid: policy or {"has_policy": False, "reason": "no_plan"})
    return calls


def test_it_reports_what_you_already_own_directly_and_through_funds(monkeypatch):
    _wire(monkeypatch, lookthrough=0.04)
    result = fit.symbol_fit("u1", "NVDA")
    assert result["ok"] is True
    owned = result["already_owned"]
    assert owned["directly"] == pytest.approx(0.25)
    assert owned["through_funds"] == pytest.approx(0.04)
    assert owned["total"] == pytest.approx(0.29)
    assert owned["material"] is True


def test_a_name_you_only_own_through_funds_still_counts(monkeypatch):
    """The most valuable answer this gives: you already have this, via the
    index fund you bought for diversification."""
    _wire(monkeypatch, lookthrough=0.09, classified={
        "VOO": "global_equity", "NVDA": "global_equity", "BND": "nominal_bonds",
        "AVGO": "global_equity",
    })
    result = fit.symbol_fit("u1", "AVGO")
    assert result["already_owned"]["directly"] == 0.0
    assert result["already_owned"]["total"] == pytest.approx(0.09)
    assert result["already_owned"]["material"] is True


def test_an_uncomputable_lookthrough_is_null_not_zero(monkeypatch):
    _wire(monkeypatch, lookthrough=None)
    owned = fit.symbol_fit("u1", "NVDA")["already_owned"]
    assert owned["through_funds"] is None
    assert owned["lookthrough_available"] is False
    assert owned["total"] == pytest.approx(0.25)  # direct only, not direct + 0


def test_no_policy_means_no_band_is_invented(monkeypatch):
    """A threshold nobody chose is not discipline, it is a number the software
    made up and then measured somebody against."""
    _wire(monkeypatch, lookthrough=0.0)
    result = fit.symbol_fit("u1", "NVDA", add_amount=20000.0)
    assert result["policy"]["has_policy"] is False
    assert result["band_breach"] is None
    assert result["if_you_added"] is not None    # the arithmetic still runs


def test_adding_moves_the_denominator_not_the_funds_holdings(monkeypatch):
    """Buying more of a name does not change what your ETF owns — it changes
    what fraction of you the ETF is."""
    _wire(monkeypatch, lookthrough=0.04)
    after = fit.symbol_fit("u1", "NVDA", add_amount=100000.0)["if_you_added"]
    # 25k + 100k of a 200k book.
    assert after["direct_weight"] == pytest.approx(0.625)
    # 4% of 100k = 4,000, now over 200k.
    assert after["via_funds_weight"] == pytest.approx(0.02)


def test_a_purchase_outside_the_band_is_named(monkeypatch):
    _wire(monkeypatch, lookthrough=0.0, policy={
        "has_policy": True, "plan_id": 1,
        "weights": {"global_equity": 0.60, "nominal_bonds": 0.40},
        "drift_band_pct": 5.0,
    })
    breach = fit.symbol_fit("u1", "NVDA", add_amount=50000.0)["band_breach"]
    # Equity is 85k of 100k; adding 50k makes it 135k of 150k = 90%.
    assert breach["weight_after"] == pytest.approx(0.90)
    assert breach["target_weight"] == pytest.approx(0.60)
    assert breach["drift_points"] == pytest.approx(30.0)
    assert breach["outside_band"] is True


def test_a_purchase_inside_the_band_is_not_flagged(monkeypatch):
    _wire(monkeypatch, lookthrough=0.0, policy={
        "has_policy": True, "plan_id": 1,
        "weights": {"global_equity": 0.86, "nominal_bonds": 0.14},
        "drift_band_pct": 5.0,
    })
    breach = fit.symbol_fit("u1", "NVDA", add_amount=1000.0)["band_breach"]
    assert breach["outside_band"] is False


def test_a_policy_without_a_band_reports_drift_but_claims_no_breach(monkeypatch):
    """Knowing the target and not the tolerance is a real state — the drift is
    a fact, whether it is 'too much' is not knowable."""
    _wire(monkeypatch, lookthrough=0.0, policy={
        "has_policy": True, "plan_id": 1,
        "weights": {"global_equity": 0.60}, "drift_band_pct": None,
    })
    breach = fit.symbol_fit("u1", "NVDA", add_amount=50000.0)["band_breach"]
    assert breach["band_points"] is None
    assert breach["outside_band"] is False
    assert breach["drift_points"] > 0


def test_the_classifier_is_called_once_for_the_whole_book(monkeypatch):
    """Per-holding classification is N enrichment round trips on a surface
    that renders on page load."""
    calls = _wire(monkeypatch, lookthrough=0.0, policy={
        "has_policy": True, "plan_id": 1,
        "weights": {"global_equity": 0.60}, "drift_band_pct": 5.0,
    })
    fit.symbol_fit("u1", "NVDA", add_amount=50000.0)
    assert len(calls) == 1
    assert calls[0] == len(HOLDINGS) + 1


# --- The policy read itself ---------------------------------------------------
#
# The tests above stub `_policy` to exercise its callers. These exercise the
# function, because the property that matters — never inventing a target or a
# band the user did not write — lives inside it, and a stub cannot check it.

def _plans(monkeypatch, plans):
    monkeypatch.setattr(fit.plan_engine, "list_plans", lambda uid: {"ok": True, "plans": plans})


def test_policy_with_no_plan_claims_nothing(monkeypatch):
    _plans(monkeypatch, [])
    result = fit._policy("u1")
    assert result["has_policy"] is False
    assert result["reason"] == "no_plan"
    assert "weights" not in result and "drift_band_pct" not in result


def test_policy_with_a_plan_but_no_target_claims_nothing(monkeypatch):
    _plans(monkeypatch, [{"id": 3, "stage": "lab"}])
    monkeypatch.setattr(fit.plan_engine, "get_plan",
                        lambda uid, pid: {"ok": True, "plan": {"target": {}}})
    result = fit._policy("u1")
    assert result["has_policy"] is False
    assert result["reason"] == "no_target"


def test_policy_reads_the_target_and_the_band_the_user_wrote(monkeypatch):
    _plans(monkeypatch, [{"id": 3, "stage": "path"}])
    monkeypatch.setattr(fit.plan_engine, "get_plan", lambda uid, pid: {
        "ok": True, "plan": {"target": {"weights": {"global_equity": 0.6, "cash": 0.4}}}})
    monkeypatch.setattr(fit.ips_engine, "get_ips", lambda *a, **k: {
        "ok": True, "current": {"drift_band_pct": 7.0}})
    result = fit._policy("u1")
    assert result["has_policy"] is True
    assert result["weights"] == {"global_equity": 0.6, "cash": 0.4}
    assert result["drift_band_pct"] == 7.0


def test_a_target_without_a_committed_statement_has_no_band(monkeypatch):
    """Choosing a mix and writing a policy about it are separate acts, and only
    the second one sets a tolerance."""
    _plans(monkeypatch, [{"id": 3, "stage": "target"}])
    monkeypatch.setattr(fit.plan_engine, "get_plan", lambda uid, pid: {
        "ok": True, "plan": {"target": {"weights": {"global_equity": 1.0}}}})
    monkeypatch.setattr(fit.ips_engine, "get_ips", lambda *a, **k: {"ok": False, "error": "no_ips"})
    result = fit._policy("u1")
    assert result["has_policy"] is True
    assert result["drift_band_pct"] is None


def test_archived_plans_are_not_treated_as_policy(monkeypatch):
    _plans(monkeypatch, [{"id": 9, "stage": "path", "archived_at": "2026-01-01"}])
    assert fit._policy("u1")["has_policy"] is False


def test_no_portfolio_says_so_rather_than_erroring(monkeypatch):
    monkeypatch.setattr(fit.plan_engine, "build_position_snapshot",
                        lambda *a, **k: {"ok": False, "error": "no_priced_positions"})
    result = fit.symbol_fit("u1", "NVDA")
    assert result["ok"] is True
    assert result["has_portfolio"] is False
    assert "bring a portfolio in" in result["note"]


def test_a_blank_symbol_is_refused(monkeypatch):
    assert fit.symbol_fit("u1", "  ")["error"] == "no_symbol"


def test_it_never_raises(monkeypatch):
    monkeypatch.setattr(fit.plan_engine, "build_position_snapshot",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert fit.symbol_fit("u1", "NVDA")["ok"] is False


def test_it_does_not_read_as_a_recommendation(monkeypatch):
    _wire(monkeypatch, lookthrough=0.04, policy={
        "has_policy": True, "plan_id": 1,
        "weights": {"global_equity": 0.60}, "drift_band_pct": 5.0,
    })
    assert_no_recommendation(fit.symbol_fit("u1", "NVDA", add_amount=50000.0))
