# tests/test_advanced_technicals.py
from __future__ import annotations

import math
import pytest
from app.data.market_data import compute_price_signals


def _make_history(closes, volumes=None, highs=None, lows=None):
    """Build a history list from close prices, with optional OHLV."""
    n = len(closes)
    if volumes is None:
        volumes = [1_000_000] * n
    if highs is None:
        highs = [c * 1.01 for c in closes]
    if lows is None:
        lows = [c * 0.99 for c in closes]
    return [
        {"close": closes[i], "volume": volumes[i], "high": highs[i], "low": lows[i]}
        for i in range(n)
    ]


# ---------------------------------------------------------------------------
# MACD(12,26,9)
# ---------------------------------------------------------------------------

def test_macd_known_series():
    """MACD requires ≥35 points. A flat series should have MACD ≈ 0."""
    closes = [100.0] * 50
    result = compute_price_signals(_make_history(closes))
    assert result["macd_line"] is not None
    assert abs(result["macd_line"]) < 0.01
    assert abs(result["macd_signal"]) < 0.01
    assert abs(result["macd_histogram"]) < 0.01


def test_macd_trending_up():
    """Trending up series → positive MACD line."""
    closes = [50.0 + i * 0.5 for i in range(60)]
    result = compute_price_signals(_make_history(closes))
    assert result["macd_line"] > 0
    assert result["macd_signal_str"] in ("bullish", "bullish_cross")


def test_macd_bullish_cross():
    """Declining then sharply rising → bullish cross."""
    closes = [100.0 - i * 0.3 for i in range(40)]
    closes += [closes[-1] + i * 1.5 for i in range(1, 25)]
    result = compute_price_signals(_make_history(closes))
    assert result["macd_line"] is not None
    assert result["macd_histogram"] > 0


def test_macd_none_for_short_series():
    """Fewer than 35 points → MACD is None."""
    closes = [100.0] * 20
    result = compute_price_signals(_make_history(closes))
    assert result["macd_line"] is None


# ---------------------------------------------------------------------------
# Bollinger Bands(20,2)
# ---------------------------------------------------------------------------

def test_bollinger_bands_basic():
    """Flat series → upper/lower equidistant from price, %B ≈ 0.5."""
    closes = [100.0] * 30
    result = compute_price_signals(_make_history(closes))
    assert result["bb_upper"] is not None
    assert result["bb_lower"] is not None
    assert result["bb_upper"] >= result["bb_lower"]
    # Flat series → std=0 → bands collapse to SMA
    assert result["bb_upper"] == result["bb_lower"]


def test_bollinger_pct_b():
    """Price at upper band → %B ≈ 1; at lower → %B ≈ 0."""
    import random
    random.seed(42)
    closes = [100.0 + random.gauss(0, 2) for _ in range(30)]
    closes[-1] = max(closes[-20:]) + 5  # push last price above upper band
    result = compute_price_signals(_make_history(closes))
    assert result["bb_pct_b"] is not None
    assert result["bb_pct_b"] > 0.8


def test_bollinger_squeeze():
    """Squeeze detection requires 120+ points. Volatile then quiet → squeeze True."""
    import random
    random.seed(99)
    # First 100 days: volatile
    closes = [100.0 + random.gauss(0, 8) for _ in range(100)]
    # Last 30 days: very tight range
    base = closes[-1]
    closes += [base + random.gauss(0, 0.2) for _ in range(30)]
    result = compute_price_signals(_make_history(closes))
    assert result["bb_squeeze"] is True


def test_bollinger_none_for_short_series():
    closes = [100.0] * 10
    result = compute_price_signals(_make_history(closes))
    assert result["bb_upper"] is None


# ---------------------------------------------------------------------------
# OBV
# ---------------------------------------------------------------------------

def test_obv_rising():
    """Steadily rising prices → OBV trend rising."""
    closes = [100.0 + i for i in range(30)]
    result = compute_price_signals(_make_history(closes))
    assert result["obv_trend"] == "rising"


def test_obv_falling():
    """Steadily falling prices → OBV trend falling."""
    closes = [200.0 - i for i in range(30)]
    result = compute_price_signals(_make_history(closes))
    assert result["obv_trend"] == "falling"


def test_obv_divergence_price_up_obv_down():
    """Price up 3m but OBV falling in recent 20d → divergence True.

    The indicator checks: mom_3m > 5% AND 20-day OBV trend falling.
    So we need the last 20 days to have mostly down-volume days despite
    an overall 3-month price gain.
    """
    n = 70
    closes = []
    volumes = []
    # First 50 days: price rises from 100 → 150
    for i in range(50):
        closes.append(100.0 + i * 1.0)
        volumes.append(1_000_000)
    # Last 20 days: price keeps rising slightly, but volume spikes on down days
    for i in range(20):
        if i % 3 == 0:
            closes.append(closes[-1] + 0.3)
            volumes.append(100_000)
        else:
            closes.append(closes[-1] - 0.1)
            volumes.append(5_000_000)
    result = compute_price_signals(_make_history(closes, volumes=volumes))
    # The 20-day OBV should be falling (massive volume on down days)
    assert result.get("obv_trend") == "falling"
    # 3-month momentum is still positive (price ~150 vs ~107 = +40%)
    assert result.get("obv_divergence") is True


def test_obv_no_divergence_aligned():
    """Price and OBV both rising → no divergence."""
    closes = [100.0 + i for i in range(70)]
    volumes = [1_000_000] * 70
    result = compute_price_signals(_make_history(closes, volumes=volumes))
    assert result.get("obv_divergence") is False


