"""Phase Q6 (2026-05-13) — symbol-detail live-price overlay.

Guards `analyst._refresh_price_snapshot_live()` against regression.
Pre-Q6 the detail page showed a `price_snapshot.price` frozen at LA-
run time; audit found drifts up to +33.7% (AMZN $198.79 stored vs
$265.82 live). The helper now overlays the latest
`market_price_daily.close` onto the response and preserves the
analysis-time value as `analysis_price` so the UI can later show
drift context.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    """Fresh SQLite DB with migrations applied + analyst module wired
    to it. Mirrors the pattern other tests in this repo use."""
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: eng)
    return eng


def _seed_market_price(eng, symbol: str, close: float, region: str = "us") -> None:
    """Insert a minimal `market_price_daily` row so the overlay query
    has something to read. Real schema has extra columns; we only
    populate what the overlay's SELECT touches."""
    from datetime import datetime, timezone
    ts = datetime(2026, 5, 12, 20, 0, 0, tzinfo=timezone.utc).isoformat()
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES (:s, :r, :ts, :c)"
        ), {"s": symbol, "r": region, "ts": ts, "c": close})
        conn.commit()


def test_overlay_replaces_price_and_preserves_analysis_anchor(db_engine, monkeypatch):
    """Happy path — analysis-time price gets moved to `analysis_price`
    and the live close replaces `price`. Mirrors AMZN's audit result
    (analysis-time $198.79, live $265.82)."""
    monkeypatch.setenv("LA_LIVE_PRICE_OVERLAY", "1")
    # Reload settings to pick up the env (mirrors how the test_research_
    # lookback test handles env-var reload).
    import importlib
    from app.core import config as _cfg
    importlib.reload(_cfg)
    from app.engines import analyst as _analyst
    importlib.reload(_analyst)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)

    _seed_market_price(db_engine, "AMZN", 265.82)

    row = {
        "symbol": "AMZN",
        "region": "us",
        "run_ts": "2026-05-12T07:03:00Z",
        "price_snapshot": {"price": 198.79, "asof_ts": "2026-05-12T07:03:00Z"},
        "target_range": {"target_base": 280.0},
        "upside_pct": 0.4084,  # (280 - 198.79) / 198.79
    }
    out = _analyst._refresh_price_snapshot_live(row, region="us")
    ps = out["price_snapshot"]
    assert ps["price"] == 265.82
    assert ps["live_price"] == 265.82
    assert ps["analysis_price"] == 198.79
    # analysis_ts should be set from the row's run_ts so the hero's
    # "Analyzed at $X (Nh ago)" microcopy can show the age.
    assert ps["analysis_ts"] == "2026-05-12T07:03:00Z"
    assert ps["_refreshed"] is True
    assert ps["last_price_ts"] is not None


def test_overlay_recomputes_upside_against_live(db_engine, monkeypatch):
    """The top-level `upside_pct` must be recomputed against the live
    price; original is preserved as `upside_pct_at_analysis`. Without
    this, the hero would show the live price but the analysis-time
    upside %, producing a mismatch on the user-facing page."""
    monkeypatch.setenv("LA_LIVE_PRICE_OVERLAY", "1")
    import importlib
    from app.core import config as _cfg
    importlib.reload(_cfg)
    from app.engines import analyst as _analyst
    importlib.reload(_analyst)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)

    _seed_market_price(db_engine, "AMZN", 200.0)

    row = {
        "symbol": "AMZN",
        "region": "us",
        "price_snapshot": {"price": 100.0},
        "target_range": {"target_base": 240.0},  # 140% upside at $100
        "upside_pct": 1.40,
    }
    out = _analyst._refresh_price_snapshot_live(row, region="us")
    # New upside = (240 - 200) / 200 = 0.20
    assert out["upside_pct"] == pytest.approx(0.20, abs=1e-3)
    # Analysis-time anchor preserved
    assert out["upside_pct_at_analysis"] == pytest.approx(1.40, abs=1e-3)


def test_overlay_no_op_when_market_price_missing(db_engine, monkeypatch):
    """Foreign / delisted / just-IPO'd symbols won't have a
    market_price_daily row. Helper must return the row unchanged in
    that case — never raise, never null out the analysis-time price."""
    monkeypatch.setenv("LA_LIVE_PRICE_OVERLAY", "1")
    import importlib
    from app.core import config as _cfg
    importlib.reload(_cfg)
    from app.engines import analyst as _analyst
    importlib.reload(_analyst)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)

    # NOTE: NO _seed_market_price call here.
    row = {
        "symbol": "DELISTED",
        "region": "us",
        "price_snapshot": {"price": 12.34},
        "target_range": {"target_base": 20.0},
        "upside_pct": 0.62,
    }
    out = _analyst._refresh_price_snapshot_live(row, region="us")
    # Unchanged
    assert out["price_snapshot"]["price"] == 12.34
    assert "live_price" not in out["price_snapshot"]
    assert "analysis_price" not in out["price_snapshot"]
    assert "_refreshed" not in out["price_snapshot"]


def test_overlay_short_circuits_when_flag_off(db_engine, monkeypatch):
    """`LA_LIVE_PRICE_OVERLAY=0` must skip the overlay entirely. Acts
    as a kill switch — we can disable via env without redeploy if a
    bug surfaces."""
    monkeypatch.setenv("LA_LIVE_PRICE_OVERLAY", "0")
    import importlib
    from app.core import config as _cfg
    importlib.reload(_cfg)
    from app.engines import analyst as _analyst
    importlib.reload(_analyst)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)

    # Seed a live row to make sure the overlay WOULD fire if the flag
    # were on. With flag off, it shouldn't.
    _seed_market_price(db_engine, "AMZN", 265.82)

    row = {
        "symbol": "AMZN",
        "region": "us",
        "price_snapshot": {"price": 198.79},
        "target_range": {"target_base": 280.0},
        "upside_pct": 0.4084,
    }
    out = _analyst._refresh_price_snapshot_live(row, region="us")
    assert out["price_snapshot"]["price"] == 198.79
    assert "live_price" not in out["price_snapshot"]
    assert "analysis_price" not in out["price_snapshot"]


def test_overlay_preserves_analysis_anchor_across_repeated_calls(db_engine, monkeypatch):
    """If the helper runs twice (back-to-back reads or a re-shape pass),
    `analysis_price` MUST remain the original analysis-time value —
    not get overwritten by the first call's live price."""
    monkeypatch.setenv("LA_LIVE_PRICE_OVERLAY", "1")
    import importlib
    from app.core import config as _cfg
    importlib.reload(_cfg)
    from app.engines import analyst as _analyst
    importlib.reload(_analyst)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)

    _seed_market_price(db_engine, "AMZN", 265.82)

    row = {
        "symbol": "AMZN",
        "region": "us",
        "price_snapshot": {"price": 198.79},
        "target_range": {"target_base": 280.0},
        "upside_pct": 0.4084,
    }
    out1 = _analyst._refresh_price_snapshot_live(row, region="us")
    out2 = _analyst._refresh_price_snapshot_live(out1, region="us")
    assert out2["price_snapshot"]["analysis_price"] == 198.79
    assert out2["price_snapshot"]["price"] == 265.82
