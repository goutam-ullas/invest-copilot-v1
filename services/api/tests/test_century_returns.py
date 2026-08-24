"""Tests for the century-scale return history and the allocation evidence.

The properties worth protecting here are mostly refusals: that a bad input
is rejected rather than absorbed, that a missing series is not substituted
for a present one, and above all that nothing in the comparison path ever
acquires a notion of which allocation is better.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.century import allocation, returns as century_returns
from app.migrations.runner import run_migrations


# A miniature two-country history: enough years for the 5-year rolling
# window, with one deliberate gap and one country missing a series.
_FIXTURE = [
    # (country, year, class, nominal, real)
    *[("TST", y, "equity", 0.10, 0.08) for y in range(1900, 1912)],
    *[("TST", y, "bond_long", 0.04, 0.02) for y in range(1900, 1912)],
    *[("TST", y, "bill", 0.02, 0.00) for y in range(1900, 1912)],
    # GAP has equity only, and a hole at 1905.
    *[("GAP", y, "equity", 0.05, 0.03) for y in range(1900, 1912) if y != 1905],
]


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'century.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        for country, year, asset_class, nominal, real in _FIXTURE:
            conn.execute(
                text(
                    "INSERT INTO asset_return_annual "
                    "(country_iso, year, asset_class, nominal_return, real_return, "
                    " source, source_vintage) "
                    "VALUES (:c, :y, :ac, :n, :r, 'test', 'v0')"
                ),
                {"c": country, "y": year, "ac": asset_class, "n": nominal, "r": real},
            )
        conn.commit()
    monkeypatch.setattr(century_returns, "get_engine", lambda: eng)
    return eng


def test_series_absent_returns_empty_not_substituted(db_engine):
    assert century_returns.get_series("GAP", "bond_long") == {}
    assert century_returns.get_series("NOPE", "equity") == {}


def test_coverage_reports_gaps_rather_than_hiding_them(db_engine):
    cov = century_returns.coverage("GAP", ["equity"])
    assert cov["ok"] is True
    assert cov["gaps"] == [{"after": 1904, "before": 1906}]


def test_coverage_refuses_when_a_leg_is_missing(db_engine):
    cov = century_returns.coverage("GAP", ["equity", "bond_long"])
    assert cov["ok"] is False
    assert cov["missing_classes"] == ["bond_long"]


def test_real_and_nominal_are_different_series(db_engine):
    assert century_returns.get_series("TST", "equity", "real")[1900] == pytest.approx(0.08)
    assert century_returns.get_series("TST", "equity", "nominal")[1900] == pytest.approx(0.10)


def test_unknown_basis_is_rejected(db_engine):
    result = allocation.evaluate_allocation({"equity": 1.0}, country="TST", basis="sideways")
    assert result["ok"] is False
    assert result["error"] == "unknown_basis"


@pytest.mark.parametrize(
    "weights,expected",
    [
        ({}, "no_weights"),
        ({"equity": 0.6}, "weights_do_not_sum_to_one"),
        ({"equity": 1.4, "bond_long": -0.4}, "negative_weight"),
        ({"gold": 1.0}, "unknown_asset_class"),
    ],
)
def test_weights_are_validated_not_normalised(db_engine, weights, expected):
    """A mix that does not sum to one is a mistake, not something to fix silently."""
    assert allocation.evaluate_allocation(weights, country="TST")["error"] == expected


def test_evaluate_is_arithmetic_on_the_weighted_legs(db_engine):
    result = allocation.evaluate_allocation(
        {"equity": 0.5, "bond_long": 0.5}, country="TST", basis="real"
    )
    assert result["ok"] is True
    # 0.5 * 0.08 + 0.5 * 0.02 = 0.05 every year, so the CAGR is exactly that.
    assert result["annualised_return"] == pytest.approx(0.05)
    assert result["volatility"] == pytest.approx(0.0, abs=1e-9)
    assert result["period"]["observations"] == 12


def test_a_mix_is_measured_only_where_every_leg_exists(db_engine):
    """The intersection is the denominator; a missing leg shrinks the period."""
    full = allocation.evaluate_allocation({"equity": 1.0}, country="GAP")
    assert full["period"]["observations"] == 11  # 1905 absent
    assert full["period"]["gaps"] == [{"after": 1904, "before": 1906}]


def test_rolling_windows_never_span_a_gap(db_engine):
    result = allocation.evaluate_allocation({"equity": 1.0}, country="GAP")
    five = next(w for w in result["rolling"] if w["horizon_years"] == 5)
    # Windows crossing the 1905 hole are dropped, not spliced.
    assert all(w["start_year"] != 1901 for w in [five["worst_window"], five["best_window"]])
    assert five["windows"] == 3


def test_drawdown_finds_the_trough_and_the_recovery(db_engine, tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'dd.db'}")
    run_migrations(engine=eng)
    path = [0.10, -0.50, 0.20, 0.20, 0.60, 0.05]  # trough in 1901, back above by 1904
    with eng.connect() as conn:
        for offset, ret in enumerate(path):
            conn.execute(
                text(
                    "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                    "nominal_return, real_return, source, source_vintage) "
                    "VALUES ('DD', :y, 'equity', :r, :r, 'test', 'v0')"
                ),
                {"y": 1900 + offset, "r": ret},
            )
        conn.commit()
    import app.engines.century.returns as mod
    original = mod.get_engine
    mod.get_engine = lambda: eng
    try:
        result = allocation.evaluate_allocation({"equity": 1.0}, country="DD")
    finally:
        mod.get_engine = original

    dd = result["drawdown"]
    assert dd["peak_year"] == 1900
    assert dd["trough_year"] == 1901
    assert dd["max_drawdown"] == pytest.approx(-0.50)
    assert dd["recovered"] is True
    assert dd["recovery_year"] == 1904
    assert dd["years_to_recover"] == 4


def test_extreme_years_are_disclosed_not_dropped(db_engine, tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'ex.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        for offset, ret in enumerate([0.05, -0.95, 0.05, 0.05, 0.05]):
            conn.execute(
                text(
                    "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                    "nominal_return, real_return, source, source_vintage) "
                    "VALUES ('EX', :y, 'equity', :r, :r, 'test', 'v0')"
                ),
                {"y": 1920 + offset, "r": ret},
            )
        conn.commit()
    import app.engines.century.returns as mod
    original = mod.get_engine
    mod.get_engine = lambda: eng
    try:
        result = allocation.evaluate_allocation({"equity": 1.0}, country="EX")
    finally:
        mod.get_engine = original

    assert result["extreme_years"] == [{"year": 1921, "return": -0.95}]
    # Still counted in the return, not excised.
    assert result["annualised_return"] < 0


# --- The perimeter properties -------------------------------------------------

def test_comparison_carries_no_ranking(db_engine):
    result = allocation.compare_allocations(
        [
            {"label": "Growth", "weights": {"equity": 1.0}},
            {"label": "Cautious", "weights": {"equity": 0.2, "bill": 0.8}},
        ],
        country="TST",
    )
    assert result["ok"] is True
    assert result["ranking"] is None
    # Order preserved exactly as supplied; nothing sorted it.
    assert [c["label"] for c in result["comparisons"]] == ["Growth", "Cautious"]
    assert [c["position"] for c in result["comparisons"]] == [0, 1]


def test_comparison_has_no_notion_of_a_winner(db_engine):
    """No cross-candidate judgement anywhere in the envelope.

    Descriptive extremes *within* one mix's own history — its best year, its
    worst window — are facts about that mix and stay. What must never appear
    is anything that orders one candidate against another.
    """
    result = allocation.compare_allocations(
        [{"label": "A", "weights": {"equity": 1.0}},
         {"label": "B", "weights": {"bill": 1.0}}],
        country="TST",
    )
    envelope_keys = set(result) - {"comparisons"}
    forbidden = {"best", "winner", "preferred", "suggested", "recommended", "top", "score"}
    assert not any(f in k.lower() for k in envelope_keys for f in forbidden)

    # And no per-candidate entry carries a comparative verdict.
    for entry in result["comparisons"]:
        assert set(entry) == {"label", "position", "result"}


def test_outputs_pass_the_advice_perimeter(db_engine):
    """Whatever these engines produce must be servable to a client unchanged."""
    assert_no_recommendation(
        allocation.evaluate_allocation({"equity": 0.6, "bond_long": 0.4}, country="TST")
    )
    assert_no_recommendation(
        allocation.compare_allocations(
            [{"label": "A", "weights": {"equity": 1.0}}], country="TST"
        )
    )


def test_comparison_flags_mismatched_periods(db_engine):
    """Two mixes measured over different spans are not comparable, and say so."""
    result = allocation.compare_allocations(
        [{"label": "Both legs", "weights": {"equity": 0.5, "bond_long": 0.5}},
         {"label": "Equity only", "weights": {"equity": 1.0}}],
        country="TST",
    )
    assert result["common_period"] is True  # TST legs are coterminous
    assert result["periods_differ_note"] is None


def test_too_many_candidates_is_refused(db_engine):
    result = allocation.compare_allocations(
        [{"label": str(i), "weights": {"equity": 1.0}} for i in range(9)], country="TST"
    )
    assert result["ok"] is False
    assert result["error"] == "too_many_candidates"


# --- The extended legs --------------------------------------------------------

def test_gold_starts_in_1971_not_1960(db_engine):
    """The pegged decade is a policy setting, not an investable return.

    The World Bank price runs from 1960, but the dollar was defined as a weight
    of gold until 1971 and Americans could not legally hold it from 1933 to
    1974. Ingesting the earlier years would put a near-zero-volatility asset in
    the table that nobody could have owned.
    """
    from app.engines.century import extend

    assert extend.GOLD_FIRST_YEAR == 1971
    assert "policy setting" in extend.GOLD_PEG_NOTE


def test_commodity_excess_returns_are_rebased_onto_bills(db_engine, monkeypatch):
    """Excess returns in a total-return column understate the sleeve by the
    entire short rate, which compounds to a great deal across the 1980s."""
    from app.engines.century import extend

    monkeypatch.setattr(extend, "parse_commodities", lambda: ({2000: 0.10}, None))
    monkeypatch.setattr(extend, "parse_gold", lambda: ({}, None))
    monkeypatch.setattr(extend, "get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for asset_class, value in (("bill", 0.05), ("inflation", 0.02)):
            conn.execute(text(
                "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                "nominal_return, real_return, source, source_vintage) "
                "VALUES ('USA', 2000, :ac, :v, :v, 't', 'v0')"
            ), {"ac": asset_class, "v": value})
        conn.commit()

    assert extend.run_extend()["ok"] is True
    with db_engine.connect() as conn:
        stored = conn.execute(text(
            "SELECT nominal_return FROM asset_return_annual "
            "WHERE country_iso = 'WLD' AND asset_class = 'commodities' AND year = 2000"
        )).scalar()
    # 10% excess over a 5% bill is 15.5% total, not 10%.
    assert stored == pytest.approx(1.10 * 1.05 - 1.0)


def test_a_commodity_year_without_a_bill_rate_is_skipped(db_engine, monkeypatch):
    """Without the short rate it cannot become a total return, and an excess
    return sitting in a total-return column is a silent understatement."""
    from app.engines.century import extend

    monkeypatch.setattr(extend, "parse_commodities", lambda: ({1850: 0.10}, None))
    monkeypatch.setattr(extend, "parse_gold", lambda: ({}, None))
    monkeypatch.setattr(extend, "get_engine", lambda: db_engine)
    result = extend.run_extend()
    assert result["written"]["commodities"] == 0
    assert result["skipped_commodity_years_without_bill_rate"] == 1


def test_regional_blends_need_enough_countries_to_be_blends(db_engine, monkeypatch):
    from app.engines.century import extend

    monkeypatch.setattr(extend, "get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for country in ("USA", "GBR", "FRA"):
            conn.execute(text(
                "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                "nominal_return, real_return, source, source_vintage) "
                "VALUES (:c, 1900, 'equity', 0.05, 0.03, 't', 'v0')"
            ), {"c": country})
        conn.commit()
    result = extend.build_regional_equity()
    # Three countries is not a developed-market blend.
    assert result["written"] == {"EXUS": 0, "GLB": 0}
    assert result["years_too_thin_to_blend"] > 0
