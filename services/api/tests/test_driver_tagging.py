"""Seam B (Phase 5): rules keep precedence, the vocabulary is closed, the
cache serves the read path, and the evidence read is direction only."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.engines.drivers import tagging as T
from app.engines.drivers.store import store_structure


def _structure():
    return {"archetype": "volume_price",
            "segments": [{"id": "cloud", "label": "Cloud", "weight": 0.6, "source": "company_segments",
                          "drivers": [{"id": "cloud_seats", "label": "Cloud seats growth", "unit": "pct", "kind": "volume"},
                                      {"id": "cloud_arpu", "label": "Cloud ARPU growth", "unit": "pct", "kind": "price"}],
                          "growth_expr": "(1 + cloud_seats) * (1 + cloud_arpu) - 1"},
                         {"id": "devices", "label": "Devices", "weight": 0.4, "source": "company_segments",
                          "drivers": [{"id": "device_units", "label": "Device units growth", "unit": "pct", "kind": "volume"}],
                          "growth_expr": "device_units"}],
            "margin_drivers": [{"id": "gross_margin", "label": "Gross margin", "unit": "ratio", "kind": "rate"},
                               {"id": "opex_ratio", "label": "Opex / revenue", "unit": "ratio", "kind": "cost"}],
            "margin_expr": "gross_margin - opex_ratio"}


def _claim(cid, source, text="x", tier="B", driver=None, cj=None, band=None):
    return {"claim_id": cid, "source": source, "tier": tier, "claim_text": text, "driver": driver,
            "claim_json": cj or {}, "credibility_band": band, "polarity": "neutral"}


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as c:
        store_structure(c, "ACME", "us", _structure(), status="draft", identity={"ok": True}, authored_by="t")
        c.commit()
    return eng


def test_vocabulary_is_the_structures_drivers_with_definitions():
    v = T.vocabulary(_structure())
    assert [x["id"] for x in v] == ["cloud_seats", "cloud_arpu", "device_units", "gross_margin", "opex_ratio"]
    assert "segment: Cloud" in v[0]["definition"] and "company-wide" in v[3]["definition"]
    assert "- none:" in T.vocabulary_text(v)


def test_rules_keep_precedence_for_segment_and_guidance_claims():
    s = _structure()
    seg = T.rule_tag(_claim("a", "segment", driver="Cloud [member]"), s)
    assert seg["driver_id"] == "cloud_seats" and seg["source"] == "rule:segment" and seg["polarity"] == "unclear"
    rev = T.rule_tag(_claim("b", "transcript", cj={"axis": "revenue_direction", "direction": "raised"}), s)
    assert rev["driver_id"] is None and rev["scope"] == "growth" and rev["polarity"] == "higher"   # no consolidated driver: broadcast
    mar = T.rule_tag(_claim("c", "transcript", cj={"axis": "margin_direction", "direction": "lowered"}), s)
    assert mar["driver_id"] == "gross_margin" and mar["polarity"] == "lower"
    capex = T.rule_tag(_claim("d", "transcript", cj={"axis": "capex_direction", "direction": "raised"}), s)
    assert capex["driver_id"] is None and capex["scope"] is None
    assert T.rule_tag(_claim("e", "risk_factors"), s) is None                                     # the model's to tag
    assert T.rule_tag(_claim("f", "transcript", cj={"kind": "secular_narrative"}), s) is None
    total = dict(s, segments=[{"id": "total", "label": "Total", "drivers": [{"id": "revenue_growth", "unit": "pct"}]}])
    assert T.rule_tag(_claim("b", "transcript", cj={"axis": "revenue_direction", "direction": "raised"}), total)["driver_id"] == "revenue_growth"


def test_an_answer_outside_the_vocabulary_is_none():
    v = T.vocabulary(_structure())
    assert T.validate_tag({"driver_id": "datacenter_units", "polarity": "higher", "confidence": 0.9}, v)["driver_id"] is None
    t = T.validate_tag({"driver_id": "cloud_arpu", "polarity": "UP", "confidence": "1.4"}, v)
    assert t == {"driver_id": "cloud_arpu", "polarity": "unclear", "confidence": 1.0, "reason": ""}
    assert T.validate_tag({"driver_id": "none", "confidence": 0.7}, v)["confidence"] == 0.7
    assert T.validate_tag(None, v)["driver_id"] is None


def test_model_tag_never_raises_and_an_outage_is_not_an_answer(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("credits")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", boom)
    t = T.model_tag(_claim("a", "risk_factors"), T.vocabulary(_structure()), "ACME", "m")
    assert t["source"] == "model:unavailable" and t["driver_id"] is None


def test_tag_claims_uses_rules_then_cache_then_model_and_caches_only_the_model(db_engine, monkeypatch):
    calls = []
    def fake(system, user, schema, model):
        calls.append(model)
        return {"driver_id": "cloud_arpu", "polarity": "higher", "confidence": 0.8, "reason": "pricing"}
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", fake)
    monkeypatch.setattr(T, "_company_name", lambda s, c: "Acme")
    claims = [_claim("seg", "segment", driver="Devices"), _claim("r1", "opportunities", "pricing power")]
    with db_engine.connect() as c:
        r = T.tag_claims("ACME", "us", conn=c, claims=claims, run_model=True, model="m1")
        assert r["counts"] == {"rule": 1, "cached": 0, "model": 1, "pending": 0, "unavailable": 0, "persisted": 2, "fresh": 2}
        assert r["tags"]["seg"]["driver_id"] == "device_units" and r["tags"]["r1"]["driver_id"] == "cloud_arpu"
        assert calls == ["m1"]
        r2 = T.tag_claims("ACME", "us", conn=c, claims=claims, run_model=True, model="m1")
        assert r2["counts"]["cached"] == 1 and calls == ["m1"]                  # the cache answered
        r3 = T.tag_claims("ACME", "us", conn=c, claims=claims + [_claim("r2", "risk_factors")], run_model=False)
        assert r3["counts"]["pending"] == 1 and r3["tags"]["r2"]["source"] == "pending"
        assert r3["counts"]["persisted"] == 0 and r3["counts"]["fresh"] == 0           # nothing new on a read
        assert calls == ["m1"]                                                  # the read path never calls the model


def test_evidence_is_direction_only_weighted_by_tier_and_credibility():
    s = _structure()
    claims = [_claim("a", "opportunities", tier="A"), _claim("b", "risk_factors", tier="B", band="LOW"),
              _claim("c", "risk_factors", tier="C"), _claim("g", "transcript", tier="B", band="HIGH",
                                                          cj={"axis": "revenue_direction", "direction": "raised"}),
              _claim("lo", "risk_factors", tier="A")]
    tags = {"a": {"driver_id": "cloud_arpu", "polarity": "higher", "confidence": 0.9, "source": "model"},
            "b": {"driver_id": "cloud_arpu", "polarity": "lower", "confidence": 0.9, "source": "model"},
            "c": {"driver_id": "cloud_arpu", "polarity": "lower", "confidence": 0.9, "source": "model"},
            "g": {"driver_id": None, "scope": "growth", "polarity": "higher", "confidence": 1.0, "source": "rule:guidance"},
            "lo": {"driver_id": "opex_ratio", "polarity": "higher", "confidence": 0.3, "source": "model"}}
    ev = T.evidence_by_driver(s, claims, tags)
    arpu = ev["cloud_arpu"]
    assert arpu["for"] == 1 and arpu["against"] == 2
    assert arpu["net"] == pytest.approx(1.0 - 0.6 * 0.3 - 0.5, abs=1e-6)       # tier A for, low-credibility B and C against
    assert arpu["lean"] == "mixed"                                              # |net| 0.32 < 0.5
    assert ev["cloud_seats"]["lean"] == "higher" and ev["cloud_seats"]["claims"][0]["broadcast"]   # guidance broadcast to carriers
    assert ev["device_units"]["lean"] == "higher" and ev["cloud_arpu"]["claims"][0]["broadcast"] is False
    assert ev["opex_ratio"]["lean"] is None and ev["opex_ratio"]["basis"] == "no tagged claims"   # below the confidence floor
    assert all("magnitude" not in (v["basis"] or "") for v in ev.values())
    assert not any(isinstance(v.get("lean"), (int, float)) for v in ev.values())


def test_type_claims_attaches_tags_from_rules_and_cache_only(db_engine, monkeypatch):
    from app.engines.expectations import claim_typer as CT
    monkeypatch.setattr("app.engines.risk_factors_engine.get_latest_risks", lambda s: {
        "as_of": "2026-01-01", "accession_no": "0001", "competitive_risk": [{"title": "Rivals cut price", "description": "ASP pressure"}]})
    monkeypatch.setattr("app.engines.opportunities_engine.get_latest_opportunities", lambda s: None)
    monkeypatch.setattr("app.engines.transcript_extraction.get_latest_transcript_signals", lambda s: None)
    monkeypatch.setattr("app.engines.segment_engine.get_segment_historicals", lambda s, conn=None, axis=None: [
        {"name": "Cloud", "fraction_of_revenue": 0.6, "fy": 2025, "fp": "FY"}])
    monkeypatch.setattr("app.engines.quant_briefing.get_guidance_track_record", lambda s, c: {})
    boom = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("must not be called on read"))
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", boom)
    with db_engine.connect() as c:
        r = CT.type_claims("ACME", "us", conn=c, with_driver_tags=True)
    by = {x["source"]: x for x in r["claims"]}
    assert by["segment"]["driver_id"] == "cloud_seats" and by["segment"]["tag_source"] == "rule:segment"
    assert by["risk_factors"]["driver_id"] is None and by["risk_factors"]["tag_source"] == "pending"
    assert r["driver_tags"] == {"rule": 1, "cached": 0, "model": 0, "pending": 1, "unavailable": 0, "persisted": 0, "fresh": 1}


def test_a_carrier_inherits_its_segments_evidence_counting_each_claim_once():
    s = _structure()
    claims = [_claim("a", "opportunities", tier="A"), _claim("b", "risk_factors", tier="A"), _claim("c", "risk_factors", tier="C")]
    tags = {"a": {"driver_id": "cloud_seats", "polarity": "higher", "confidence": 0.9, "source": "model"},
            "b": {"driver_id": "cloud_arpu", "polarity": "lower", "confidence": 0.9, "source": "model"},
            "c": {"driver_id": "cloud_arpu", "polarity": "lower", "confidence": 0.9, "source": "model"}}
    ev = T.evidence_by_driver(s, claims, tags)
    car = T.aggregate_evidence([ev["cloud_seats"], ev["cloud_arpu"], ev["cloud_seats"]], "2 drivers")
    assert car["for"] == 1 and car["against"] == 2 and len(car["claims"]) == 3       # the repeated part counted once
    assert car["lean"] == "lower" and car["net"] == pytest.approx(1.0 - 1.0 - 0.5) and car["aggregated"]
    assert T.aggregate_evidence([], "0 drivers")["lean"] is None


def test_a_drag_driver_reads_through_its_sign_in_the_segments_growth():
    s = _structure()
    s["segments"][0]["drivers"].append({"id": "cloud_churn_drag", "label": "Churn drag", "unit": "pct", "kind": "mix"})
    s["segments"][0]["growth_expr"] = "(1 + cloud_seats) * (1 + cloud_arpu) - 1 - cloud_churn_drag"
    signs = T.driver_signs(s, "cloud")
    assert signs == {"cloud_seats": 1.0, "cloud_arpu": 1.0, "cloud_churn_drag": -1.0}
    ev = T.evidence_by_driver(s, [_claim("d", "risk_factors", tier="A")],
                              {"d": {"driver_id": "cloud_churn_drag", "polarity": "higher", "confidence": 0.9, "source": "model"}})
    car = T.aggregate_evidence([ev["cloud_churn_drag"]], "1 driver", signs)
    assert car["lean"] == "lower" and car["against"] == 1 and car["claims"][0]["polarity"] == "lower"   # higher drag = lower growth



def test_a_claim_about_the_price_is_kept_beside_the_read_with_scope_valuation():
    """Register 78, phase 4: the multiple, rates, buybacks, flows are about the price, not a line."""
    from app.engines.drivers import tagging as T
    vocab = [{"id": "revenue_growth", "label": "Revenue growth", "unit": "pct", "kind": "growth"}]
    t = T.validate_tag({"driver_id": "none", "polarity": "higher", "confidence": 0.8, "scope": "valuation", "reason": "trades at 30x"}, vocab)
    assert t["driver_id"] is None and t["scope"] == "valuation" and t["polarity"] == "higher" and t["confidence"] == 0.8
    plain = T.validate_tag({"driver_id": "none", "polarity": "higher", "confidence": 0.8, "reason": "governance"}, vocab)
    assert plain["scope"] is None and plain["polarity"] == "unclear"
    structure = {"segments": [{"id": "total", "weight": 1.0, "drivers": [{"id": "revenue_growth"}], "growth_expr": "revenue_growth"}], "margin_drivers": []}
    claims = [{"claim_id": "c1", "claim_text": "The shares trade at 30x forward EBITDA, a premium to peers", "tier": "A", "source": "filing"},
              {"claim_id": "c2", "claim_text": "Revenue grew 20%", "tier": "A", "source": "filing"}]
    tags = {"c1": {"driver_id": None, "scope": "valuation", "polarity": "higher", "confidence": 0.9, "source": "model"},
            "c2": {"driver_id": "revenue_growth", "polarity": "higher", "confidence": 0.9, "source": "model"}}
    ev = T.evidence_by_driver(structure, claims, tags)
    assert ev["revenue_growth"]["for"] == 1 and ev["_valuation"]["for"] == 1 and ev["_valuation"]["claims"][0]["claim_id"] == "c1"
    assert "about the price, not the business" in ev["_valuation"]["basis"]
