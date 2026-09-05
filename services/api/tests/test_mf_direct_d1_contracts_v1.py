from app.fund_policy.mf_direct_d1_contracts_v1 import CONTRACT_CANDIDATES, validate_candidates


def test_contract_candidates_cover_frozen_universe() -> None:
    validate_candidates()
    assert len({row[0] for row in CONTRACT_CANDIDATES}) == 15


def test_rates_are_not_given_unverified_micro_equivalents() -> None:
    rates = [row for row in CONTRACT_CANDIDATES if row[1] == "rates"]
    assert rates
    assert all(row[4] == "standard" for row in rates)
    assert all(row[3] == "CBOT" for row in rates)


def test_ibkr_aliases_are_bound_to_expected_trading_classes() -> None:
    standard_fx = [row for row in CONTRACT_CANDIDATES if row[0] in {"6E", "6J", "6B"} and row[4] == "standard"]
    assert {(row[2], row[5]) for row in standard_fx} == {
        ("EUR", "6E"),
        ("JPY", "6J"),
        ("GBP", "6B"),
    }
    silver = [row for row in CONTRACT_CANDIDATES if row[0] == "SI"]
    assert {(row[2], row[5]) for row in silver} == {("SI", "SI"), ("SI", "SIL")}


def test_unverified_small_corn_alias_is_not_admitted() -> None:
    corn = [row for row in CONTRACT_CANDIDATES if row[0] == "ZC"]
    assert len(corn) == 1
    assert corn[0][4] == "standard"
