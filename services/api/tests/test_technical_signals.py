# tests/test_technical_signals.py
"""Tests for enhanced price signals: RSI, SMA, volume, VaR, momentum, mean reversion."""
from __future__ import annotations

import math
import pytest
from app.data.market_data import compute_price_signals


def _make_history(closes: list[float], volumes: list[float] | None = None) -> list[dict]:
    """Build a minimal history list from close prices."""
    vols = volumes or [1_000_000] * len(closes)
    return [{"close": c, "volume": v} for c, v in zip(closes, vols)]


# --- basic ---


def test_empty_history():
    assert compute_price_signals([])["available"] is False


def test_short_history():
    assert compute_price_signals(_make_history([100, 101, 102]))["available"] is False


def test_minimal_history():
    h = _make_history([100 + i for i in range(10)])
    out = compute_price_signals(h)
    assert out["available"] is True
    assert out["rsi_14"] is None  # need 15+ closes for RSI


# --- RSI ---


def test_rsi_computed():
    # 20 rising closes → RSI should be high
    closes = [100 + i * 0.5 for i in range(20)]
    out = compute_price_signals(_make_history(closes))
    assert out["rsi_14"] is not None
    assert out["rsi_14"] > 60
    assert out["rsi_signal"] in ("neutral", "overbought")


def test_rsi_oversold():
    # 20 declining closes
    closes = [200 - i * 2 for i in range(20)]
    out = compute_price_signals(_make_history(closes))
    assert out["rsi_14"] is not None
    assert out["rsi_14"] < 30
    assert out["rsi_signal"] == "oversold"


# --- Momentum ---


def test_momentum_6m_12m():
    # 260 closes (>252) → should compute 6m and 12m momentum
    closes = [100 + i * 0.1 for i in range(260)]
    out = compute_price_signals(_make_history(closes))
    assert out["price_momentum_6m"] is not None
    assert out["price_momentum_12m"] is not None
    assert out["price_momentum_6m"] > 0
    assert out["price_momentum_12m"] > 0


def test_momentum_short_history_none():
    closes = [100 + i * 0.1 for i in range(50)]
    out = compute_price_signals(_make_history(closes))
    assert out["price_momentum_6m"] is None  # need 126
    assert out["price_momentum_12m"] is None  # need 252


# --- SMA cross ---


def test_ma_cross_golden():
    # Build history where recent prices are well above long-term average
    closes = [80] * 200 + [120] * 60  # 200 days at 80, then 60 at 120
    out = compute_price_signals(_make_history(closes))
    assert out["ma_cross"] == "golden_cross"


def test_ma_cross_death():
    closes = [120] * 200 + [80] * 60
    out = compute_price_signals(_make_history(closes))
    assert out["ma_cross"] == "death_cross"


# --- Mean reversion ---


def test_mean_reversion_z():
    closes = [100] * 50 + [130]  # spike up from stable base
    out = compute_price_signals(_make_history(closes))
    assert out["mean_reversion_z"] is not None
    assert out["mean_reversion_z"] > 2.0  # extreme positive deviation


# --- Volume ---


def test_volume_ratio():
    # 25 days so mom_1m is positive (need 21+ closes), last day 3x volume
    volumes = [1_000_000] * 24 + [3_000_000]
    closes = [100 + i * 0.1 for i in range(25)]
    out = compute_price_signals(_make_history(closes, volumes))
    assert out["volume_ratio_20d"] is not None
    assert out["volume_ratio_20d"] > 2.0
    assert out["volume_signal"] == "unusual_accumulation"


def test_volume_normal():
    volumes = [1_000_000] * 20
    closes = [100] * 20
    out = compute_price_signals(_make_history(closes, volumes))
    assert out["volume_signal"] == "normal"


# --- VaR / CVaR ---


def test_var_cvar_computed():
    import random
    random.seed(42)
    # 300 days of random walk
    closes = [100.0]
    for _ in range(299):
        closes.append(closes[-1] * (1 + random.gauss(0, 0.02)))
    out = compute_price_signals(_make_history(closes))
    assert out["var_95_1d"] is not None
    assert out["cvar_95_1d"] is not None
    assert out["var_95_1d"] > 0  # VaR is a positive number (loss magnitude)
    assert out["cvar_95_1d"] >= out["var_95_1d"]  # CVaR >= VaR always


def test_var_short_history_none():
    closes = [100 + i for i in range(20)]
    out = compute_price_signals(_make_history(closes))
    assert out["var_95_1d"] is None


# --- Beta / Vol ---


def test_beta_ann_vol():
    import random
    random.seed(123)
    closes = [100.0]
    for _ in range(252):
        closes.append(closes[-1] * (1 + random.gauss(0.0003, 0.015)))
    out = compute_price_signals(_make_history(closes))
    assert out["beta"] is not None
    assert out["ann_vol"] is not None
    assert 0.1 < out["ann_vol"] < 0.5  # reasonable annualised vol


# --- Tail risk ---


def test_tail_risk():
    import random
    random.seed(99)
    closes = [100.0]
    for _ in range(252):
        closes.append(closes[-1] * (1 + random.gauss(0, 0.02)))
    out = compute_price_signals(_make_history(closes))
    assert out["tail_risk_pct"] is not None
    assert 0 <= out["tail_risk_pct"] <= 1.0


# --- Capture ratios ---


def test_capture_ratios():
    import random
    random.seed(77)
    closes = [100.0]
    for _ in range(252):
        closes.append(closes[-1] * (1 + random.gauss(0, 0.02)))
    out = compute_price_signals(_make_history(closes))
    assert out["upside_capture"] is not None
    assert out["downside_capture"] is not None


# --- Full output keys ---


def test_all_keys_present():
    import random
    random.seed(55)
    closes = [100.0]
    for _ in range(299):
        closes.append(closes[-1] * (1 + random.gauss(0.0003, 0.015)))
    out = compute_price_signals(_make_history(closes))
    expected_keys = {
        "available", "price_momentum_1m", "price_momentum_3m",
        "price_momentum_6m", "price_momentum_12m",
        "drawdown_from_52w_high", "high_52w", "low_52w",
        "beta", "ann_vol", "rsi_14", "rsi_signal",
        "ma50", "ma200", "ma_cross", "ma_cross_days",
        "mean_reversion_z", "volume_ratio_20d", "volume_signal",
        "var_95_1d", "cvar_95_1d",
        "downside_capture", "upside_capture", "tail_risk_pct",
    }
    assert expected_keys.issubset(set(out.keys()))
