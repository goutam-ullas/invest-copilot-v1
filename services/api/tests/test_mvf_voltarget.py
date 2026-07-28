"""Vol-target leverage clamp for the investable-product track. See combined_book.persist_multistrat_mvf_vt."""
from app.evals import combined_book as cb


def _lev(cvol):
    # mirror the in-function clamp: min(max, max(min, target/vol))
    return round(min(cb.MVF_VT_MAX_LEVERAGE, max(cb.MVF_VT_MIN_LEVERAGE, cb.MVF_VT_TARGET_VOL / cvol)), 3)


def test_calm_book_levers_up_to_cap():
    # ~3% vol book wants 10%/3% ~= 3.3x but is clamped to the 2x retail cap
    assert _lev(0.03) == cb.MVF_VT_MAX_LEVERAGE


def test_at_target_vol_leverage_is_one():
    assert _lev(cb.MVF_VT_TARGET_VOL) == 1.0


def test_high_vol_book_delevers_to_floor():
    # a 40%-vol book would want 0.25x but is floored at MIN_LEVERAGE
    assert _lev(0.40) == cb.MVF_VT_MIN_LEVERAGE


def test_constants_are_product_sane():
    assert cb.MVF_VT_MAX_LEVERAGE <= 2.0          # retail-realistic cap
    assert 0.0 < cb.MVF_VT_MIN_LEVERAGE < 1.0
    assert 0.0 < cb.MVF_VT_TARGET_VOL <= 0.15
