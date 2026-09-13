"""Seam A (structure authoring) and storage: admitted only by the identity
check; the fallback always exists; drafts serve labelled; rejects never serve."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.engines.drivers import store as S
from app.engines.drivers import structure_author as SA
from tests.test_driver_model import _seed  # noqa: F401  (fixture helper)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr(SA, "_enrichment", lambda s: {"sector": "Technology", "industry": "Semiconductors"})
    monkeypatch.setattr(SA, "_business_text", lambda s, c, limit=0: "")
    monkeypatch.setattr(SA, "_transcript_text", lambda s, limit=0: "")
    # The stated-metric rule (fix plan, step 1): these decompositions are admitted
    # because the company states seats, ARPU and units in its releases.
    monkeypatch.setattr("app.engines.drivers.stated_kpis.stated_kpis", lambda s, c, region="us", **k: {
        "seats": {"name": "Seats", "unit": "pct", "n_releases_stated": 4, "example": "Seats grew 12%."},
        "arpu": {"name": "ARPU", "unit": "pct", "n_releases_stated": 4, "example": "ARPU grew 3%."},
        "units": {"name": "Units", "unit": "pct", "n_releases_stated": 4, "example": "Units grew 5%."}})
    return eng


def _good_llm(*a, **k):
    return {"archetype": "volume_price",
            "segments": [{"id": "cloud", "drivers": [{"id": "cloud_seats", "label": "Seats", "unit": "pct", "kind": "volume",
                                                       "history_source": "transcript"},
                                                      {"id": "cloud_arpu", "label": "ARPU", "unit": "pct", "kind": "price",
                                                       "history_source": "transcript"}],
                          "growth_expr": "(1 + cloud_seats) * (1 + cloud_arpu) - 1"},
                         {"id": "devices", "drivers": [{"id": "device_units", "label": "Units", "unit": "pct", "kind": "volume",
                                                        "history_source": "transcript"}],
                          "growth_expr": "device_units"},
                         {"id": "not_a_segment", "drivers": [{"id": "x"}], "growth_expr": "x"}],
            "margin_drivers": [{"id": "gross_margin", "label": "GM", "unit": "ratio", "kind": "rate", "history_source": "xbrl"},
                               {"id": "opex_ratio", "label": "Opex", "unit": "ratio", "kind": "cost", "history_source": "xbrl"}],
            "margin_expr": "gross_margin - opex_ratio", "rationale": "Seats x ARPU for cloud; devices lack a disclosed split."}


def test_authoring_stores_a_draft_on_our_segment_layer(db_engine, monkeypatch):
    _seed(db_engine)
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _good_llm)
    with db_engine.connect() as c:
        out = SA.author_structure("ACME", "us", conn=c)
        assert out["ok"] and out["status"] == "draft" and out["identity"]["ok"]
        row = S.latest_structure(c, "ACME")
    assert row["status"] == "draft" and row["authored_by"] == SA.AUTHOR_MODEL
    segs = {s["id"]: s for s in row["structure"]["segments"]}
    assert set(segs) == {"cloud", "devices"}                         # the model's extra segment was ignored
    assert segs["cloud"]["weight"] == pytest.approx(0.6, abs=0.01)  # weights are the data's, not the model's
    assert [d["id"] for d in segs["cloud"]["drivers"]] == ["cloud_seats", "cloud_arpu"]
    dec = {d["segment"]: d["status"] for d in row["identity"]["decomposition"]}
    assert dec["cloud"] == "unverified" and dec["devices"] == "identity"
    # the fallback still exists underneath, as version 1
    assert S.latest_structure(db_engine.connect(), "ACME", statuses=("fallback",))["version"] == 1


def test_bad_arithmetic_is_rejected_with_reasons_and_the_fallback_serves(db_engine, monkeypatch):
    _seed(db_engine)
    def bad(*a, **k):
        o = _good_llm()
        o["segments"][0]["growth_expr"] = "__import__('os').system('x')"
        return o
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", bad)
    with db_engine.connect() as c:
        out = SA.author_structure("ACME", "us", conn=c)
        assert out["ok"] is False and out["status"] == "rejected"
        assert any("growth_expr" in r for r in out["reasons"])
        assert S.latest_structure(c, "ACME")["status"] == "fallback"         # rejected never serves


def test_model_failure_leaves_the_fallback_with_the_reason(db_engine, monkeypatch):
    _seed(db_engine)
    def boom(*a, **k):
        raise RuntimeError("credit balance is too low")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", boom)
    with db_engine.connect() as c:
        out = SA.author_structure("ACME", "us", conn=c)
        assert out["status"] == "fallback" and out["reasons"][0].startswith("llm_unavailable")
        assert S.latest_structure(c, "ACME")["status"] == "fallback"


def test_review_activates_one_version_and_serving_order_holds(db_engine, monkeypatch):
    _seed(db_engine)
    # The second authoring must land on a DIFFERENT shape: the same shape stores
    # no new version (2026-09-13).
    calls = []
    def varied(*a, **k):
        calls.append(1)
        out = _good_llm()
        if len(calls) > 1:
            d = out["segments"][0]["drivers"][0]
            d["id"] = d["id"] + "_v2"
            out["segments"][0]["growth_expr"] = out["segments"][0]["growth_expr"].replace(d["id"][:-3], d["id"])
        return out
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", varied)
    with db_engine.connect() as c:
        SA.author_structure("ACME", "us", conn=c)
        SA.author_structure("ACME", "us", conn=c, force=True)
        drafts = [r for r in S.list_structures(c, status="draft") if r["symbol"] == "ACME"]
        assert len(drafts) == 2
        assert S.set_status(c, "ACME", "us", drafts[-1]["version"], "active", reviewed_by="project_owner")
        row = S.latest_structure(c, "ACME")
        assert row["status"] == "active" and row["reviewed_by"] == "project_owner"
        assert S.set_status(c, "ACME", "us", drafts[0]["version"], "active", reviewed_by="project_owner")
        assert len([r for r in S.list_structures(c, status="active") if r["symbol"] == "ACME"]) == 1
        assert S.set_status(c, "ACME", "us", 99, "active", reviewed_by="x") is False


def test_already_authored_is_not_re_authored_without_force(db_engine, monkeypatch):
    _seed(db_engine)
    calls = []
    def counted(*a, **k):
        calls.append(1); return _good_llm()
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", counted)
    with db_engine.connect() as c:
        SA.author_structure("ACME", "us", conn=c)
        out = SA.author_structure("ACME", "us", conn=c)
        assert out["reasons"] == ["already authored"] and len(calls) == 1


def test_budget_collapses_the_smallest_segments_and_says_so(db_engine, monkeypatch):
    """Six segments x two drivers overflows the ten-driver vocabulary; the
    budget collapses the smallest segments to one growth driver each and
    records which, rather than rejecting a sound decomposition."""
    from app.engines.drivers.structure_author import _merge, MAX_DRIVERS_TOTAL
    segs = [{"id": f"s{i}", "label": f"S{i}", "weight": w, "source": "company_segments"}
            for i, w in enumerate([0.40, 0.25, 0.15, 0.10, 0.06, 0.04])]
    out = {"archetype": "volume_price", "margin_expr": "gm - ox",
           "margin_drivers": [{"id": "gm", "unit": "ratio"}, {"id": "ox", "unit": "ratio"}],
           "segments": [{"id": s["id"], "growth_expr": f"(1 + s{i}_units) * (1 + s{i}_asp) - 1",
                         "drivers": [{"id": f"s{i}_units", "unit": "pct"}, {"id": f"s{i}_asp", "unit": "pct"}]}
                        for i, s in enumerate(segs)]}
    structure = _merge({"segment_layer": segs}, out)
    n = sum(len(s["drivers"]) for s in structure["segments"]) + len(structure["margin_drivers"])
    assert n <= MAX_DRIVERS_TOTAL
    # 14 drivers -> 10 needs four collapses, smallest first; each collapse frees one slot
    assert structure["collapsed"] == ["s5", "s4", "s3", "s2"]
    s5 = next(s for s in structure["segments"] if s["id"] == "s5")
    assert s5["drivers"][0]["id"] == "s5_growth" and s5["growth_expr"] == "s5_growth"
    for big in ("s0", "s1"):                                          # the largest keep their decomposition
        seg = next(s for s in structure["segments"] if s["id"] == big)
        assert [d["id"] for d in seg["drivers"]] == [f"{big}_units", f"{big}_asp"]
    from app.engines.drivers.model import validate_structure
    assert validate_structure(structure) == []
