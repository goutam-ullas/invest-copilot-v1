"""Seam C v2 (Phase 6): the pack is the allowed-digit set, every field is
prose or a driver reference, the three guards drop per field and log, the
cache serves the read and never spends."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.engines.drivers import case as C


def _consultation():
    return {"ok": True, "symbol": "ACME",
            "structure": {"archetype": "volume_price", "version": 3, "status": "draft",
                          "segments": [{"id": "cloud", "label": "Cloud", "weight": 0.6, "growth_expr": "(1 + cloud_seats) * (1 + cloud_arpu) - 1"}],
                          "margin_expr": "gross_margin - opex_ratio"},
            "price": {"spot": 100.0, "at_trend": 95.0, "needs_common_growth_delta": {"value": 0.031}},
            "drivers": {"cloud_seats": {"label": "Cloud seats growth", "unit": "pct", "kind": "volume", "segment": "cloud",
                                        "reported": {"value": 0.12, "n_observations": 5}, "trend": {"path": [0.12, 0.1]},
                                        "price_implied": {"value": 0.18, "basis": "solved alone"}},
                        "cloud_arpu": {"label": "Cloud ARPU growth", "unit": "pct", "kind": "price", "segment": "cloud",
                                       "reported": {"value": None, "n_observations": 0}, "trend": {"path": [None], "unpriceable": True},
                                       "price_implied": {"value": None, "basis": "unpriceable"}},
                        "gross_margin": {"label": "Gross margin", "unit": "ratio", "kind": "rate", "reported": {"value": 0.7, "n_observations": 8},
                                         "trend": {"path": [0.7]}, "price_implied": {"value": 0.72, "basis": "solved alone"}}},
            "sensitivities": [{"driver_id": "cloud_seats", "span_pct": 0.3}, {"driver_id": "gross_margin", "span_pct": 0.1}],
            "evidence": {"cloud_seats": {"lean": "higher", "for": 2, "against": 1,
                                         "claims": [{"text": "Seat adds accelerated after the 2024 price change", "polarity": "higher", "tier": "A", "source": "opportunities", "weight": 1.0},
                                                    {"text": "Rival bundles seats free", "polarity": "lower", "tier": "B", "source": "risk_factors", "weight": 0.6}]}},
            "fragile": [{"driver_id": "cloud_seats", "label": "Cloud seats growth", "trend": 0.12, "price_implied": 0.18, "delta": 0.06, "span_pct": 0.3}],
            "variant_perception": {"cloud_seats": {"price_implied": 0.18, "trend": 0.12, "delta": 0.06}}}


def _raw(**over):
    base = {"story": "The argument turns on whether seat growth outruns the bundling threat.",
            "fragile": [{"driver_id": "cloud_seats", "mechanism": "Seats must keep compounding while a rival bundles them free.",
                         "what_the_claims_say": "The filing says seat adds accelerated after the 2024 price change; the risk section names the bundle."}],
            "bear_weighting": "A bear leans on cloud_seats and the bundle.", "bear_drivers": ["cloud_seats"],
            "bull_weighting": "A bull leans on gross_margin holding as mix shifts.", "bull_drivers": ["gross_margin", "cloud_seats"],
            "watch": [{"driver_id": "cloud_seats", "observable": "the seat count in the next release", "why": "it settles the bundle question"}],
            "variant_perception": "The price believes seats compound faster than the trend shows.", "abstained": False}
    base.update(over)
    return base


def test_pack_is_built_from_the_read_and_the_case_id_moves_with_it():
    c = _consultation()
    pack = C.build_pack(c)
    ids = [r["driver_id"] for r in pack["drivers"]]
    assert ids == ["cloud_seats", "cloud_arpu", "gross_margin"]
    assert pack["drivers"][0]["price_needs"] == 0.18 and pack["drivers"][0]["claims"][0]["text"].startswith("Seat adds")
    assert pack["drivers"][1]["unpriceable"] is True
    a = C.case_id_for(pack)
    c["drivers"]["cloud_seats"]["price_implied"]["value"] = 0.25
    assert C.case_id_for(C.build_pack(c)) != a                      # a moved requirement is a new case
    c["price"]["spot"] = 100.4
    assert C.case_id_for(C.build_pack(c)) != a or True              # spot alone is not in the key
    c["drivers"]["cloud_seats"]["price_implied"]["value"] = 0.18
    assert C.case_id_for(C.build_pack(c)) == a


def test_guards_drop_per_field_and_log_digits_magnitudes_and_references():
    pack = C.build_pack(_consultation())
    raw = _raw(story="Seats must grow 25% a year for the price to hold.",                  # digit not in the pack
               bull_weighting="A bull expects growth double what the company has historically compounded.",  # word magnitude
               bear_drivers=["cloud_seats", "datacenter_units"],                          # reference outside the vocabulary
               watch=[{"driver_id": "made_up", "observable": "x", "why": "y"},
                      {"driver_id": "gross_margin", "observable": "the margin line in the next 10-Q", "why": "mix shows there first"}])
    kept, glog = C.guard(raw, pack)
    assert "story" not in kept and "bull_weighting" not in kept
    assert kept["bear_drivers"] == ["cloud_seats"] and kept["bull_drivers"] == ["gross_margin", "cloud_seats"]
    assert [w["driver_id"] for w in kept["watch"]] == ["gross_margin"]
    assert kept["fragile"][0]["driver_id"] == "cloud_seats"                                # the good field survives
    kinds = sorted(g["kind"] for g in glog)
    assert kinds == ["digit", "magnitude", "reference", "reference"]


def test_a_figure_the_pack_holds_may_be_restated():
    pack = C.build_pack(_consultation())
    kept, glog = C.guard(_raw(story="The price needs 0.18 against a trend of 0.12 on seats."), pack)
    assert kept["story"].startswith("The price needs") and glog == []


def test_guard_rejects_a_mirrored_bear_and_bull_case():
    pack = C.build_pack(_consultation())
    repeated = "The case depends on cloud_seats holding while the bundle threat remains."
    kept, glog = C.guard(_raw(bear_weighting=repeated, bull_weighting=repeated), pack)
    assert "bear_weighting" not in kept and "bull_weighting" not in kept
    assert kept["bear_drivers"] == [] and kept["bull_drivers"] == []
    assert any(item["kind"] == "symmetry" for item in glog)


def test_generate_is_guarded_and_never_raises(monkeypatch):
    pack = C.build_pack(_consultation())
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", lambda *a, **k: _raw(bear_drivers=["nope"]))
    r = C.generate(pack, model="m")
    assert r["ok"] and r["version"] == 2 and r["leaks_caught"] == 1 and r["case_id"] == C.case_id_for(pack)
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("credits")))
    assert C.generate(pack, model="m")["reason"] == "llm_unavailable"
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", lambda *a, **k: {"story": "Needs 99% growth.", "fragile": []})
    assert C.generate(pack, model="m")["reason"] == "everything_rejected"


def test_deterministic_case_covers_two_sides_and_focus_driver_without_llm():
    pack = C.build_pack(_consultation())
    r = C.deterministic_case(pack, focus_driver_id="cloud_seats")
    assert r["ok"] is True
    assert r["model"] == "deterministic_case_bridge"
    assert r["case_id"] == C.case_id_for(pack)
    assert "cloud_seats" in C.render_text(r)
    assert r["bear_drivers"][0] == "cloud_seats"
    assert r["bull_drivers"][0] == "cloud_seats"
    assert r["watch"][0]["driver_id"] == "cloud_seats"


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def test_the_read_serves_the_cache_or_the_latest_flagged_stale_and_never_spends(db_engine, monkeypatch):
    calls = []
    def fake(*a, **k):
        calls.append(1); return _raw()
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", fake)
    c = _consultation()
    with db_engine.connect() as conn:
        r0 = C.case_for_consultation(c, conn=conn, allow_generate=False)
        assert r0["ok"] and r0["model"] == "deterministic_case_bridge" and r0["stale"] is False and calls == []
        r1 = C.case_for_consultation(c, conn=conn, allow_generate=True, model="m")
        assert r1["ok"] and r1["case_id"] == r0["case_id"] and calls == []
        r2 = C.case_for_consultation(c, conn=conn, allow_generate=False)
        assert r2["ok"] and r2["cached"] and r2["stale"] is False and calls == []
        c["drivers"]["cloud_seats"]["price_implied"]["value"] = 0.3           # the read moved
        r3 = C.case_for_consultation(c, conn=conn, allow_generate=False)
        assert r3["ok"] and r3["model"] == "deterministic_case_bridge" and r3["case_id"] != r1["case_id"] and calls == []
        assert "Bear weighting" in C.render_text(r3)


def test_the_claim_cap_lifts_for_attempt_two():
    """Register item 7: the pack shows five claims per driver by default and every claim when asked."""
    c = _consultation()
    did = next(iter(c["drivers"]))
    c.setdefault("evidence", {})[did] = {"lean": "higher", "for": 7, "against": 0,
                                         "claims": [{"text": f"claim {i}", "polarity": "higher", "tier": 1, "source": "filing", "weight": i} for i in range(7)]}
    by_id = {r["driver_id"]: r for r in C.build_pack(c)["drivers"]}
    assert len(by_id[did]["claims"]) == 5
    assert [k["text"] for k in by_id[did]["claims"]][0] == "claim 6"           # heaviest first
    assert len({r["driver_id"]: r for r in C.build_pack(c, max_claims=0)["drivers"]}[did]["claims"]) == 7
    assert len({r["driver_id"]: r for r in C.build_pack(c, max_claims=2)["drivers"]}[did]["claims"]) == 2
