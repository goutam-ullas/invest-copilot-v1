"""Tests for the workbench.

The backtest arithmetic is the easy part. What these tests defend is the set of
properties that make this tool honest, each of which a well-meaning refactor
could quietly remove: that the bar tightens as you search, that you cannot
register a study after seeing its result, that the out-of-sample split is not
optional, and that a fund whose income we cannot see is refused rather than
priced badly.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.engines.workbench import backtest, multiplicity, preregistration
from app.engines.workbench.backtest import run_backtest
from app.engines.workbench.preregistration import (
    count_family_variants,
    family_key,
    preregister,
    record_run,
)
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(backtest, "get_engine", lambda: eng)
    monkeypatch.setattr(preregistration, "get_engine", lambda: eng)
    return eng


def _seed_instrument(eng, symbol, admitted=True, policy="accumulating", reason=None):
    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO workbench_instrument "
                "(symbol, region, display_name, distribution_policy, admitted, refusal_reason) "
                "VALUES (:s,'us',:n,:p,:a,:r)"
            ),
            {"s": symbol, "n": symbol, "p": policy, "a": admitted, "r": reason},
        )
        conn.commit()


def _seed_prices(eng, symbol, days=800, daily_drift=0.0004, seed=1):
    """Deterministic pseudo-random walk — no Math.random, reproducible."""
    with eng.connect() as conn:
        price = 100.0
        start = date(2020, 1, 1)
        state = seed
        for i in range(days):
            state = (1103515245 * state + 12345) % (2**31)
            shock = ((state / (2**31)) - 0.5) * 0.02
            price *= 1.0 + daily_drift + shock
            conn.execute(
                text(
                    "INSERT INTO market_price_daily (symbol, region, ts, close) "
                    "VALUES (:s,'us',:t,:c)"
                ),
                {"s": symbol, "t": (start + timedelta(days=i)).isoformat(), "c": round(price, 4)},
            )
        conn.commit()


# ------------------------------------------------------- multiplicity


def test_the_bar_tightens_with_every_variant() -> None:
    """The core rail: searching harder must cost you."""
    bars = [multiplicity.holm_threshold(k) for k in range(1, 11)]
    assert bars == sorted(bars, reverse=True)
    assert bars[0] == pytest.approx(0.05)
    assert bars[9] == pytest.approx(0.005)


def test_exhaustion_is_declared_rather_than_endlessly_tightened() -> None:
    assert not multiplicity.is_exhausted(19)
    assert multiplicity.is_exhausted(20)
    assert "unevidenced" in multiplicity.describe_penalty(25)


def test_penalty_is_explained_in_words_a_user_will_read() -> None:
    first = multiplicity.describe_penalty(1)
    twelfth = multiplicity.describe_penalty(12)
    assert "First test" in first
    assert "12 versions" in twelfth and "chance alone" in twelfth


def test_false_positive_arithmetic_is_surfaced() -> None:
    assert multiplicity.expected_false_positives(20) == pytest.approx(1.0)
    # With 14 uncorrected tests, better than even odds one passes on noise.
    assert multiplicity.probability_any_false_positive(14) > 0.5


def test_a_losing_strategy_gets_no_p_value_for_winning() -> None:
    assert multiplicity.one_sided_p_from_t(-2.0, 500) == 1.0
    assert multiplicity.one_sided_p_from_t(0.0, 500) == 1.0
    assert 0 < multiplicity.one_sided_p_from_t(2.0, 500) < 0.05


# ------------------------------------------------------- families


def test_nudging_weights_does_not_reset_the_counter() -> None:
    """Otherwise the correction could be escaped at will."""
    a = family_key({"AAA": 0.6, "BBB": 0.4}, 252)
    b = family_key({"AAA": 0.62, "BBB": 0.38}, 252)
    assert a == b


def test_different_instruments_are_a_different_question() -> None:
    assert family_key({"AAA": 1.0}, 252) != family_key({"BBB": 1.0}, 252)


def test_cadence_is_bucketed_not_exact() -> None:
    assert family_key({"AAA": 1.0}, 252) == family_key({"AAA": 1.0}, 365)
    assert family_key({"AAA": 1.0}, 252) != family_key({"AAA": 1.0}, 21)


def test_an_unknown_family_count_fails_toward_caution(monkeypatch) -> None:
    """A database failure must not be read as 'this is your first attempt'."""
    def boom():
        raise RuntimeError("db gone")

    monkeypatch.setattr(preregistration, "get_engine", boom)
    assert count_family_variants("s", "f") == multiplicity.EXHAUSTION_LIMIT


# ------------------------------------------------------- pre-registration


def test_each_new_variant_increments_and_tightens(db_engine) -> None:
    first = preregister("sess", {"AAA": 0.6, "BBB": 0.4}, 252, "beats cash")
    second = preregister("sess", {"AAA": 0.7, "BBB": 0.3}, 252, "beats cash")
    assert first["variant_index"] == 1 and second["variant_index"] == 2
    assert second["adjusted_threshold"] < first["adjusted_threshold"]


def test_reregistering_the_same_study_is_not_a_new_variant(db_engine) -> None:
    a = preregister("sess", {"AAA": 1.0}, 252, "beats cash")
    b = preregister("sess", {"AAA": 1.0}, 252, "beats cash")
    assert a["study_hash"] == b["study_hash"]
    assert b["variant_index"] == 1


def test_sessions_do_not_pollute_each_other(db_engine) -> None:
    preregister("sess-a", {"AAA": 1.0}, 252, "beats cash")
    other = preregister("sess-b", {"AAA": 1.0}, 252, "beats cash")
    assert other["variant_index"] == 1


def test_a_study_without_a_success_criterion_is_refused(db_engine) -> None:
    """Otherwise any outcome can be declared a success afterwards."""
    assert preregister("sess", {"AAA": 1.0}, 252, "  ")["error"] == "success_criterion_required"


def test_the_cost_of_searching_is_known_before_the_result(db_engine) -> None:
    # Four genuinely distinct variants of one idea. (Re-registering an
    # identical study is deliberately NOT a new variant -- see
    # test_reregistering_the_same_study_is_not_a_new_variant.)
    for tilt in (0.60, 0.65, 0.70, 0.75):
        preregister("sess", {"AAA": tilt, "BBB": round(1 - tilt, 2)}, 252, "beats cash")
    fifth = preregister("sess", {"AAA": 0.80, "BBB": 0.20}, 252, "beats cash")
    # The bar is returned by the seal call itself, before any backtest runs.
    assert fifth["variant_index"] == 5
    assert fifth["adjusted_threshold"] == pytest.approx(0.01)
    assert "explanation" in fifth


# ------------------------------------------------------- the universe


def test_a_distributing_fund_is_refused_by_name(db_engine) -> None:
    """Our history is close-only; pricing it would silently drop the income."""
    _seed_instrument(db_engine, "DIST", admitted=False, policy="distributing",
                     reason="distributing_share_class_income_not_in_price_history")
    _seed_prices(db_engine, "DIST")
    result = run_backtest({"DIST": 1.0})
    assert result["ok"] is False
    assert result["error"] == "instrument_not_admitted"
    assert result["refusals"][0]["symbol"] == "DIST"
    assert "income" in result["hint"]


def test_an_unknown_instrument_is_refused(db_engine) -> None:
    result = run_backtest({"NOPE": 1.0})
    assert result["ok"] is False
    assert result["refusals"][0]["reason"] == "not_in_universe"


# ------------------------------------------------------- the backtest


def test_split_is_enforced_and_both_halves_reported(db_engine) -> None:
    _seed_instrument(db_engine, "ACC")
    _seed_prices(db_engine, "ACC")
    result = run_backtest({"ACC": 1.0})
    assert result["ok"] is True
    assert result["in_sample"]["observations"] > 0
    assert result["out_of_sample"]["observations"] > 0
    # Out-of-sample is strictly later than in-sample.
    assert result["out_of_sample"]["start"] >= result["in_sample"]["end"]


def test_the_gate_is_evaluated_out_of_sample_only(db_engine) -> None:
    _seed_instrument(db_engine, "ACC")
    _seed_prices(db_engine, "ACC")
    result = run_backtest({"ACC": 1.0}, variant_index=1)
    gate = result["gate"]
    expected = multiplicity.one_sided_p_from_t(
        result["out_of_sample"]["t_stat"], result["out_of_sample"]["observations"]
    )
    assert gate["nominal_p"] == pytest.approx(expected, abs=1e-6)


def test_searching_harder_makes_the_same_result_fail(db_engine) -> None:
    """The rail with teeth: identical data, different search history."""
    _seed_instrument(db_engine, "ACC")
    _seed_prices(db_engine, "ACC", daily_drift=0.0009)
    first = run_backtest({"ACC": 1.0}, variant_index=1)
    twelfth = run_backtest({"ACC": 1.0}, variant_index=12)
    assert first["gate"]["nominal_p"] == twelfth["gate"]["nominal_p"]
    assert twelfth["gate"]["adjusted_threshold"] < first["gate"]["adjusted_threshold"]
    if first["gate"]["passed"]:
        assert not twelfth["gate"]["passed"] or twelfth["gate"]["nominal_p"] < 0.05 / 12


def test_weights_must_sum_to_one(db_engine) -> None:
    _seed_instrument(db_engine, "ACC")
    assert run_backtest({"ACC": 0.5})["error"] == "weights_must_sum_to_one"


def test_short_positions_are_not_supported(db_engine) -> None:
    assert run_backtest({"ACC": 1.5, "BBB": -0.5})["error"] == "negative_weights_not_supported"


def test_thin_history_is_refused_rather_than_extrapolated(db_engine) -> None:
    _seed_instrument(db_engine, "ACC")
    _seed_prices(db_engine, "ACC", days=100)
    result = run_backtest({"ACC": 1.0})
    assert result["ok"] is False and result["error"] == "insufficient_common_history"


def test_only_common_trading_days_are_used(db_engine) -> None:
    """A portfolio cannot be valued on a day one leg did not trade."""
    _seed_instrument(db_engine, "ACC")
    _seed_instrument(db_engine, "ACD")
    _seed_prices(db_engine, "ACC", days=800)
    _seed_prices(db_engine, "ACD", days=400, seed=7)
    result = run_backtest({"ACC": 0.5, "ACD": 0.5})
    assert result["ok"] is True
    total = result["in_sample"]["observations"] + result["out_of_sample"]["observations"]
    assert total < 800


def test_caveats_are_always_returned(db_engine) -> None:
    _seed_instrument(db_engine, "ACC")
    _seed_prices(db_engine, "ACC")
    caveats = run_backtest({"ACC": 1.0})["caveats"]
    assert "no_tax" in caveats
    assert "in_sample_figures_are_descriptive_and_carry_no_gate" in caveats


def test_never_raises_on_db_failure(monkeypatch) -> None:
    def boom():
        raise RuntimeError("db gone")

    monkeypatch.setattr(backtest, "get_engine", boom)
    assert run_backtest({"ACC": 1.0})["ok"] is False


# ------------------------------------------------------- the record


def test_runs_are_appended_not_replaced(db_engine) -> None:
    _seed_instrument(db_engine, "ACC")
    _seed_prices(db_engine, "ACC")
    study = preregister("sess", {"ACC": 1.0}, 252, "beats cash")
    for _ in range(3):
        record_run(study["study_id"], run_backtest({"ACC": 1.0}, variant_index=1))
    with db_engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM workbench_run")).scalar()
    assert count == 3
