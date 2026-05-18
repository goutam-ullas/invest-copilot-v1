"""Anti-overreaction guardrail tests for the event overlay + time-decay."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_event(eng, symbol, severity, event_type, age_days=0, horizon_days=180):
    """Seed one news_articles_raw + news_events + symbol_link row."""
    from datetime import datetime, timedelta, timezone
    ts = (datetime.now(timezone.utc) - timedelta(days=age_days)).isoformat()
    with eng.connect() as conn:
        # Generate a unique article_id from the inputs.
        art_id = abs(hash((symbol, severity, event_type, age_days, horizon_days))) % 1_000_000
        conn.execute(
            text("""
                INSERT OR REPLACE INTO news_articles_raw
                    (id, url_hash, url, source, headline, published_at, classification_status)
                VALUES (:id, :uh, :u, 'test', :h, :p, 'classified')
            """),
            {"id": art_id, "uh": f"h{art_id}", "u": f"https://x/{art_id}", "h": f"{symbol} {event_type}", "p": ts},
        )
        conn.execute(
            text("""
                INSERT OR REPLACE INTO news_events
                    (article_id, is_material, event_type, severity,
                     affected_symbols, industries_touched, rationale,
                     horizon_impact_days, classified_at)
                VALUES (:aid, 1, :etype, :sev, :sym, '', 'seed', :h, :ts)
            """),
            {"aid": art_id, "etype": event_type, "sev": severity, "sym": symbol, "h": horizon_days, "ts": ts},
        )
        conn.execute(
            text("""
                INSERT OR REPLACE INTO news_event_symbol_link (article_id, symbol, relevance)
                VALUES (:aid, :sym, 'direct')
            """),
            {"aid": art_id, "sym": symbol},
        )
        conn.commit()


def test_decay_zero_past_horizon():
    """Guardrail #4: events past their declared horizon should have decay ≈ 0."""
    from app.engines.macro_context_block import _event_decay_multiplier
    assert _event_decay_multiplier(age_days=200, horizon_days=180) == 0.0
    assert _event_decay_multiplier(age_days=0, horizon_days=180) == 1.0
    # Half-life check.
    assert 0.49 <= _event_decay_multiplier(age_days=90, horizon_days=180) <= 0.51


def test_decay_default_horizon_when_null():
    """Guardrail #4: null horizon falls back to 14-day default."""
    from app.engines.macro_context_block import _event_decay_multiplier
    assert _event_decay_multiplier(age_days=0, horizon_days=None) == 1.0
    assert _event_decay_multiplier(age_days=15, horizon_days=None) == 0.0


def test_event_overlay_no_events_passthrough(db_engine, monkeypatch):
    """No events → return prior probabilities unchanged."""
    from app.engines.assumptions_researcher import _apply_event_overlay
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)

    bull, base, bear, notes = _apply_event_overlay(
        0.25, 0.5, 0.25, symbol="AAPL", sector="Technology",
    )
    assert (bull, base, bear) == (0.25, 0.5, 0.25)
    assert notes == []


def test_event_overlay_severe_regulatory_shifts_bear(db_engine, monkeypatch):
    """Severe regulatory_action should shift probability mass to bear,
    capped at ±15pp."""
    from app.engines.assumptions_researcher import _apply_event_overlay
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    _seed_event(db_engine, "TSLA", "severe", "regulatory_action", age_days=1, horizon_days=180)

    bull, base, bear, notes = _apply_event_overlay(
        0.25, 0.5, 0.25, symbol="TSLA", sector="Consumer Discretionary",
    )
    # Probabilities sum to 1.
    assert abs((bull + base + bear) - 1.0) < 1e-6
    # Bear weight increased.
    assert bear > 0.25
    # But cap should bound the swing.
    assert bear - 0.25 <= 0.151
    assert len(notes) >= 1


def test_event_overlay_cap_holds_under_event_pileup(db_engine, monkeypatch):
    """Guardrail #3: stacking 10 severe events still caps at ±15pp."""
    from app.engines.assumptions_researcher import _apply_event_overlay
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    for i in range(10):
        _seed_event(db_engine, "NVDA", "severe", "regulatory_action", age_days=i, horizon_days=180)

    bull, base, bear, _ = _apply_event_overlay(
        0.25, 0.5, 0.25, symbol="NVDA", sector="Technology",
    )
    # Bear shift bounded.
    assert bear - 0.25 <= 0.151


def test_event_overlay_stale_event_ignored(db_engine, monkeypatch):
    """Guardrail #4: event past its horizon is suppressed even if recent
    enough to fall in the lookback window."""
    from app.engines.assumptions_researcher import _apply_event_overlay
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    # 12-day-old event with a 10-day horizon → decay=0 → ignored.
    _seed_event(db_engine, "AAPL", "high", "regulatory_action", age_days=12, horizon_days=10)

    bull, base, bear, notes = _apply_event_overlay(
        0.25, 0.5, 0.25, symbol="AAPL", sector="Technology",
    )
    assert (bull, base, bear) == (0.25, 0.5, 0.25)
    assert notes == []


def test_event_overlay_m_and_a_bullish_tilt(db_engine, monkeypatch):
    """m_and_a is the only bullish event_type — should reduce bear."""
    from app.engines.assumptions_researcher import _apply_event_overlay
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    _seed_event(db_engine, "ATVI", "severe", "m_and_a", age_days=0, horizon_days=90)

    bull, base, bear, notes = _apply_event_overlay(
        0.25, 0.5, 0.25, symbol="ATVI", sector="Communication Services",
    )
    # Bullish event → bull weight up vs prior.
    assert bull > 0.25
    assert abs((bull + base + bear) - 1.0) < 1e-6


def test_event_overlay_low_severity_ignored(db_engine, monkeypatch):
    """Only severity in (high, severe) contributes."""
    from app.engines.assumptions_researcher import _apply_event_overlay
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    _seed_event(db_engine, "PG", "medium", "regulatory_action", age_days=0, horizon_days=90)
    _seed_event(db_engine, "PG", "low",    "regulatory_action", age_days=0, horizon_days=90)

    bull, base, bear, notes = _apply_event_overlay(
        0.25, 0.5, 0.25, symbol="PG", sector="Consumer Staples",
    )
    assert (bull, base, bear) == (0.25, 0.5, 0.25)
    assert notes == []