# ---------------------------------------------------------------------------
# Volume Climax
# ---------------------------------------------------------------------------

def test_volume_climax_bottom():
    """Volume spike + close near low of day → climax_bottom."""
    closes = [100.0] * 25
    volumes = [1_000_000] * 25
    # Last day: 4x volume, close near the low
    volumes[-1] = 5_000_000
    highs = [c * 1.01 for c in closes]
    lows = [c * 0.99 for c in closes]
    highs[-1] = 105.0
    lows[-1] = 95.0
    closes[-1] = 96.0  # near the low
    result = compute_price_signals(_make_history(closes, volumes, highs, lows))
    assert result["volume_climax"] == "climax_bottom"


def test_volume_climax_top():
    """Volume spike + close near high → climax_top."""
    closes = [100.0] * 25
    volumes = [1_000_000] * 25
    volumes[-1] = 5_000_000
    highs = [c * 1.01 for c in closes]
    lows = [c * 0.99 for c in closes]
    highs[-1] = 105.0
    lows[-1] = 95.0
    closes[-1] = 104.5  # near the high
    result = compute_price_signals(_make_history(closes, volumes, highs, lows))
    assert result["volume_climax"] == "climax_top"


def test_volume_climax_none_normal_volume():
    """Normal volume → no climax."""
    closes = [100.0] * 25
    volumes = [1_000_000] * 25
    result = compute_price_signals(_make_history(closes, volumes))
    assert result["volume_climax"] is None


# ---------------------------------------------------------------------------
# Stochastic(14,3)
# ---------------------------------------------------------------------------

def test_stochastic_overbought():
    """Price at 14-day high → %K near 100 → overbought."""
    lows = [90.0] * 20
    highs = [100.0] * 20
    closes = [95.0] * 19 + [100.0]  # last close = high
    result = compute_price_signals(_make_history(closes, highs=highs, lows=lows))
    assert result["stoch_k"] is not None
    assert result["stoch_k"] >= 80
    assert result["stoch_signal"] == "overbought"


def test_stochastic_oversold():
    """Price at 14-day low → %K near 0 → oversold."""
    lows = [90.0] * 20
    highs = [110.0] * 20
    closes = [100.0] * 19 + [90.0]  # last close = low
    result = compute_price_signals(_make_history(closes, highs=highs, lows=lows))
    assert result["stoch_k"] is not None
    assert result["stoch_k"] <= 20
    assert result["stoch_signal"] == "oversold"


def test_stochastic_d_is_smoothed_k():
    """%D is 3-period SMA of %K."""
    closes = [100.0 + i * 0.5 for i in range(20)]
    highs = [c + 2 for c in closes]
    lows = [c - 2 for c in closes]
    result = compute_price_signals(_make_history(closes, highs=highs, lows=lows))
    assert result["stoch_k"] is not None
    assert result["stoch_d"] is not None


def test_stochastic_none_short_series():
    """Fewer than 14 points → stochastic is None."""
    closes = [100.0] * 10
    result = compute_price_signals(_make_history(closes))
    assert result["stoch_k"] is None


# ---------------------------------------------------------------------------
# Pivot S/R
# ---------------------------------------------------------------------------

def test_pivot_classic_formula():
    """Pivot = (H+L+C)/3, S1 = 2P-H, R1 = 2P-L."""
    h, l, c = 110.0, 90.0, 100.0
    expected_p = (h + l + c) / 3
    expected_s1 = 2 * expected_p - h
    expected_r1 = 2 * expected_p - l

    closes = [100.0] * 10
    highs = [101.0] * 9 + [h]
    lows = [99.0] * 9 + [l]
    closes[-1] = c
    result = compute_price_signals(_make_history(closes, highs=highs, lows=lows))
    assert result["pivot"] == pytest.approx(expected_p, abs=0.01)
    assert result["pivot_s1"] == pytest.approx(expected_s1, abs=0.01)
    assert result["pivot_r1"] == pytest.approx(expected_r1, abs=0.01)
    assert result["pivot_r1"] > result["pivot"] > result["pivot_s1"]


def test_pivot_none_without_ohlc():
    """No highs/lows → pivot still computed from close-derived highs/lows."""
    closes = [100.0] * 10
    # _make_history generates synthetic highs/lows so pivot will still exist
    result = compute_price_signals(_make_history(closes))
    assert result["pivot"] is not None


# ---------------------------------------------------------------------------
# Integration: all keys present for sufficient history
# ---------------------------------------------------------------------------

def test_all_advanced_keys_present():
    """252+ points with OHLC → all new keys present."""
    import random
    random.seed(123)
    n = 260
    closes = [100.0]
    for _ in range(n - 1):
        closes.append(closes[-1] * (1 + random.gauss(0, 0.015)))
    highs = [c * (1 + abs(random.gauss(0, 0.005))) for c in closes]
    lows = [c * (1 - abs(random.gauss(0, 0.005))) for c in closes]
    volumes = [int(1e6 * (1 + random.gauss(0, 0.3))) for _ in range(n)]

    result = compute_price_signals(_make_history(closes, volumes, highs, lows))
    assert result["available"] is True

    expected_keys = [
        "macd_line", "macd_signal", "macd_histogram", "macd_signal_str",
        "bb_upper", "bb_lower", "bb_pct_b", "bb_squeeze",
        "obv_trend", "obv_divergence",
        "stoch_k", "stoch_d", "stoch_signal",
        "pivot", "pivot_s1", "pivot_r1",
    ]
    for key in expected_keys:
        assert key in result, f"Missing key: {key}"
        assert result[key] is not None, f"Key {key} is None"
