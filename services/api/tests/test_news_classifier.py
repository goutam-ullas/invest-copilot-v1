"""Phase B (news pipeline) — news_classifier engine tests.

Mirrors the SQLite-fixture-with-migration pattern from
test_news_ingestion.py and test_industry_outlook.py.

Covers:
- Schema validation: pass / malformed / out-of-enum
- Severity-floor filter
- Theme severity boost: applied / no-op when empty / disabled by flag
- Symbol fanout: direct, adjacent (peers), sector_wide (severity-gated)
- Hallucinated symbol / industry filtering
- Idempotent event persistence
- Quarterly budget circuit breaker
- Disabled-flag short-circuit
- Cost telemetry recorded
- Migrations create the expected schemas + indexes
"""
from __future__ import annotations

import importlib
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _create_supporting_tables(engine) -> None:
    """analyst_research, symbol_enrichment, comps_analysis bootstraps for
    SQLite — production schema seeds them via runtime; our migrations then
    add the news_* tables on top.
    """
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                user_id TEXT,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                thesis TEXT,
                view TEXT,
                conviction REAL,
                model_version TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS symbol_enrichment (
                symbol TEXT PRIMARY KEY,
                sector TEXT,
                industry TEXT,
                market_cap REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_docs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                doc_type TEXT,
                content TEXT,
                published_at TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS transcript_extractions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                quarter_end TEXT,
                summary_json TEXT
            )
        """))
        conn.commit()


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    _create_supporting_tables(engine)
    run_migrations(engine=engine)
    return engine


def _settings_stub(**overrides) -> SimpleNamespace:
    base = dict(
        NEWS_CLASSIFIER_ENABLED=True,
        NEWS_CLASSIFIER_HAIKU_MODEL="claude-haiku-4-5-20251001",
        NEWS_CLASSIFIER_SEVERITY_FLOOR="medium",
        NEWS_CLASSIFIER_QUARTERLY_BUDGET_USD=300.0,
        NEWS_CLASSIFIER_BATCH_SIZE=50,
        NEWS_CLASSIFIER_THEME_BOOST_ENABLED=True,
        NEWS_CLASSIFIER_FANOUT_SECTOR_WIDE_CAP=50,
        NEWS_INGESTION_ENABLED=True,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _reload_classifier(monkeypatch, *, eng, settings_overrides: dict | None = None) -> Any:
    import app.engines.news_classifier as nc
    importlib.reload(nc)
    monkeypatch.setattr(nc, "settings", _settings_stub(**(settings_overrides or {})))
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda: eng)
    return nc


# ---------------------------------------------------------------------------
# Stub Anthropic client
# ---------------------------------------------------------------------------

class _FakeUsage:
    def __init__(self, in_t: int = 1500, out_t: int = 80, cr_t: int = 0, cc_t: int = 0):
        self.input_tokens = in_t
        self.output_tokens = out_t
        self.cache_read_input_tokens = cr_t
        self.cache_creation_input_tokens = cc_t


class _FakeBlock:
    def __init__(self, payload: dict[str, Any]):
        self.type = "tool_use"
        self.input = payload


class _FakeResponse:
    def __init__(self, payload: dict[str, Any], usage: _FakeUsage):
        self.content = [_FakeBlock(payload)]
        self.usage = usage


class _FakeMessages:
    def __init__(self, payloads: list[dict[str, Any]], usages: list[_FakeUsage] | None = None):
        self._payloads = payloads
        self._usages = usages or [_FakeUsage() for _ in payloads]
        self._idx = 0
        self.captured: list[dict] = []

    def create(self, **kwargs):
        self.captured.append(kwargs)
        i = min(self._idx, len(self._payloads) - 1)
        self._idx += 1
        return _FakeResponse(self._payloads[i], self._usages[i])


class _FakeClient:
    def __init__(self, payloads: list[dict[str, Any]] | dict[str, Any], usages: list[_FakeUsage] | None = None):
        if isinstance(payloads, dict):
            payloads = [payloads]
        self.messages = _FakeMessages(payloads, usages)


def _material_view(**overrides) -> dict[str, Any]:
    base = {
        "is_material": True,
        "event_type": "regulatory_action",
        "severity": "medium",
        "affected_symbols": ["NVDA"],
        "industries_touched": ["Semiconductors & Semiconductor Equipment"],
        "rationale": "FDA-style regulator opens probe; near-term overhang.",
        "horizon_impact_days": 30,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------

def _seed_pending_article(eng, *, article_id: int = 1, headline: str = "Headline",
                          hint: str | None = None,
                          published_at: str = "2026-05-01T12:00:00+00:00") -> int:
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO news_articles_raw
              (id, url_hash, url, source, headline, body_excerpt,
               published_at, related_symbols_hint, classification_status)
            VALUES (:id, :h, :url, 'yahoo', :title, 'body', :pub,
                    :hint, 'pending')
        """), {
            "id": article_id,
            "h": f"hash{article_id}",
            "url": f"https://example.com/news/{article_id}",
            "title": headline,
            "hint": hint,
            "pub": published_at,
        })
        conn.commit()
    return article_id


