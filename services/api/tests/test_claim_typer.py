"""Tests for the Expectations Engine Phase 3 (PR-3.2) claim typer.

Under test: the TIERING (A = quantified-in-filing, B = credibility-weighted
guidance, C = narrative), the DETERMINISTIC claim_id (stable across
re-extraction so grader-seat citations don't rot), the per-tier notch caps,
and the idempotent persistence path.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.expectations.claim_typer as ct


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture
def patched(db_engine, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr(ct, "get_engine", lambda: db_engine)
    return db_engine


# ---------------------------------------------------------------------------
# Tiering — risk/opportunity items
# ---------------------------------------------------------------------------

def _risk_payload(items_by_cat, as_of="2026-01-01", accession="ACC1"):
    base = {"as_of": as_of, "accession_no": accession}
    for cat in ct._RISK_CATS:
        base[cat] = items_by_cat.get(cat, [])
    return base


def test_tier_a_quantified_in_filing():
    """A risk whose text carries a hard number → Tier A (highest notch cap)."""
    payload = _risk_payload({"technology_risk": [
        {"title": "AI displacement", "description": "could cut revenue 20%",
         "segment_affected": "Cloud", "peer_analog": "none", "time_horizon": "long"}]})
    claims = ct._type_risk_opp_items(
        "NVDA", payload, ct._RISK_CATS, polarity="negative",
        source="risk_factors", credibility_band="HIGH")
    assert len(claims) == 1
    assert claims[0]["tier"] == "A"
    assert claims[0]["notch_cap"] == 4
    assert claims[0]["polarity"] == "negative"
    assert claims[0]["driver"] == "Cloud"


def test_tier_b_peer_analog_credibility_weighted():
    """A non-quantified risk WITH a concrete peer analog → Tier B, and the
    guidance credibility band is attached for weighting."""
    payload = _risk_payload({"competitive_risk": [
        {"title": "Share loss", "description": "new entrants pressure share",
         "segment_affected": "Core", "peer_analog": "AMD took server share in 2019",
         "time_horizon": "medium"}]})
    claims = ct._type_risk_opp_items(
        "NVDA", payload, ct._RISK_CATS, polarity="negative",
        source="risk_factors", credibility_band="MEDIUM")
    assert claims[0]["tier"] == "B"
    assert claims[0]["notch_cap"] == 2
    assert claims[0]["credibility_band"] == "MEDIUM"


def test_tier_c_narrative():
    """A non-quantified risk with no peer analog → Tier C (soft, cap 1)."""
    payload = _risk_payload({"macro_risk": [
        {"title": "Recession sensitivity", "description": "general macro exposure",
         "segment_affected": "", "peer_analog": "none", "time_horizon": "near"}]})
    claims = ct._type_risk_opp_items(
        "NVDA", payload, ct._RISK_CATS, polarity="negative",
        source="risk_factors", credibility_band="LOW")
    assert claims[0]["tier"] == "C"
    assert claims[0]["notch_cap"] == 1
    # A Tier-C narrative carries no credibility weighting.
    assert claims[0]["credibility_band"] is None


def test_peer_analog_number_does_not_promote_to_tier_a():
    """Finding #8: a peer's measured magnitude is a Tier-B signal, NOT in-filing
    quantification. An item with NO number in title/description but a NUMBER in
    the peer_analog must stay Tier B — the number in the peer must not promote
    it to Tier A."""
    payload = _risk_payload({"competitive_risk": [
        {"title": "Share loss risk", "description": "new entrants pressure share",
         "segment_affected": "Core",
         "peer_analog": "AMD took 20% server share in 2019",  # number in PEER only
         "time_horizon": "medium"}]})
    claims = ct._type_risk_opp_items(
        "NVDA", payload, ct._RISK_CATS, polarity="negative",
        source="risk_factors", credibility_band="MEDIUM")
    assert len(claims) == 1
    assert claims[0]["tier"] == "B", "peer number must NOT promote to Tier A"
    assert claims[0]["notch_cap"] == 2
    assert claims[0]["credibility_band"] == "MEDIUM"
    # The quantified flag reflects in-filing quantification only (peer excluded).
    assert claims[0]["claim_json"]["quantified"] is False


def test_dollar_magnitude_is_tier_a():
    payload = _risk_payload({"regulatory_risk": [
        {"title": "Fine risk", "description": "potential $2B penalty",
         "segment_affected": "Legal", "peer_analog": "none", "time_horizon": "near"}]})
    claims = ct._type_risk_opp_items(
        "NVDA", payload, ct._RISK_CATS, polarity="negative",
        source="risk_factors", credibility_band="HIGH")
    assert claims[0]["tier"] == "A"


# ---------------------------------------------------------------------------
# Tiering — transcript + segments
# ---------------------------------------------------------------------------

def test_transcript_guidance_is_tier_b():
    sig = {"quarter_label": "2025Q4", "call_date": "2026-01-30",
           "forward_guidance": {"revenue_direction": "raised",
                                "guidance_horizon": "FY",
                                "key_guidance_quote": "we expect solid growth"},
           "secular_narrative": [], "qna_concerns": []}
    claims = ct._type_transcript("NVDA", sig, "HIGH")
    guide = [c for c in claims if c["driver"] == "revenue"]
    assert guide and guide[0]["tier"] == "B"
    assert guide[0]["polarity"] == "positive"      # raised → positive
    assert guide[0]["credibility_band"] == "HIGH"


def test_transcript_quantified_guidance_is_tier_a():
    sig = {"quarter_label": "2025Q4", "call_date": "2026-01-30",
           "forward_guidance": {"revenue_direction": "raised",
                                "guidance_horizon": "FY",
                                "key_guidance_quote": "revenue up 30% next year"},
           "secular_narrative": [], "qna_concerns": []}
    claims = ct._type_transcript("NVDA", sig, "HIGH")
    guide = [c for c in claims if c["driver"] == "revenue"]
    assert guide and guide[0]["tier"] == "A"       # quantified quote promotes


def test_transcript_narrative_is_tier_c():
    sig = {"quarter_label": "2025Q4", "call_date": "2026-01-30",
           "forward_guidance": {},
           "secular_narrative": [{"theme": "AI platform lead", "thesis": "moat",
                                  "time_horizon": "3-5yr"}],
           "qna_concerns": []}
    claims = ct._type_transcript("NVDA", sig, "HIGH")
    assert claims and all(c["tier"] == "C" for c in claims)


def test_segment_fraction_is_tier_a():
    segs = [{"name": "Data Center", "fraction_of_revenue": 0.78,
             "fy": 2025, "fp": "FY"}]
    claims = ct._type_segments("NVDA", segs)
    assert claims[0]["tier"] == "A"
    assert "78.0% of revenue" in claims[0]["claim_text"]


# ---------------------------------------------------------------------------
# Deterministic claim_id
# ---------------------------------------------------------------------------

def test_claim_id_deterministic_across_reextraction():
    """The SAME disclosure re-extracted must yield the SAME claim_id even when
    volatile fields (credibility band, tier context) differ — the property the
    grader-seat citations depend on."""
    payload = _risk_payload({"technology_risk": [
        {"title": "AI displacement", "description": "could cut revenue 20%",
         "segment_affected": "Cloud", "peer_analog": "none", "time_horizon": "long"}]})
    id_a = ct._type_risk_opp_items(
        "NVDA", payload, ct._RISK_CATS, polarity="negative",
        source="risk_factors", credibility_band="HIGH")[0]["claim_id"]
    id_b = ct._type_risk_opp_items(
        "NVDA", dict(payload), ct._RISK_CATS, polarity="negative",
        source="risk_factors", credibility_band="LOW")[0]["claim_id"]
    assert id_a == id_b


def test_claim_id_stable_under_whitespace_case_noise():
    """Minor casing/whitespace noise in the identifying text must NOT mint a
    new id (normalized text keys the hash)."""
    base = ct._mk_claim(
        symbol="NVDA", source="risk_factors", source_ref="ACC1|technology_risk",
        tier="C", driver=None, polarity="negative", horizon="long",
        dated_at="2026-01-01", text_str="AI Displacement.   Could cut Revenue")
    noisy = ct._mk_claim(
        symbol="NVDA", source="risk_factors", source_ref="ACC1|technology_risk",
        tier="C", driver=None, polarity="negative", horizon="long",
        dated_at="2026-01-01", text_str="ai displacement. could cut revenue")
    assert base["claim_id"] == noisy["claim_id"]


def test_transcript_narrative_claim_id_stable_under_theme_noise():
    """Finding #9: the transcript narrative/concern source_ref must key off the
    NORMALIZED theme/topic text, so Haiku casing/whitespace variants on
    re-extraction map to the SAME claim_id (grader citations don't rot)."""
    sig_a = {"quarter_label": "2025Q4", "call_date": "2026-01-30",
             "forward_guidance": {},
             "secular_narrative": [{"theme": "AI Platform  Lead", "thesis": "moat",
                                    "time_horizon": "3-5yr"}],
             "qna_concerns": [{"topic": "Gross Margin   Trajectory",
                               "analyst_concern": "sustainability",
                               "response_quality": "clear"}]}
    sig_b = {"quarter_label": "2025Q4", "call_date": "2026-01-30",
             "forward_guidance": {},
             "secular_narrative": [{"theme": "ai platform lead", "thesis": "moat",
                                    "time_horizon": "3-5yr"}],
             "qna_concerns": [{"topic": "gross margin trajectory",
                               "analyst_concern": "sustainability",
                               "response_quality": "clear"}]}
    a = ct._type_transcript("NVDA", sig_a, "HIGH")
    b = ct._type_transcript("NVDA", sig_b, "HIGH")
    ids_a = sorted(c["claim_id"] for c in a)
    ids_b = sorted(c["claim_id"] for c in b)
    assert ids_a == ids_b, "theme/topic casing noise minted new claim_ids"


def test_claim_id_differs_across_symbols_and_sources():
    a = ct._mk_claim(symbol="NVDA", source="risk_factors", source_ref="r1",
                     tier="A", driver=None, polarity="negative", horizon=None,
                     dated_at=None, text_str="same text")
    b = ct._mk_claim(symbol="AMD", source="risk_factors", source_ref="r1",
                     tier="A", driver=None, polarity="negative", horizon=None,
                     dated_at=None, text_str="same text")
    c = ct._mk_claim(symbol="NVDA", source="opportunities", source_ref="r1",
                     tier="A", driver=None, polarity="positive", horizon=None,
                     dated_at=None, text_str="same text")
    assert a["claim_id"] != b["claim_id"]
    assert a["claim_id"] != c["claim_id"]


# ---------------------------------------------------------------------------
# type_claims + persistence
# ---------------------------------------------------------------------------

def _seed_extractions(eng, now="2026-02-01"):
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO filing_risk_factors (symbol, as_of, accession_no, "
            "technology_risk, regulatory_risk, competitive_risk, "
            "supply_chain_risk, macro_risk, operational_risk, disruption_flag, "
            "summary, model_version) VALUES ('NVDA', :a, 'ACC1', :tr, '[]', "
            "'[]', '[]', :mr, '[]', 0, 'x', 'risk_v1')"
        ), {"a": now,
            "tr": json.dumps([{"title": "AI displacement",
                               "description": "could cut revenue 20%",
                               "segment_affected": "Cloud", "peer_analog": "none",
                               "time_horizon": "long", "severity": "HIGH"}]),
            "mr": json.dumps([{"title": "Recession",
                               "description": "general macro",
                               "segment_affected": "", "peer_analog": "none",
                               "time_horizon": "near", "severity": "MEDIUM"}])})
        c.execute(text(
            "INSERT INTO filing_opportunities (symbol, as_of, accession_no, "
            "technology_opportunity, regulatory_tailwind, market_expansion, "
            "demand_tailwind, competitive_advantage, disruption_winner, "
            "summary, model_version) VALUES ('NVDA', :a, 'ACC1', :t, '[]', "
            "'[]', :d, '[]', 0, 'x', 'opp_v1')"
        ), {"a": now,
            "t": json.dumps([{"title": "New GPU line",
                              "description": "expands TAM",
                              "segment_affected": "Data Center",
                              "peer_analog": "AMD MI300 ramp added share",
                              "time_horizon": "medium", "severity": "HIGH"}]),
            "d": json.dumps([])})
        c.execute(text(
            "INSERT INTO company_segments (symbol, period_end, segment_name, "
            "revenue, source, fy, fp, updated_at) VALUES "
            "('NVDA','2025-12-31','Data Center',78000,'fmp',2025,'FY',:u)"
        ), {"u": now})
        c.execute(text(
            "INSERT INTO company_segments (symbol, period_end, segment_name, "
            "revenue, source, fy, fp, updated_at) VALUES "
            "('NVDA','2025-12-31','Gaming',22000,'fmp',2025,'FY',:u)"
        ), {"u": now})


