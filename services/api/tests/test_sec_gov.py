"""Tests for app.integrations.sec_gov — specifically the XBRL fundamentals
helper used as a mid-tier fallback by assumption_calibrator."""

from __future__ import annotations

import pytest

from app.integrations import sec_gov


# ---------------------------------------------------------------------------
# Helpers — build minimal companyfacts payloads
# ---------------------------------------------------------------------------


def _make_facts(
    revenues: list[tuple[str, float]] | None = None,
    op_income: list[tuple[str, float]] | None = None,
    da: list[tuple[str, float]] | None = None,
) -> dict:
    """Build a minimal SEC companyfacts dict shaped like the real API.

    Each input is a list of (end_date, value) tuples. Each value is emitted
    as a full-year FY/USD entry with start date 1 year before end so the
    period-length filter accepts it. Missing lists omit the concept entirely."""
    from datetime import date as _date, timedelta as _td

    def _mk_start(end_iso: str) -> str:
        try:
            d = _date.fromisoformat(end_iso)
            return (d - _td(days=365)).isoformat()
        except ValueError:
            return end_iso  # still emitted; period filter may reject

    us_gaap: dict = {}
    for concept, points in (
        ("Revenues", revenues),
        ("OperatingIncomeLoss", op_income),
        ("DepreciationDepletionAndAmortization", da),
    ):
        if points is None:
            continue
        us_gaap[concept] = {
            "units": {
                "USD": [
                    {
                        "start": _mk_start(end),
                        "end": end,
                        "val": val,
                        "fp": "FY",
                        "form": "10-K",
                    }
                    for end, val in points
                ],
            },
        }
    return {"facts": {"us-gaap": us_gaap}}


# ---------------------------------------------------------------------------
# get_xbrl_fundamentals — main entry point
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_get_xbrl_fundamentals_returns_none_for_unknown_ticker(monkeypatch):
    """Non-US filers (tickers not in SEC's ticker.json) return None without
    any HTTP call to companyfacts."""
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: None)

    calls: dict = {"companyfacts": 0}
    def _fail_if_called(cik):
        calls["companyfacts"] += 1
        raise AssertionError("companyfacts must not be called for unknown ticker")
    monkeypatch.setattr(sec_gov, "_fetch_xbrl_companyfacts", _fail_if_called)

    result = sec_gov.get_xbrl_fundamentals("BABA")
    assert result is None
    assert calls["companyfacts"] == 0


@pytest.mark.unit
def test_get_xbrl_fundamentals_computes_cagr_and_margin(monkeypatch):
    """Canned 4-year companyfacts payload produces a correct 3Y CAGR and
    EBITDA margin (OpInc + D&A) / Revenue for the most recent FY."""
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: "0000000001")

    facts = _make_facts(
        # 4 years of revenue: 1000 → 1331 (doubles over 3Y → CAGR ≈ 10%)
        revenues=[
            ("2022-12-31", 1000.0),
            ("2023-12-31", 1100.0),
            ("2024-12-31", 1210.0),
            ("2025-12-31", 1331.0),
        ],
        # Latest operating income 200 + D&A 100 → EBITDA margin (200+100)/1331 ≈ 0.2254
        op_income=[
            ("2022-12-31", 150.0),
            ("2023-12-31", 170.0),
            ("2024-12-31", 185.0),
            ("2025-12-31", 200.0),
        ],
        da=[
            ("2022-12-31", 80.0),
            ("2023-12-31", 85.0),
            ("2024-12-31", 92.0),
            ("2025-12-31", 100.0),
        ],
    )
    monkeypatch.setattr(sec_gov, "_fetch_xbrl_companyfacts", lambda cik: facts)

    result = sec_gov.get_xbrl_fundamentals("TEST")
    assert result is not None
    # (1331/1000) ** (1/3) - 1 = 0.10 exactly
    assert result["rev_cagr_3y"] == pytest.approx(0.10, abs=1e-6)
    # (200 + 100) / 1331 = 0.22539...
    assert result["ebitda_margin"] == pytest.approx((200 + 100) / 1331, abs=1e-6)


