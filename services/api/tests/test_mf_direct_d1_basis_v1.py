import pandas as pd
import pytest

from app.fund_policy.mf_direct_d1_basis_v1 import annual_risk_from_fixed_dv01, negative_yield_price_proxy


def test_negative_yield_proxy_moves_opposite_to_yields() -> None:
    result = negative_yield_price_proxy(pd.Series([4.0, 4.1, 3.9]), duration=2.0)
    assert result.iloc[1] < result.iloc[0]
    assert result.iloc[2] > result.iloc[1]


def test_fixed_dv01_risk_uses_basis_point_changes() -> None:
    yields = pd.Series([4.00, 4.01, 3.99, 4.02])
    changes = yields.diff().dropna() * 100.0
    expected = changes.std(ddof=1) * (252 ** 0.5) * 10.0 / 1.25
    assert annual_risk_from_fixed_dv01(yields, dv01_usd=10.0, usd_per_eur=1.25) == pytest.approx(expected)
