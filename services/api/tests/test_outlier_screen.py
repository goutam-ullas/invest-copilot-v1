"""Outlier screen — pure helpers (no DB). See app/evals/outlier_screen.py."""
from app.evals import outlier_screen as os


def test_z_standardizes():
    z = os._z({f"t{i}": float(i) for i in range(20)})
    vals = list(z.values())
    assert abs(sum(vals) / len(vals)) < 1e-9          # mean ~0
    assert z["t19"] > z["t0"]                          # monotone


def test_z_handles_missing_and_tiny():
    z = os._z({"a": 1.0, "b": None, "c": 2.0})
    assert z == {"a": 0.0, "b": 0.0, "c": 0.0}         # <10 finite -> neutral
    assert os._z({f"t{i}": (float(i) if i % 2 else None) for i in range(20)})["b" if False else "t1"] is not None


def test_dm_subtracts_days():
    from datetime import date, timedelta
    assert os._dm("2020-06-15", 300) == (date(2020, 6, 15) - timedelta(days=300)).isoformat()


def test_clip_winsorizes():
    assert os._clip(50.0, -0.9, 3.0) == 3.0            # 5000% growth artifact clipped to +300%
    assert os._clip(-2.0, -0.9, 3.0) == -0.9
    assert os._clip(0.5, -0.9, 3.0) == 0.5
    assert os._clip(None, -0.9, 3.0) is None


def test_basket_is_diversified_by_design():
    assert os.BASKET_N >= 30                            # convexity requires holding the whole basket
    assert os.HORIZON_Y >= 3                            # multibaggers are a multi-year bet
