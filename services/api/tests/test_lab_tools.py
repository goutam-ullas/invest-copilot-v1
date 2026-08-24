"""Tests for the strategy-lab copilot tools.

The tools exist so the copilot can read the mix on screen and change it.
Two properties carry most of the weight: an adjustment always names where
the weight came from, and nothing here proposes a mix.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines import lab_tools
from app.engines.lab import backtest as lab_backtest
from app.migrations.runner import run_migrations


def _months(start_year: int, count: int) -> list[str]:
    out, y, m = [], start_year, 1
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'tools.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        for asset, family, months, ret in (
            ("global_equity", "Equity", _months(2016, 120), 0.01),
            ("nominal_bonds", "Bonds", _months(2016, 120), 0.002),
            ("gold", "Real assets", _months(2016, 120), 0.004),
            ("cash", "Cash", _months(2016, 120), 0.001),
            ("managed_futures", "Alternatives", _months(2025, 12), 0.02),
        ):
            conn.execute(text(
                "INSERT INTO lab_asset (asset_id, label, family, first_month, last_month, "
                "observations, is_cash) VALUES (:a, :l, :f, :fm, :lm, :n, :c)"
            ), {
                "a": asset, "l": asset.replace("_", " ").title(), "f": family,
                "fm": months[0], "lm": months[-1], "n": len(months),
                "c": 1 if asset == "cash" else 0,
            })
            for m in months:
                conn.execute(text(
                    "INSERT INTO lab_asset_return_monthly (asset_id, month, total_return) "
                    "VALUES (:a, :m, :r)"
                ), {"a": asset, "m": m, "r": ret})
        conn.commit()
    monkeypatch.setattr(lab_backtest, "get_engine", lambda: eng)
    return eng


# --- The funding rule ---------------------------------------------------------

def test_an_adjustment_names_where_the_weight_came_from(db_engine):
    """Silently rebalancing changes a decision the user thought they made."""
    result = lab_tools.lab_adjust_mix({
        "weights": {"global_equity": 60, "nominal_bonds": 30, "cash": 10},
        "changes": {"gold": 10},
    })
    assert result["ok"] is True
    assert result["funded_from"] == "global_equity"
    assert "10.0 points from global_equity" in result["funded_note"]
    assert result["weights_pct"]["global_equity"] == pytest.approx(50.0)
    assert sum(result["weights"].values()) == pytest.approx(1.0)


def test_an_explicit_funding_source_is_honoured(db_engine):
    result = lab_tools.lab_adjust_mix({
        "weights": {"global_equity": 60, "nominal_bonds": 30, "cash": 10},
        "changes": {"gold": 5},
        "fund_from": "cash",
    })
    assert result["funded_from"] == "cash"
    assert result["weights_pct"]["cash"] == pytest.approx(5.0)
    assert result["weights_pct"]["global_equity"] == pytest.approx(60.0)


def test_a_funding_source_too_small_is_refused_not_forced_negative(db_engine):
    result = lab_tools.lab_adjust_mix({
        "weights": {"global_equity": 60, "nominal_bonds": 30, "cash": 10},
        "changes": {"gold": 40},
        "fund_from": "cash",
    })
    assert result["ok"] is False
    assert result["error"] == "funding_source_too_small"
    assert "cash holds 10%" in result["detail"]


def test_changing_every_holding_leaves_nothing_to_fund_from(db_engine):
    result = lab_tools.lab_adjust_mix({
        "weights": {"global_equity": 60, "cash": 40},
        "changes": {"global_equity": 10, "cash": 10},
    })
    assert result["ok"] is False
    assert result["error"] == "nothing_to_fund_from"


def test_an_unknown_asset_is_refused(db_engine):
    result = lab_tools.lab_adjust_mix({
        "weights": {"global_equity": 100}, "changes": {"tulips": 10},
    })
    assert result["error"] == "unknown_asset"


def test_percentages_and_fractions_both_work(db_engine):
    as_pct = lab_tools.lab_backtest_mix({"weights": {"global_equity": 60, "nominal_bonds": 40}})
    as_frac = lab_tools.lab_backtest_mix({"weights": {"global_equity": 0.6, "nominal_bonds": 0.4}})
    assert as_pct["annualised_return"] == pytest.approx(as_frac["annualised_return"])


# --- The window explainer -----------------------------------------------------

def test_the_window_explainer_shows_what_dropping_the_limiter_recovers(db_engine):
    """The useful half of the answer: not just why it is short, but the cost."""
    result = lab_tools.lab_explain_window({
        "weights": {"global_equity": 50, "managed_futures": 10, "nominal_bonds": 40},
    })
    assert result["ok"] is True
    assert result["limited_by"] == "managed_futures"
    assert result["window"]["months"] == 12
    assert result["without_the_limiter"]["months"] == 120
    # The remainder is rescaled to a real allocation, not left summing to 0.9.
    assert sum(result["without_the_limiter"]["weights"].values()) == pytest.approx(1.0)


def test_the_window_explainer_on_a_mix_with_nothing_to_drop(db_engine):
    result = lab_tools.lab_explain_window({"weights": {"global_equity": 100}})
    assert result["ok"] is True
    assert result["without_the_limiter"] is None


# --- Shelf and compare --------------------------------------------------------

def test_saving_requires_a_signed_in_user(db_engine):
    assert lab_tools.lab_save({"label": "x", "weights": {"cash": 100}})["error"] == "not_signed_in"


def test_comparing_needs_two_mixes(db_engine):
    assert lab_tools.lab_compare({"mixes": [{"weights": {"cash": 100}}]})["error"] == "need_two_mixes"


def test_comparison_is_unranked_and_flags_mismatched_windows(db_engine):
    result = lab_tools.lab_compare({"mixes": [
        {"label": "Long", "weights": {"global_equity": 60, "nominal_bonds": 40}},
        {"label": "Short", "weights": {"managed_futures": 20, "global_equity": 80}},
    ]})
    assert result["ranking"] is None
    assert [c["label"] for c in result["comparisons"]] == ["Long", "Short"]
    assert result["common_window"] is False
    assert "not comparable" in result["windows_differ_note"]


# --- Registration and perimeter -----------------------------------------------

def test_every_lab_tool_is_registered():
    """The whole surface, so a tool added without registration is caught."""
    from app.engines.copilot_tools import TOOLS

    names = {t["name"] for t in TOOLS if t["name"].startswith("lab_")}
    assert names == {
        # read
        "lab_asset_catalog", "lab_list_shelf",
        # measure
        "lab_backtest_mix", "lab_century_mix", "lab_stress_mix", "lab_compare_mixes",
        # change
        "lab_adjust_mix", "lab_save_mix",
        # explain
        "lab_explain_window",
        # forward
        "lab_run_scenario", "lab_scenario_templates",
        "lab_dispersion_range", "lab_find_analogues",
    }


def test_the_registry_calls_them_with_its_own_convention(db_engine):
    """handler(params, user_id=...) — a single dict, not keyword arguments.

    Getting this wrong does not fail at import: the tool registers fine and
    only breaks when the copilot actually calls it.
    """
    from app.engines.copilot_tools import run_tool

    envelope = run_tool("lab_backtest_mix", {"weights": {"global_equity": 100}})
    assert envelope["ok"] is True
    assert envelope["result"]["ok"] is True


def test_no_lab_tool_description_offers_to_pick_a_mix():
    """The tools execute instructions and report consequences."""
    from app.engines.copilot_tools import TOOLS

    forbidden = ("recommend", "best mix", "optimal", "should hold", "we suggest")
    for tool in TOOLS:
        if not tool["name"].startswith("lab_"):
            continue
        text_blob = tool["description"].lower()
        for phrase in forbidden:
            assert phrase not in text_blob, f"{tool['name']}: {phrase}"


def test_tool_output_passes_the_advice_perimeter(db_engine):
    assert_no_recommendation(lab_tools.lab_backtest_mix({"weights": {"global_equity": 100}}))
    assert_no_recommendation(lab_tools.lab_adjust_mix({
        "weights": {"global_equity": 60, "cash": 40}, "changes": {"gold": 5},
    }))
