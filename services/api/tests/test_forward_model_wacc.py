"""Phase 1A — after-tax, capital-structure-weighted WACC.

Pure-function tests of `forward_model._compute_wacc`. conn=None + supplied
`assumptions` pin risk_free/beta; ERP is monkeypatched (it otherwise opens its
own DB engine), so cost of equity = 0.04 + 1.0*0.055 + 0 = 0.095 deterministically."""
import pytest

from app.engines import forward_model as fm

_ASSUMP = {"wacc_beta": 1.0, "wacc_risk_free": 0.04, "wacc_cost_of_debt": 0.05}
_MCAP = 100e9  # mega-cap → size_premium 0


@pytest.fixture(autouse=True)
def _pin_erp(monkeypatch):
    # _compute_wacc does `from .equity_risk_premium import get_erp_with_fallback`
    # at call time, so patching the module attribute pins the ERP.
    import app.engines.equity_risk_premium as erp_mod
    monkeypatch.setattr(erp_mod, "get_erp_with_fallback", lambda region="us": 0.055)


def _wacc(historical, after_tax, assumptions=_ASSUMP):
    return fm._compute_wacc("X", None, _MCAP, assumptions=assumptions,
                            historical=historical, after_tax_wacc=after_tax)


def test_flag_off_is_cost_of_equity():
    r = _wacc({"total_debt": 50e9, "effective_tax_rate": 0.21}, after_tax=False)
    assert r["wacc_method"] == "cost_of_equity"
    assert abs(r["cost_of_equity"] - 0.095) < 1e-6
    assert abs(r["wacc"] - 0.095) < 1e-6  # clamp(0.095) == 0.095
    assert r["debt_weight"] == 0.0 and r["equity_weight"] == 1.0


def test_after_tax_lowers_wacc_for_levered_name():
    # E=100B, D=50B, Rd=5%, tax=21% → 2/3*0.095 + 1/3*0.05*0.79 = 0.0765
    r = _wacc({"total_debt": 50e9, "effective_tax_rate": 0.21}, after_tax=True)
    assert r["wacc_method"] == "after_tax"
    assert abs(r["debt_weight"] - 1.0 / 3.0) < 1e-3
    assert abs(r["wacc"] - 0.0765) < 1e-4
    assert r["wacc"] < r["cost_of_equity"]  # the point: levered names re-rate up
    assert r["cost_of_debt_used"] == 0.05


def test_no_debt_no_change():
    r = _wacc({"total_debt": 0, "effective_tax_rate": 0.21}, after_tax=True)
    assert r["wacc_method"] == "cost_of_equity"
    assert abs(r["wacc"] - 0.095) < 1e-6
    assert r["debt_weight"] == 0.0


def test_net_cash_no_negative_weight():
    r = _wacc({"total_debt": 0, "cash_and_equivalents": 80e9, "effective_tax_rate": 0.21},
              after_tax=True)
    assert r["debt_weight"] == 0.0
    assert abs(r["wacc"] - 0.095) < 1e-6


def test_cost_of_debt_floored_at_risk_free():
    a = {**_ASSUMP, "wacc_cost_of_debt": 0.001}  # below rf 4%
    r = _wacc({"total_debt": 50e9, "effective_tax_rate": 0.21}, after_tax=True, assumptions=a)
    assert r["cost_of_debt_used"] == 0.04  # floored at rf


def test_explicit_param_overrides_module_flag(monkeypatch):
    monkeypatch.setattr(fm, "DCF_AFTER_TAX_WACC_ENABLED", True)
    r_on = _wacc({"total_debt": 50e9, "effective_tax_rate": 0.21}, after_tax=None)
    assert r_on["wacc_method"] == "after_tax"
    r_off = _wacc({"total_debt": 50e9, "effective_tax_rate": 0.21}, after_tax=False)
    assert r_off["wacc_method"] == "cost_of_equity"
