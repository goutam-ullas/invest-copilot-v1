"""The `ftd_pod` admission flag must apply the REGISTERED criterion, not a weaker one.

WHAT HAPPENED. On 2026-08-03 `backtest()` returned `admit: True` for a book with H1 0.997 and
H2 **-0.063**. The flag read only the full-period Sharpe (0.43) while the registration requires
Sharpe > 0.20 in BOTH OOS halves. `stats()` had already computed H1 and H2; nothing looked at them.

That was the third guard in this pod weaker than its own docstring, after a signal that divided
shares by dollars and a tradability guard that excluded 0.0000% of names. Documentation is not a
control, so the criterion is asserted here.
"""
from __future__ import annotations

import pytest


def _admit(corr_book, sharpe, h1, h2):
    """Calls the REAL rule. An earlier version of this file re-implemented the bar here and
    asserted on backtest's source text -- so a sabotage that reverted the rule still passed,
    because the variable names remained in the source. Test the function, not the prose."""
    from app.evals.ftd_pod import admission_ok
    return admission_ok(corr_book, sharpe, h1, h2)


def test_the_actual_2026_08_03_case_is_rejected():
    """The real numbers. Full-period Sharpe clears the bar; H2 is negative."""
    assert _admit(corr_book=-0.034, sharpe=0.43, h1=0.997, h2=-0.063) is False


def test_a_strong_first_half_cannot_carry_a_weak_second():
    assert _admit(corr_book=0.0, sharpe=1.0, h1=2.0, h2=0.19) is False


def test_both_halves_clearing_admits():
    assert _admit(corr_book=0.1, sharpe=0.5, h1=0.45, h2=0.35) is True


def test_correlation_still_binds():
    assert _admit(corr_book=0.31, sharpe=0.5, h1=0.45, h2=0.35) is False


def test_missing_halves_do_not_default_to_admit():
    """A short series has no H1/H2. Absence must not read as passing."""
    assert _admit(corr_book=0.0, sharpe=0.9, h1=None, h2=None) is False


def test_backtest_uses_the_shared_rule_not_its_own_copy():
    """Two implementations of one bar are free to drift; `backtest` must call `admission_ok`."""
    import inspect

    from app.evals import ftd_pod as fp
    src = inspect.getsource(fp.backtest)
    assert "admission_ok(" in src, "backtest re-implements the admission bar instead of calling it"


def test_extreme_intensity_is_the_reg_sho_derived_value():
    """0.20 was calibrated on the buggy shares/dollars scale and excluded 0.0000% of names."""
    from app.evals import ftd_pod as fp
    assert fp.EXTREME_INTENSITY == pytest.approx(0.0227), (
        "EXTREME_INTENSITY must stay the Reg-SHO-derived value, not a hand-picked constant")
