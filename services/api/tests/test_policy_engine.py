"""Tests for the policy ingestion + extraction engine."""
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


def test_region_mapping_fed():
    from app.engines.policy_ingestion import _region_for_institution
    assert _region_for_institution("Federal Reserve") == "US"
    assert _region_for_institution("Federal Reserve Bank of New York") == "US"
    assert _region_for_institution("FOMC") == "US"


def test_region_mapping_ecb():
    from app.engines.policy_ingestion import _region_for_institution
    assert _region_for_institution("European Central Bank") == "EU"
    assert _region_for_institution("ECB") == "EU"


def test_region_mapping_boe_boj_pboc():
    from app.engines.policy_ingestion import _region_for_institution
    assert _region_for_institution("Bank of England") == "GB"
    assert _region_for_institution("Bank of Japan") == "JP"
    assert _region_for_institution("People's Bank of China") == "CN"
    assert _region_for_institution("PBoC") == "CN"


def test_region_mapping_unknown_falls_to_other():
    from app.engines.policy_ingestion import _region_for_institution
    assert _region_for_institution("Reserve Bank of Australia") == "other"
    assert _region_for_institution(None) == "other"
    assert _region_for_institution("") == "other"


def test_parse_bis_entry_standard_format():
    """BIS feed (as of 2026-05-18) uses custom namespace fields:
       title = '<Name>: <Topic>'; speaker/role/institution come from
       custom fields + summary text."""
    from app.engines.policy_ingestion import _parse_bis_entry
    import time
    entry = {
        "link": "https://www.bis.org/review/r260518a.htm",
        "title": "Christine Lagarde: Monetary policy in a fragmenting world",
        "cb_byline": "Christine Lagarde",
        "cb_nameaswritten": "Christine Lagarde",
        "cb_simpletitle": "Christine Lagarde: Monetary policy in a fragmenting world",
        "cb_occurrencedate": "2026-05-18T09:00:00Z",
        "summary": "Speech by Ms Christine Lagarde, President of the European Central Bank, at the European Banking Congress, Frankfurt, 18 May 2026.",
        "updated_parsed": time.struct_time((2026, 5, 18, 9, 0, 0, 0, 138, 0)),
    }
    row = _parse_bis_entry(entry)
    assert row is not None
    assert row["url"] == "https://www.bis.org/review/r260518a.htm"
    assert row["speaker"] == "Christine Lagarde"
    assert "President" in (row["role"] or "")
    assert "European Central Bank" in (row["institution"] or "")
    assert row["source"] == "bis"
    assert row["url_hash"]


def test_extract_role_institution_powell():
    """Fed format: 'Chair of the Board of Governors of the Federal Reserve System'"""
    from app.engines.policy_ingestion import _extract_role_institution_from_summary
    summary = (
        "Remarks by Mr Jerome Powell, Chair of the Board of Governors of "
        "the Federal Reserve System, at the National Association for "
        "Business Economics annual meeting, 17 May 2026."
    )
    role, institution = _extract_role_institution_from_summary(summary)
    assert role and "Chair" in role
    assert institution and "Federal Reserve" in institution


def test_extract_role_institution_boe():
    """BoE format: 'Governor of the Bank of England'"""
    from app.engines.policy_ingestion import _extract_role_institution_from_summary
    summary = (
        "Speech by Mr Andrew Bailey, Governor of the Bank of England, "
        "at Mansion House, London, 16 May 2026."
    )
    role, institution = _extract_role_institution_from_summary(summary)
    assert role and "Governor" in role
    assert institution and "Bank of England" in institution


def test_parse_bis_entry_skips_no_link():
    from app.engines.policy_ingestion import _parse_bis_entry
    assert _parse_bis_entry({"title": "X", "link": ""}) is None
    assert _parse_bis_entry({"title": "X"}) is None


def test_refresh_with_fake_feed_persists_rows(db_engine, monkeypatch):
    from app.engines import policy_ingestion
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(policy_ingestion, "get_engine", lambda: db_engine)

    class FakeFeedparser:
        @staticmethod
        def parse(url):
            import time
            return type("FakeFeed", (), {
                "entries": [
                    {
                        "link": "https://www.bis.org/review/r260518a.htm",
                        "title": "Christine Lagarde: Monetary policy",
                        "cb_byline": "Christine Lagarde",
                        "cb_occurrencedate": "2026-05-18T09:00:00Z",
                        "summary": "Speech by Ms Christine Lagarde, President of the European Central Bank, at Frankfurt, 18 May 2026.",
                        "updated_parsed": time.struct_time((2026, 5, 18, 9, 0, 0, 0, 138, 0)),
                    },
                    {
                        "link": "https://www.bis.org/review/r260517a.htm",
                        "title": "Jerome Powell: Inflation outlook",
                        "cb_byline": "Jerome Powell",
                        "cb_occurrencedate": "2026-05-17T14:00:00Z",
                        "summary": "Remarks by Mr Jerome Powell, Chair of the Board of Governors of the Federal Reserve System, at the NABE meeting, 17 May 2026.",
                        "updated_parsed": time.struct_time((2026, 5, 17, 14, 0, 0, 0, 137, 0)),
                    },
                ],
            })()

    # Call the fetch helper directly with the fake feedparser.
    rows_from_feed = policy_ingestion.fetch_bis_speeches(feedparser_module=FakeFeedparser)
    assert rows_from_feed["ok"] is True
    assert len(rows_from_feed["rows"]) == 2

    # Now exercise the persistence pathway by patching fetch_bis_speeches
    # to return the same parsed payload deterministically.
    monkeypatch.setattr(
        policy_ingestion, "fetch_bis_speeches",
        lambda **kw: {"ok": True, "rows": rows_from_feed["rows"], "n_entries": 2},
    )
    result = policy_ingestion.refresh_policy_statements()
    assert result["ok"] is True
    assert result["n_fetched"] == 2
    assert result["n_inserted"] == 2

    # Re-run is idempotent (same url_hash dedupes).
    result2 = policy_ingestion.refresh_policy_statements()
    assert result2["n_inserted"] == 0
    assert result2["n_skipped_duplicate"] == 2