@pytest.mark.unit
def test_get_xbrl_fundamentals_missing_concept_returns_partial(monkeypatch):
    """When revenue + operating income are present but D&A is missing,
    rev_cagr computes but ebitda_margin is None."""
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: "0000000002")

    facts = _make_facts(
        revenues=[
            ("2022-12-31", 1000.0),
            ("2023-12-31", 1100.0),
            ("2024-12-31", 1210.0),
            ("2025-12-31", 1331.0),
        ],
        op_income=[
            ("2022-12-31", 150.0),
            ("2023-12-31", 170.0),
            ("2024-12-31", 185.0),
            ("2025-12-31", 200.0),
        ],
        # No D&A concept at all
        da=None,
    )
    monkeypatch.setattr(sec_gov, "_fetch_xbrl_companyfacts", lambda cik: facts)

    result = sec_gov.get_xbrl_fundamentals("TEST")
    assert result is not None
    assert result["rev_cagr_3y"] == pytest.approx(0.10, abs=1e-6)
    assert result["ebitda_margin"] is None


@pytest.mark.unit
def test_get_xbrl_fundamentals_returns_none_when_both_metrics_miss(monkeypatch):
    """When neither metric can be computed (e.g., insufficient revenue history
    and no operating income), return None to signal fall-through."""
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: "0000000003")

    # Only 2 years of revenue → CAGR fails (needs 4). No op_income → margin fails.
    facts = _make_facts(
        revenues=[
            ("2024-12-31", 1100.0),
            ("2025-12-31", 1210.0),
        ],
    )
    monkeypatch.setattr(sec_gov, "_fetch_xbrl_companyfacts", lambda cik: facts)

    result = sec_gov.get_xbrl_fundamentals("TEST")
    assert result is None


@pytest.mark.unit
def test_get_xbrl_fundamentals_handles_network_failure(monkeypatch):
    """When companyfacts fetch returns None (HTTP error), gracefully return None."""
    monkeypatch.setattr(sec_gov, "ticker_to_cik", lambda t: "0000000004")
    monkeypatch.setattr(sec_gov, "_fetch_xbrl_companyfacts", lambda cik: None)

    result = sec_gov.get_xbrl_fundamentals("AAPL")
    assert result is None


# ---------------------------------------------------------------------------
# Internal computation helpers — guard against data-quality regressions
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_compute_rev_cagr_3y_rejects_implausible_growth():
    """CAGR above 50% is clipped to None as a data error — real 3Y revenue
    CAGR that high is rare and the primary enrichment path handles those
    hypergrowth cases. Fallback tier should be conservative."""
    # ~80% CAGR → rejected (100 → 600 in 3Y)
    series = [("2022", 100.0), ("2023", 200.0), ("2024", 400.0), ("2025", 600.0)]
    assert sec_gov._compute_rev_cagr_3y(series) is None


@pytest.mark.unit
def test_compute_rev_cagr_3y_rejects_short_series():
    series = [("2023", 100.0), ("2024", 110.0), ("2025", 121.0)]  # only 3 points
    assert sec_gov._compute_rev_cagr_3y(series) is None


@pytest.mark.unit
def test_xbrl_annual_series_prefers_first_concept_with_data():
    """When multiple concepts are provided, _xbrl_annual_series returns the
    first one that has data (matching SEC's preferred-concept pattern)."""
    facts = {
        "facts": {
            "us-gaap": {
                # First concept has no USD unit → skip
                "Revenues": {
                    "units": {"EUR": [{"start": "2024-01-01", "end": "2024-12-31", "val": 500, "fp": "FY"}]}
                },
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {"USD": [{"start": "2024-01-01", "end": "2024-12-31", "val": 600, "fp": "FY"}]}
                },
            }
        }
    }
    series = sec_gov._xbrl_annual_series(
        facts, ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]
    )
    # The helper picks USD preferentially inside a concept, but takes the first
    # concept that has any units — so Revenues (EUR) wins here.
    assert series == [("2024-12-31", 500.0)]


@pytest.mark.unit
def test_xbrl_annual_series_filters_quarterly_fy_tagged_entries():
    """Some filers (AMT, for example) tag quarterly values with fp=FY.
    The period-length filter must reject these so they don't poison CAGR."""
    facts = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            # Quarterly — 91 days — rejected
                            {"start": "2025-01-01", "end": "2025-03-31", "val": 2500, "fp": "FY"},
                            {"start": "2025-04-01", "end": "2025-06-30", "val": 2600, "fp": "FY"},
                            {"start": "2025-07-01", "end": "2025-09-30", "val": 2700, "fp": "FY"},
                            # Annual — 365 days — kept
                            {"start": "2024-01-01", "end": "2024-12-31", "val": 9800, "fp": "FY"},
                            {"start": "2025-01-01", "end": "2025-12-31", "val": 10500, "fp": "FY"},
                        ]
                    }
                }
            }
        }
    }
    series = sec_gov._xbrl_annual_series(facts, ["Revenues"])
    # Only the two annual entries survive
    assert series == [("2024-12-31", 9800.0), ("2025-12-31", 10500.0)]