def test_type_claims_full_mix(patched):
    eng = patched
    _seed_extractions(eng)
    result = ct.type_claims("NVDA")
    assert result["ok"] is True
    counts = result["counts"]
    # 1 quantified risk (A) + 1 narrative risk (C) + 1 peer-analog opp (B)
    # + 2 segments (A) = 3A / 1B / 1C.
    assert counts["A"] == 3
    assert counts["B"] == 1
    assert counts["C"] == 1
    assert counts["total"] == 5
    # Deterministic ordering: all Tier A before B before C.
    tiers = [c["tier"] for c in result["claims"]]
    assert tiers == sorted(tiers, key=lambda t: {"A": 0, "B": 1, "C": 2}[t])


def test_run_claim_typer_flag_off(patched, monkeypatch):
    monkeypatch.setenv("XE_CLAIM_TYPER_ENABLED", "0")
    result = ct.run_claim_typer(["NVDA"])
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_run_claim_typer_persists_and_is_idempotent(patched, monkeypatch):
    monkeypatch.setenv("XE_CLAIM_TYPER_ENABLED", "1")
    eng = patched
    _seed_extractions(eng)
    r1 = ct.run_claim_typer(["NVDA"])
    assert r1["ok"] is True
    # No silent write failure: written matches total, none errored.
    assert r1["total_claims"] == 5
    assert r1["claims_written"] == 5
    assert r1["errored"] == 0
    rows = ct.fetch_claims("NVDA")
    assert len(rows) == 5
    # Re-run → same deterministic ids upsert in place (no duplication).
    r2 = ct.run_claim_typer(["NVDA"])
    assert r2["claims_written"] == 5
    assert r2["errored"] == 0
    assert len(ct.fetch_claims("NVDA")) == 5


def test_fetch_claims_tier_filter(patched, monkeypatch):
    monkeypatch.setenv("XE_CLAIM_TYPER_ENABLED", "1")
    eng = patched
    _seed_extractions(eng)
    ct.run_claim_typer(["NVDA"])
    a_only = ct.fetch_claims("NVDA", tier="A")
    assert a_only and all(c["tier"] == "A" for c in a_only)
    assert all(c["notch_cap"] == 4 for c in a_only)


def test_type_claims_empty_symbol():
    assert ct.type_claims("")["ok"] is True
    assert ct.type_claims("")["claims"] == []


def test_type_claims_no_data(patched):
    """A symbol with no extractions → ok, empty claim set (never raises)."""
    result = ct.type_claims("ZZZZ")
    assert result["ok"] is True
    assert result["counts"]["total"] == 0