def test_get_pending_returns_only_pending(db_engine, monkeypatch):
    from app.engines import policy_ingestion
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(policy_ingestion, "get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO policy_statements_raw
                (url_hash, url, source, title, statement_date, classification_status)
            VALUES
                ('h1', 'u1', 'bis', 't1', '2026-05-18', 'pending'),
                ('h2', 'u2', 'bis', 't2', '2026-05-17', 'classified'),
                ('h3', 'u3', 'bis', 't3', '2026-05-16', 'pending')
        """))
        conn.commit()

    pending = policy_ingestion.get_pending_statements(limit=10)
    assert len(pending) == 2
    assert {p["url"] for p in pending} == {"u1", "u3"}


def test_clean_view_normalizes_haiku_output():
    from app.engines.policy_extraction import _clean_view
    out = _clean_view({
        "hawkish_dovish_score": 1.5,  # over-clamp
        "tone_shift_vs_prior": "MORE_HAWKISH",
        "language_tone": "concerned",
        "confidence_band": "high",
        "key_topics": ["inflation outlook", "labor market", "balance sheet", "x", "y", "z extra"],
        "rationale": "x" * 300,
    })
    assert out["hawkish_dovish_score"] == 1.0
    assert out["tone_shift_vs_prior"] == "more_hawkish"
    assert len(out["key_topics"]) == 5  # truncated to 5
    assert len(out["rationale"]) == 200  # truncated to 200 chars


def test_clean_view_handles_malformed():
    from app.engines.policy_extraction import _clean_view
    out = _clean_view({"hawkish_dovish_score": "not a number"})
    assert out["hawkish_dovish_score"] == 0.0
    assert out["tone_shift_vs_prior"] == "unknown"
    assert out["language_tone"] == "neutral"
    assert out["confidence_band"] == "medium"


def test_classify_pending_persists_classified_row(db_engine, monkeypatch):
    from app.engines import policy_extraction, policy_ingestion
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(policy_ingestion, "get_engine", lambda: db_engine)
    monkeypatch.setattr(policy_extraction, "get_engine", lambda: db_engine)

    # Seed one pending row.
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO policy_statements_raw
                (url_hash, url, source, speaker, role, institution, title,
                 body_excerpt, statement_date, classification_status)
            VALUES
                ('hash_x', 'https://x', 'bis',
                 'Christine Lagarde', 'President', 'European Central Bank',
                 'Speech: Monetary policy in a fragmenting world',
                 'The risks to inflation have become more two-sided...',
                 '2026-05-18', 'pending')
        """))
        conn.commit()

    # Stub the Haiku call.
    def fake_call(row, **kw):
        return {
            "ok": True,
            "raw_view": {
                "hawkish_dovish_score": -0.4,
                "tone_shift_vs_prior": "more_dovish",
                "language_tone": "cautious",
                "confidence_band": "high",
                "key_topics": ["inflation outlook", "rate path"],
                "rationale": "Lagarde emphasized two-sided risks, dovish shift.",
            },
            "haiku_cost_usd": 0.003,
            "haiku_input_tokens": 600,
            "haiku_output_tokens": 200,
        }
    monkeypatch.setattr(policy_extraction, "_call_haiku", fake_call)

    result = policy_extraction.classify_pending(max_items=10)
    assert result["ok"] is True
    assert result["n_classified"] == 1
    assert result["total_cost_usd"] == pytest.approx(0.003)

    # Verify the row landed in policy_statements with correct region.
    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT region, hawkish_dovish_score, tone_shift_vs_prior FROM policy_statements LIMIT 1"),
        ).fetchone()
    assert row is not None
    d = dict(row._mapping)
    assert d["region"] == "EU"
    assert d["hawkish_dovish_score"] == pytest.approx(-0.4)
    assert d["tone_shift_vs_prior"] == "more_dovish"

    # Verify the raw row status flipped to 'classified'.
    with db_engine.connect() as conn:
        status = conn.execute(text("SELECT classification_status FROM policy_statements_raw")).scalar()
    assert status == "classified"

    # Calling classify_pending again should find nothing pending.
    result2 = policy_extraction.classify_pending(max_items=10)
    assert result2["n_classified"] == 0
