"""The read critic (2026-09-13): the packet, the closed vocabulary, the scrub, the policy, the store."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import critic as CR


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def _read():
    return {"ok": True, "symbol": "UBER", "structure": {"version": 9, "status": "draft", "archetype": "marketplace", "collapsed": ["mobility"],
                                                        "segments": [{"id": "mobility", "weight": 0.57, "growth_expr": "mobility_growth"}]},
            "price": {"spot": 71.67, "at_trend": 56.16, "model_baseline": 68.72, "needs_common_growth_delta": {"value": 0.17}, "street_total": {"path": [0.11, 0.15]}},
            "expectations": {"sentence": {"text": "For today's price to be right, GAAP operating margin has to run at about 39.1%...", "sub": "x", "parts": {"driver_id": "operating_margin"}}},
            "drivers": {"mobility_growth": {"label": "Mobility revenue", "unit": "pct", "kind": "growth", "segment": "mobility",
                                            "reported": {"value": 0.18, "period_end": "2025-12-31", "basis": "annual observation", "n_observations": 5},
                                            "trend": {"path": [0.18]}, "price_implied": {"value": 0.457}, "evidence_implied": {"lean": "lower", "for": 2, "against": 4}},
                        "operating_margin": {"label": "GAAP operating margin", "unit": "ratio", "kind": "rate",
                                             "reported": {"value": 0.133, "period_end": "2026-06-30", "basis": "quarterly print", "n_observations": 43},
                                             "trend": {"path": [0.133]}, "price_implied": {"value": 0.39}, "evidence_implied": {"lean": "lower", "for": 2, "against": 3}}},
            "sensitivities": [{"driver_id": "operating_margin", "shock_size": 0.35, "shock_basis": "1 sd of 34 observations", "span_pct": 0.9}],
            "audit": {"flags": [{"code": "stale_print", "severity": "high", "text": "x"}], "checks": {"newest_reported_period": "2026-06-30", "street": [], "kernel_gap": -0.216, "bridge": {"text": "b"}}},
            "case": {"ok": True, "story": "Mobility revenue grew 1% while gross bookings grew 22%: the take rate is the story."}}


def test_the_packet_carries_what_a_reviewer_reads():
    p = CR.packet(_read())
    assert p["symbol"] == "UBER" and p["price"]["at_trend"] == 56.16 and p["sentence"].startswith("For today's price")
    assert p["drivers"]["mobility_growth"]["last_print"]["period_end"] == "2025-12-31" and p["drivers"]["mobility_growth"]["evidence"]["against"] == 4
    assert p["audit"]["flags"][0]["code"] == "stale_print" and p["audit"]["checks"]["newest_reported_period"] == "2026-06-30"
    assert "take rate" in p["case"]


def test_findings_keep_the_closed_vocabulary_and_drop_verdict_sentences():
    fake = lambda system, user, schema, model: {"findings": [
        {"code": "wrong_lever", "severity": "high", "driver_id": "operating_margin", "text": "The headline is the margin; the business is being decided on the take rate. Investors should buy the dip.", "fix": "Lead with the mobility take rate."},
        {"code": "made_up_code", "severity": "urgent", "driver_id": None, "text": "Something else.", "fix": ""},
        {"code": "case_generic", "severity": "low", "text": "The bull case is attractive at these levels.", "fix": "x"},
        "not a dict"], "read_summary": "The read leans on a stale annual print; the stock is a strong buy."}
    r = CR.critique(_read(), model="m", call=fake)
    assert r["ok"] and [f["code"] for f in r["findings"]] == ["wrong_lever", "other"]           # the verdict-only finding was scrubbed empty and dropped
    assert r["findings"][0]["text"] == "The headline is the margin; the business is being decided on the take rate."
    assert r["findings"][1]["severity"] == "medium"
    assert r["read_summary"] == "The read leans on a stale annual print;" or "buy" not in r["read_summary"]


def test_the_policy_runs_once_per_version_then_after_thirty_days_under_the_cap(db_engine, monkeypatch):
    monkeypatch.setattr(CR, "ENABLED", True)
    fake = lambda system, user, schema, model: {"findings": [], "read_summary": "sound"}
    with db_engine.connect() as c:
        assert CR.should_run(c, "UBER", "us", 9) == (True, "no critique for this version")
        r = CR.run(c, _read(), "us", call=fake)
        assert r["ok"] and CR.latest(c, "UBER", "us", 9)["read_summary"] == "sound"
        ok, why = CR.should_run(c, "UBER", "us", 9)
        assert not ok and "critiqued 0 days ago" in why
        old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
        c.execute(text("UPDATE driver_read_audits SET critic_at = :t"), {"t": old}); c.commit()
        assert CR.should_run(c, "UBER", "us", 9)[0] is True
        monkeypatch.setattr(CR, "DAILY_CAP", 0)
        assert CR.should_run(c, "UBER", "us", 10)[1].startswith("daily cap")
        assert CR.run(c, _read(), "us", call=fake)["skipped"] is True
    monkeypatch.setattr(CR, "ENABLED", False)
    with db_engine.connect() as c:
        assert CR.should_run(c, "UBER", "us", 9) == (False, "disabled")


def test_seeding_a_defect_changes_one_thing_and_blinds_the_audit_to_it():
    from scripts.read_critic_test import seed_defect, GENERIC_CASE
    base = _read()
    s = seed_defect(base, "stale_print")
    assert s["drivers"]["operating_margin"]["reported"]["period_end"] == "2025-12-28"                # the headline line moved back two quarters
    assert not [f for f in s["audit"]["flags"] if f["code"] == "stale_print"] and base["drivers"]["operating_margin"]["reported"]["period_end"] == "2026-06-30"
    b = seed_defect(base, "broken_shock")
    assert b["sensitivities"][0]["shock_size"] == pytest.approx(1.75) and b["expectations"]["sentence"]["sub"] is None
    g = seed_defect(base, "case_generic")
    assert g["case"]["story"] == GENERIC_CASE and "take rate" in base["case"]["story"]
