"""S-1-derived IPO quality flags."""
from __future__ import annotations

from app.engines.ipo_quality import compute_ipo_quality_flags

SPCX_FIN = {
    "revenue_latest_fy": 18_674_000_000,
    "net_income_latest_fy": -4_937_000_000,
    "free_cash_flow": -10_000_000_000,
    "cash_and_equivalents": 15_852_000_000,
}
SPCX_CAP = {"public_float_pct": 11.5, "founder_ownership_pct": 42.0}


def test_spcx_flags():
    r = compute_ipo_quality_flags(SPCX_FIN, SPCX_CAP, "general corporate purposes")
    assert r is not None
    labels = {f["label"] for f in r["flags"]}
    assert {"Profitability", "Cash runway", "Float / lockup overhang"} <= labels

    prof = next(f for f in r["flags"] if f["label"] == "Profitability")
    assert prof["status"] == "bad"  # net margin < -25%

    flt = next(f for f in r["flags"] if f["label"].startswith("Float"))
    assert flt["status"] == "warn"  # 11.5% float → overhang

    runway = next(f for f in r["flags"] if f["label"] == "Cash runway")
    assert runway["status"] == "bad"  # ~1.6y

    assert r["band"] == "WEAK"
    assert "Watch:" in r["narrative"]


def test_solid_profitable():
    fin = {"revenue_latest_fy": 1e9, "net_income_latest_fy": 1.5e8, "cash_and_equivalents": 3e8}
    cap = {"public_float_pct": 35, "founder_ownership_pct": 15}
    r = compute_ipo_quality_flags(fin, cap)
    prof = next(f for f in r["flags"] if f["label"] == "Profitability")
    assert prof["status"] == "good"  # +15% margin
    flt = next(f for f in r["flags"] if f["label"].startswith("Float"))
    assert flt["status"] == "good"  # 35% float
    assert r["band"] in ("SOLID", "MIXED")


def test_fraction_and_percent_both_accepted():
    # public_float_pct may come as 0.115 or 11.5 — both mean 11.5%.
    a = compute_ipo_quality_flags({"revenue_latest_fy": 1e9, "net_income_latest_fy": 1e8},
                                  {"public_float_pct": 0.12})
    b = compute_ipo_quality_flags({"revenue_latest_fy": 1e9, "net_income_latest_fy": 1e8},
                                  {"public_float_pct": 12})
    fa = next(f for f in a["flags"] if f["label"].startswith("Float"))
    fb = next(f for f in b["flags"] if f["label"].startswith("Float"))
    assert fa["status"] == fb["status"] == "warn"


def test_none_when_empty():
    assert compute_ipo_quality_flags(None, None) is None
    assert compute_ipo_quality_flags({}, {}) is None
