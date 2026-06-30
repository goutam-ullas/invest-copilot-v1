from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.integrations import llm_usage


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr(llm_usage, "get_engine", lambda: eng)
    return eng


class _FakeUsage:
    """Mimics anthropic's Usage object."""
    def __init__(self, i=0, o=0, cr=0, cc=0):
        self.input_tokens = i
        self.output_tokens = o
        self.cache_read_input_tokens = cr
        self.cache_creation_input_tokens = cc


def test_table_exists(db_engine):
    with db_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM llm_usage")).scalar()
    assert n == 0


def test_estimate_cost_opus():
    # 1M input + 1M output on Opus = $15 + $75 = $90
    cost = llm_usage.estimate_cost_usd(
        {"input_tokens": 1_000_000, "output_tokens": 1_000_000,
         "cache_read_tokens": 0, "cache_creation_tokens": 0},
        "claude-opus-4-7",
    )
    assert abs(cost - 90.0) < 0.01


def test_estimate_cost_family_fallback():
    # Unknown sonnet snapshot id falls back to the sonnet family price.
    cost = llm_usage.estimate_cost_usd(
        {"input_tokens": 1_000_000, "output_tokens": 0,
         "cache_read_tokens": 0, "cache_creation_tokens": 0},
        "claude-sonnet-4-99-future",
    )
    assert abs(cost - 3.0) < 0.01


def test_record_usage_writes_row(db_engine):
    llm_usage.record_usage(
        "claude-haiku-4-5", _FakeUsage(i=1000, o=500),
        feature="filing_sentiment.run", symbol="AAPL",
        provider="anthropic", use_case="filing_sentiment",
        tier="balanced", resolved_model="claude-haiku-4-5",
        fallback_used=False,
    )
    with db_engine.connect() as c:
        row = c.execute(text(
            "SELECT feature, model, symbol, input_tokens, output_tokens, "
            "estimated_cost_usd, provider, use_case, tier, resolved_model, fallback_used FROM llm_usage"
        )).fetchone()
    assert row is not None
    assert row[0] == "filing_sentiment.run"
    assert row[1] == "claude-haiku-4-5"
    assert row[2] == "AAPL"
    assert row[3] == 1000 and row[4] == 500
    assert row[5] > 0
    assert row[6] == "anthropic"
    assert row[7] == "filing_sentiment"
    assert row[8] == "balanced"
    assert row[9] == "claude-haiku-4-5"
    assert row[10] in (0, False)


def test_record_usage_accepts_dict(db_engine):
    llm_usage.record_usage(
        "claude-opus-4-7",
        {"input_tokens": 10, "output_tokens": 20,
         "cache_read_input_tokens": 5, "cache_creation_input_tokens": 3},
        feature="manual",
    )
    with db_engine.connect() as c:
        row = c.execute(text(
            "SELECT cache_read_tokens, cache_creation_tokens FROM llm_usage"
        )).fetchone()
    assert row[0] == 5 and row[1] == 3


def test_record_usage_skips_empty(db_engine):
    llm_usage.record_usage("claude-opus-4-7", _FakeUsage(), feature="empty")
    with db_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM llm_usage")).scalar()
    assert n == 0


def test_record_usage_never_raises(monkeypatch):
    # No engine patched + a broken usage object → must swallow.
    def _boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(llm_usage, "get_engine", _boom)
    # Should not raise.
    llm_usage.record_usage("claude-opus-4-7", _FakeUsage(i=1), feature="x")


def test_summarize_spend(db_engine):
    llm_usage.record_usage("claude-opus-4-7", _FakeUsage(i=1_000_000, o=0), feature="a")
    llm_usage.record_usage("claude-haiku-4-5", _FakeUsage(i=1_000_000, o=0), feature="b")
    out = llm_usage.summarize_spend(hours=24)
    assert out["ok"] is True
    assert out["total_usd"] > 0
    feats = {r["feature"] for r in out["rows"]}
    assert {"a", "b"} <= feats


def test_install_idempotent(monkeypatch):
    # Force a clean install state and confirm double-install is safe.
    monkeypatch.setattr(llm_usage, "_INSTALLED", False)
    try:
        from anthropic.resources.messages import Messages
    except Exception:
        pytest.skip("anthropic SDK not importable")
    first = llm_usage.install_llm_usage_tracking()
    second = llm_usage.install_llm_usage_tracking()
    assert first is True and second is True
    assert getattr(Messages.create, "_llm_usage_wrapped", False) is True