def _seed_analyst_research(eng, rows: list[tuple[str, str | None]]) -> None:
    with eng.connect() as conn:
        for sym, ind in rows:
            conn.execute(text("""
                INSERT INTO analyst_research (symbol, user_id, region, industry)
                VALUES (:s, 'default', 'us', :i)
            """), {"s": sym, "i": ind})
        conn.commit()


def _seed_industry_outlook(eng, industries: list[str]) -> None:
    with eng.connect() as conn:
        for ind in industries:
            conn.execute(text("""
                INSERT INTO industry_outlook
                  (as_of_date, industry, cycle_position, regulatory_pressure,
                   catalysts_json, risks_json, confidence_score, sources_json)
                VALUES ('2026-05-01', :ind, 'mid_expansion', 'medium',
                        '[]', '[]', 0.7, '{}')
            """), {"ind": ind})
        conn.commit()


def _seed_comps_peers(eng, symbol: str, peers: list[str]) -> None:
    import json as _json
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO comps_analysis (symbol, region, run_ts, peer_symbols)
            VALUES (:s, 'us', '2026-05-01T12:00:00+00:00', :p)
        """), {"s": symbol, "p": _json.dumps(peers)})
        conn.commit()


def _seed_theme_impact(eng, *, industry: str, magnitude: float) -> None:
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO theme_industry_impact
              (as_of_date, theme_slug, industry, hop_distance,
               direction, magnitude, rationale)
            VALUES ('2026-05-01', 'ai-capex', :ind, 1, 'positive', :m, 'demo')
        """), {"ind": industry, "m": float(magnitude)})
        conn.commit()


def _events_count(eng) -> int:
    with eng.connect() as conn:
        return int(conn.execute(text("SELECT COUNT(*) FROM news_events")).scalar() or 0)


def _links_count(eng, *, relevance: str | None = None) -> int:
    with eng.connect() as conn:
        if relevance:
            return int(conn.execute(text(
                "SELECT COUNT(*) FROM news_event_symbol_link WHERE relevance=:r"
            ), {"r": relevance}).scalar() or 0)
        return int(conn.execute(text(
            "SELECT COUNT(*) FROM news_event_symbol_link"
        )).scalar() or 0)


def _status_of(eng, article_id: int) -> str:
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT classification_status FROM news_articles_raw WHERE id=:i"
        ), {"i": article_id}).fetchone()
        return str(row[0]) if row else ""


# ---------------------------------------------------------------------------
# 1. Schema validation passes on valid
# ---------------------------------------------------------------------------

def test_classification_schema_validation_passes_on_valid(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    aid = _seed_pending_article(eng)

    client = _FakeClient(_material_view())
    res = nc.run_news_classification(client=client)
    assert res["ok"] is True
    assert res["material"] == 1
    assert res["failed"] == 0
    assert _events_count(eng) == 1
    assert _status_of(eng, aid) == "classified"


# ---------------------------------------------------------------------------
# 2. Schema validation rejects malformed
# ---------------------------------------------------------------------------

def test_classification_schema_validation_rejects_malformed(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    aid = _seed_pending_article(eng)

    bad = {
        "is_material": True,
        "event_type": "not_a_real_type",
        "severity": "medium",
        "affected_symbols": [],
        "industries_touched": [],
        "rationale": "x",
        "horizon_impact_days": 10,
    }
    client = _FakeClient(bad)
    res = nc.run_news_classification(client=client)
    assert res["material"] == 0
    assert res["failed"] == 1
    assert _events_count(eng) == 0
    assert _status_of(eng, aid) == "failed"


# ---------------------------------------------------------------------------
# 3. Severity floor filters low
# ---------------------------------------------------------------------------

def test_severity_floor_filters_low(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng, settings_overrides={"NEWS_CLASSIFIER_SEVERITY_FLOOR": "medium"})
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    aid = _seed_pending_article(eng)

    client = _FakeClient(_material_view(severity="low"))
    res = nc.run_news_classification(client=client)
    assert res["material"] == 0
    assert res["skipped_count"] == 1
    assert _events_count(eng) == 0
    assert _status_of(eng, aid) == "skipped"


# ---------------------------------------------------------------------------
# 4. Theme boost promotes severity
# ---------------------------------------------------------------------------

def test_theme_boost_promotes_severity(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    _seed_theme_impact(
        eng,
        industry="Semiconductors & Semiconductor Equipment",
        magnitude=0.85,  # LARGE bucket
    )
    aid = _seed_pending_article(eng)

    client = _FakeClient(_material_view(severity="high"))
    res = nc.run_news_classification(client=client)
    assert res["material"] == 1
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT severity FROM news_events WHERE article_id=:i"
        ), {"i": aid}).fetchone()
    assert row[0] == "severe"  # high -> severe


# ---------------------------------------------------------------------------
# 5. Theme boost no-op when table empty
# ---------------------------------------------------------------------------

def test_theme_boost_no_op_when_table_empty(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    aid = _seed_pending_article(eng)

    client = _FakeClient(_material_view(severity="medium"))
    res = nc.run_news_classification(client=client)
    assert res["material"] == 1
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT severity FROM news_events WHERE article_id=:i"
        ), {"i": aid}).fetchone()
    # No theme rows seeded → severity stays medium.
    assert row[0] == "medium"


