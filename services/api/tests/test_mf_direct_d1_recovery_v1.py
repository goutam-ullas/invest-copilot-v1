from app.fund_policy.mf_direct_d1_recovery_v1 import RECOVERY_CANDIDATES, validate_recovery_candidates


def test_recovery_scope_is_bounded() -> None:
    validate_recovery_candidates()
    assert len(RECOVERY_CANDIDATES) == 7
    assert {row[0] for row in RECOVERY_CANDIDATES} == {"ZT", "ZF", "ZN", "ZB", "ZC"}


def test_yield_candidates_are_not_relabelled_as_price_futures() -> None:
    yields = [row for row in RECOVERY_CANDIDATES if row[5] == "yield_inverse_candidate"]
    assert {row[2] for row in yields} == {"2YY", "5YY", "10Y", "30Y"}


def test_micro_ultra_basis_is_explicit() -> None:
    micros = [row for row in RECOVERY_CANDIDATES if row[2] in {"MTN", "MWN"}]
    assert all(row[5] == "micro_ultra_price_basis_candidate" for row in micros)