# ---------------------------------------------------------------------------
# 6. Theme boost disabled via flag
# ---------------------------------------------------------------------------

def test_theme_boost_disabled_via_flag(monkeypatch, eng):
    nc = _reload_classifier(
        monkeypatch,
        eng=eng,
        settings_overrides={"NEWS_CLASSIFIER_THEME_BOOST_ENABLED": False},
    )
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    _seed_theme_impact(
        eng,
        industry="Semiconductors & Semiconductor Equipment",
        magnitude=0.9,
    )
    aid = _seed_pending_article(eng)

    client = _FakeClient(_material_view(severity="medium"))
    res = nc.run_news_classification(client=client)
    assert res["material"] == 1
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT severity FROM news_events WHERE article_id=:i"
        ), {"i": aid}).fetchone()
    assert row[0] == "medium"  # No promotion despite seed.


# ---------------------------------------------------------------------------
# 7. Direct only — no comps row
# ---------------------------------------------------------------------------

def test_symbol_fanout_direct_only(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    _seed_pending_article(eng)

    client = _FakeClient(_material_view(severity="medium"))  # below sector_wide tier
    nc.run_news_classification(client=client)
    assert _links_count(eng, relevance="direct") == 1
    assert _links_count(eng, relevance="adjacent") == 0
    assert _links_count(eng, relevance="sector_wide") == 0


# ---------------------------------------------------------------------------
# 8. Direct + adjacent (peers from comps_analysis)
# ---------------------------------------------------------------------------

def test_symbol_fanout_with_peers(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(
        eng,
        [
            ("NVDA", "Semiconductors & Semiconductor Equipment"),
            ("AMD", "Semiconductors & Semiconductor Equipment"),
            ("AVGO", "Semiconductors & Semiconductor Equipment"),
            ("ASML", "Semiconductors & Semiconductor Equipment"),
        ],
    )
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    _seed_comps_peers(eng, "NVDA", ["AMD", "AVGO", "ASML"])
    _seed_pending_article(eng)

    client = _FakeClient(_material_view(severity="medium"))  # below sector_wide tier
    nc.run_news_classification(client=client)
    assert _links_count(eng, relevance="direct") == 1
    assert _links_count(eng, relevance="adjacent") == 3
    assert _links_count(eng, relevance="sector_wide") == 0
    with eng.connect() as conn:
        peers = {
            r[0] for r in conn.execute(text(
                "SELECT symbol FROM news_event_symbol_link WHERE relevance='adjacent'"
            )).fetchall()
        }
    assert peers == {"AMD", "AVGO", "ASML"}


# ---------------------------------------------------------------------------
# 9. Sector-wide fanout for severe
# ---------------------------------------------------------------------------

def test_symbol_fanout_sector_wide_severe(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    semis = ["NVDA", "AMD", "INTC", "AVGO", "ASML", "TSM", "MU", "QCOM"]
    _seed_analyst_research(
        eng, [(s, "Semiconductors & Semiconductor Equipment") for s in semis]
    )
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    _seed_pending_article(eng)

    client = _FakeClient(_material_view(
        severity="severe",
        affected_symbols=["NVDA"],
        industries_touched=["Semiconductors & Semiconductor Equipment"],
    ))
    nc.run_news_classification(client=client)

    assert _links_count(eng, relevance="direct") == 1
    # 8 covered semis - 1 direct (NVDA) = 7 sector_wide.
    assert _links_count(eng, relevance="sector_wide") == 7


# ---------------------------------------------------------------------------
# 10. Sector-wide skipped for medium
# ---------------------------------------------------------------------------

def test_symbol_fanout_sector_wide_skipped_for_medium(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    semis = ["NVDA", "AMD", "INTC"]
    _seed_analyst_research(
        eng, [(s, "Semiconductors & Semiconductor Equipment") for s in semis]
    )
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    _seed_pending_article(eng)

    client = _FakeClient(_material_view(
        severity="medium",
        affected_symbols=["NVDA"],
        industries_touched=["Semiconductors & Semiconductor Equipment"],
    ))
    nc.run_news_classification(client=client)
    assert _links_count(eng, relevance="sector_wide") == 0


# ---------------------------------------------------------------------------
# 11. Invented symbol filtered out
# ---------------------------------------------------------------------------

def test_invented_symbol_filtered(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    aid = _seed_pending_article(eng)

    client = _FakeClient(_material_view(
        affected_symbols=["FAKE"],  # not in analyst_research → filtered
    ))
    nc.run_news_classification(client=client)
    with eng.connect() as conn:
        affected = conn.execute(text(
            "SELECT affected_symbols FROM news_events WHERE article_id=:i"
        ), {"i": aid}).fetchone()
    # Empty (None) — FAKE was filtered.
    assert affected is None or affected[0] is None or affected[0] == ""
    # No direct link rows either.
    assert _links_count(eng) == 0


# ---------------------------------------------------------------------------
# 12. Invented industry filtered out
# ---------------------------------------------------------------------------

def test_invented_industry_filtered(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    aid = _seed_pending_article(eng)

    client = _FakeClient(_material_view(
        industries_touched=["Made Up Industry"],
    ))
    nc.run_news_classification(client=client)
    with eng.connect() as conn:
        ind = conn.execute(text(
            "SELECT industries_touched FROM news_events WHERE article_id=:i"
        ), {"i": aid}).fetchone()
    assert ind is None or ind[0] is None or ind[0] == ""


# ---------------------------------------------------------------------------
# 13. Idempotent persist — re-classify same article doesn't double rows
# ---------------------------------------------------------------------------

def test_idempotent_classify_same_article_twice(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    aid = _seed_pending_article(eng)

    cleaned = {
        "is_material": True,
        "event_type": "regulatory_action",
        "severity": "medium",
        "affected_symbols": ["NVDA"],
        "industries_touched": ["Semiconductors & Semiconductor Equipment"],
        "rationale": "x",
        "horizon_impact_days": 30,
    }
    fanout = [("NVDA", "direct")]
    with eng.connect() as conn:
        ok1 = nc._persist_event(
            aid, cleaned, fanout,
            haiku_cost_usd=0.001, haiku_input_tokens=100, haiku_output_tokens=20,
            conn=conn,
        )
        ok2 = nc._persist_event(
            aid, cleaned, fanout,
            haiku_cost_usd=0.001, haiku_input_tokens=100, haiku_output_tokens=20,
            conn=conn,
        )
    assert ok1 and ok2
    assert _events_count(eng) == 1
    assert _links_count(eng) == 1


# ---------------------------------------------------------------------------
# 14. Quarterly budget circuit breaker
# ---------------------------------------------------------------------------

def test_quarterly_budget_circuit_breaker(monkeypatch, eng):
    nc = _reload_classifier(
        monkeypatch,
        eng=eng,
        settings_overrides={"NEWS_CLASSIFIER_QUARTERLY_BUDGET_USD": 0.005},
    )
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    _seed_pending_article(eng, article_id=1, headline="Article 1")
    _seed_pending_article(eng, article_id=2, headline="Article 2")

    # First call burns ~$0.0048 (4500 in + 100 out at 1.00/5.00 per Mtok).
    # Second call would push over the cap → circuit breaker trips.
    payloads = [_material_view(), _material_view()]
    usages = [_FakeUsage(in_t=4500, out_t=100), _FakeUsage(in_t=4500, out_t=100)]
    client = _FakeClient(payloads, usages)

    res = nc.run_news_classification(client=client)
    assert res["material"] == 1
    # Article 2 stays pending (loop broke before processing it).
    assert _status_of(eng, 2) == "pending"
    assert any("budget_exceeded" in e for e in res["errors"])


# ---------------------------------------------------------------------------
# 15. Disabled flag short-circuits
# ---------------------------------------------------------------------------

def test_disabled_flag_short_circuits(monkeypatch, eng):
    nc = _reload_classifier(
        monkeypatch,
        eng=eng,
        settings_overrides={"NEWS_CLASSIFIER_ENABLED": False},
    )
    _seed_pending_article(eng)

    res = nc.run_news_classification()
    assert res["ok"] is True
    assert res.get("skipped") is True
    assert res.get("reason") == "feature_disabled"
    assert _events_count(eng) == 0


# ---------------------------------------------------------------------------
# 16. Cost telemetry recorded
# ---------------------------------------------------------------------------

def test_haiku_cost_telemetry_recorded(monkeypatch, eng):
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("NVDA", "Semiconductors & Semiconductor Equipment")])
    _seed_industry_outlook(eng, ["Semiconductors & Semiconductor Equipment"])
    aid = _seed_pending_article(eng)

    usage = _FakeUsage(in_t=2000, out_t=120, cr_t=500, cc_t=0)
    client = _FakeClient([_material_view()], [usage])
    res = nc.run_news_classification(client=client)
    assert res["material"] == 1
    assert res["total_cost_usd"] > 0

    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT haiku_cost_usd, haiku_input_tokens, haiku_output_tokens
            FROM news_events WHERE article_id=:i
        """), {"i": aid}).fetchone()
    assert row is not None
    assert float(row[0]) > 0
    assert int(row[1]) == 2000
    assert int(row[2]) == 120


# ---------------------------------------------------------------------------
# 17. Migration schemas
# ---------------------------------------------------------------------------

def test_news_events_table_schema(eng):
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='news_events'"
        )).first()
        assert row is not None, "news_events table missing"

        cols = {r[1] for r in conn.execute(text(
            "PRAGMA table_info(news_events)"
        )).fetchall()}
        expected = {
            "article_id", "is_material", "event_type", "severity",
            "affected_symbols", "industries_touched", "rationale",
            "horizon_impact_days", "haiku_cost_usd",
            "haiku_input_tokens", "haiku_output_tokens", "classified_at",
        }
        missing = expected - cols
        assert not missing, f"missing columns: {missing}"

        idx_names = {
            r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='news_events'"
            )).fetchall()
        }
        assert "idx_news_events_severity" in idx_names
        assert "idx_news_events_type" in idx_names
        assert "idx_news_events_classified_at" in idx_names


def test_news_event_symbol_link_table_schema(eng):
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='news_event_symbol_link'"
        )).first()
        assert row is not None, "news_event_symbol_link table missing"

        cols = {r[1] for r in conn.execute(text(
            "PRAGMA table_info(news_event_symbol_link)"
        )).fetchall()}
        expected = {"article_id", "symbol", "relevance"}
        missing = expected - cols
        assert not missing, f"missing columns: {missing}"

        idx_names = {
            r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='news_event_symbol_link'"
            )).fetchall()
        }
        assert "idx_news_link_symbol" in idx_names
        assert "idx_news_link_relevance" in idx_names


# ---------------------------------------------------------------------------
# Symbol-targeted classification (historical backfill drain)
# ---------------------------------------------------------------------------

def test_symbol_filter_classifies_only_target_ticker(monkeypatch, eng):
    """run_news_classification(symbol=...) must only touch pending rows whose
    related_symbols_hint contains that ticker (whole-token), leaving others
    pending — so a per-symbol backfill drain doesn't burn budget on the
    newest-first global firehose."""
    nc = _reload_classifier(monkeypatch, eng=eng)
    _seed_analyst_research(eng, [("AAPL", "Technology Hardware, Storage & Peripherals")])
    # AAPL row is OLDER than the MSFT row — proves the filter beats the
    # published_at DESC ordering (MSFT would be picked first without it).
    _seed_pending_article(eng, article_id=1, headline="Apple news", hint="AAPL",
                          published_at="2025-08-08T12:00:00+00:00")
    _seed_pending_article(eng, article_id=2, headline="Microsoft news", hint="MSFT",
                          published_at="2026-05-20T12:00:00+00:00")
    # 'V' must NOT match 'NVDA'/'AAPL' (whole-token guard).
    _seed_pending_article(eng, article_id=3, headline="Visa news", hint="NVDA,V",
                          published_at="2026-05-21T12:00:00+00:00")

    client = _FakeClient(_material_view(affected_symbols=["AAPL"]))
    res = nc.run_news_classification(client=client, symbol="AAPL")

    assert res["ok"] is True
    assert res["processed"] == 1                  # only the AAPL row
    assert _status_of(eng, 1) == "classified"     # AAPL classified
    assert _status_of(eng, 2) == "pending"        # MSFT untouched
    assert _status_of(eng, 3) == "pending"        # 'V' substring not matched
