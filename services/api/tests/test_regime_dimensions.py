"""Growth/inflation regimes use fresh directional evidence and persist its vintage."""
from __future__ import annotations

import hashlib
import json
import base64
from datetime import date, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import create_engine, text

from app.engines.macro_regime import (
    classify_growth_inflation,
    classify_regime,
    get_latest_regime,
    refresh_macro_regime,
)
from app.engines.macro_panel import _regime_indicator_metadata
from app.fund_policy.scenario_foundation import validate_regime_evidence
from app.migrations.runner import run_migrations

pytestmark = pytest.mark.unit


GROWTH = ("gdpnow", "lei_yoy", "payems_mom", "retail_yoy")
INFLATION = ("cpi_yoy", "core_cpi_yoy", "pce_yoy", "t5yifr")


def _panel(
    values: dict[str, float], directions: dict[str, str], *,
    stale: set[str] | None = None, accelerations: dict[str, str] | None = None,
):
    stale = stale or set()
    accelerations = accelerations or {}
    metadata = {}
    for key in values:
        is_stale = key in stale
        metadata[key] = {
            "asof_date": "2026-08-02" if not is_stale else "2025-12-01",
            "age_days": 1 if not is_stale else 245,
            "max_age_days": 50,
            "fresh": not is_stale,
            "freshness_score": 1.0 if not is_stale else 0.0,
            "direction": directions.get(key, "insufficient_data"),
            "acceleration_direction": accelerations.get(key, "insufficient_data"),
            "available_at": "2026-08-02",
            "retrieved_at": "2026-08-02",
            "source": "fixture_point_in_time_store",
            "series_id": key.upper(),
            "release_id": f"release-{key}",
            "revision_id": f"revision-{key}",
            "source_payload_hash": "7" * 64,
            "source_registry_hash": "8" * 64,
        }
    return {**values, "_indicator_meta": metadata, "_evidence_asof_date": "2026-08-02"}


def test_rising_growth_and_falling_inflation_is_goldilocks():
    values = {
        "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 2.8, "core_cpi_yoy": 2.7, "pce_yoy": 2.6, "t5yifr": 2.4,
    }
    directions = {**{key: "rising" for key in GROWTH}, **{key: "falling" for key in INFLATION}}

    result = classify_growth_inflation(_panel(values, directions))

    assert result["growth_state"] == "expansion"
    assert result["inflation_state"] == "low"
    assert result["growth_inflation_regime"] == "goldilocks"
    assert result["confidence"] == 1.0
    assert result["evidence_asof_date"] == "2026-08-02"


def test_direction_outweighs_level_for_quadrant():
    values = {
        "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 4.0, "core_cpi_yoy": 3.8, "pce_yoy": 3.6, "t5yifr": 3.0,
    }
    directions = {**{key: "falling" for key in GROWTH}, **{key: "falling" for key in INFLATION}}

    result = classify_growth_inflation(_panel(values, directions))

    assert result["growth_state"] == "contraction"
    assert result["inflation_state"] == "low"
    assert result["growth_level"] == "strong"
    assert result["growth_direction"] == "falling"
    assert result["inflation_level"] == "high"
    assert result["inflation_direction"] == "falling"
    assert "not the inflation level" in result["state_semantics"]["inflation_state"]
    assert result["growth_inflation_regime"] == "recession_disinflation"
    assert result["observations"]["inflation"]["cpi_yoy"]["level_score"] == 1
    assert result["observations"]["inflation"]["cpi_yoy"]["direction"] == "falling"


def test_high_but_falling_inflation_is_not_reported_as_a_low_level():
    values = {
        "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 4.0, "core_cpi_yoy": 3.8, "pce_yoy": 3.6, "t5yifr": 3.0,
    }
    directions = {**{key: "rising" for key in GROWTH}, **{key: "falling" for key in INFLATION}}

    accelerations = {key: "accelerating" for key in INFLATION}
    result = classify_growth_inflation(_panel(values, directions, accelerations=accelerations))

    assert result["inflation_level"] == "high"
    assert result["inflation_direction"] == "falling"
    cpi = result["observations"]["inflation"]["cpi_yoy"]
    assert cpi["acceleration_direction"] == "accelerating"
    assert cpi["composite_score"] < 0
    # Preserved for compatibility: this is the composite pressure field.
    assert result["inflation_state"] == "low"


def test_stale_dimension_fails_closed():
    values = {
        "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 4.0, "core_cpi_yoy": 3.8, "pce_yoy": 3.6, "t5yifr": 3.0,
    }
    directions = {key: "rising" for key in values}

    result = classify_growth_inflation(_panel(values, directions, stale=set(INFLATION)))

    assert result["growth_state"] == "expansion"
    assert result["inflation_state"] == "insufficient_data"
    assert result["growth_inflation_regime"] == "mixed"
    assert "inflation" in result["unresolved_dimensions"]
    assert result["confidence_components"]["inflation"]["coverage"] == 0.0


def test_contradictory_signals_reduce_agreement_and_resolve_mixed():
    values = {
        "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": -100.0, "retail_yoy": -2.0,
        "cpi_yoy": 4.0, "core_cpi_yoy": 3.8, "pce_yoy": 1.5, "t5yifr": 1.7,
    }
    directions = {
        "gdpnow": "rising", "lei_yoy": "rising", "payems_mom": "falling", "retail_yoy": "falling",
        "cpi_yoy": "rising", "core_cpi_yoy": "rising", "pce_yoy": "falling", "t5yifr": "falling",
    }

    result = classify_growth_inflation(_panel(values, directions))

    assert result["growth_state"] == "mixed"
    assert result["inflation_state"] == "stable"
    assert result["growth_inflation_regime"] == "mixed"
    assert result["confidence_components"]["growth"]["agreement"] == 0.5
    assert result["confidence"] == 0.5


def test_plain_legacy_panel_is_compatible_but_cannot_invent_direction():
    result = classify_growth_inflation({"gdpnow": 1.0})

    assert result["growth_state"] == "insufficient_data"
    assert result["inflation_state"] == "insufficient_data"
    assert result["confidence"] == 0.0


def test_classify_regime_keeps_cycle_label_and_adds_dimensions():
    values = {
        "recproba": 10.0, "t10y2y": 0.5, "lei_yoy": 1.0, "bamlh0a0hym2": 3.0,
        "gdpnow": 2.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 3.4, "core_cpi_yoy": 3.2, "pce_yoy": 3.1, "t5yifr": 2.9,
    }
    directions = {key: "rising" for key in (*GROWTH, *INFLATION)}

    result = classify_regime(_panel(values, directions))

    assert result["regime"] == "expansion"
    assert result["growth_inflation_regime"] == "reflation"
    assert result["regime_dimensions"]["growth_state"] == "expansion"
    assert result["inflation_level"] == "high"
    assert result["inflation_direction"] == "rising"


def test_classifier_output_with_point_in_time_lineage_can_pass_stage3_contract():
    values = {
        "recproba": 10.0, "t10y2y": 0.5, "lei_yoy": 1.0, "bamlh0a0hym2": 3.0,
        "gdpnow": 2.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 3.4, "core_cpi_yoy": 3.2, "pce_yoy": 3.1, "t5yifr": 2.9,
    }
    directions = {key: "rising" for key in (*GROWTH, *INFLATION)}
    classified = classify_regime(_panel(values, directions))
    evidence = {
        "as_of_date": "2026-08-02",
        "generated_at": "2026-08-03",
        "growth_state": classified["growth_state"],
        "inflation_state": classified["inflation_state"],
        "regime_confidence": classified["regime_confidence"],
        "regime_dimensions": classified["regime_dimensions"],
    }
    structural = validate_regime_evidence(evidence, as_of_date=date(2026, 8, 3))
    assert structural["structurally_complete"] is True
    source_registry = b'{"registry":"fixture-v1"}'
    source_registry_hash = hashlib.sha256(source_registry).hexdigest()
    evidence["regime_dimensions"]["source_registry_hash"] = source_registry_hash
    for dimension in evidence["regime_dimensions"]["observations"].values():
        for observation in dimension.values():
            observation["source_registry_hash"] = source_registry_hash
    structural = validate_regime_evidence(evidence, as_of_date=date(2026, 8, 3))
    private_key = Ed25519PrivateKey.generate()
    acceptance = {
        "artifact_type": "regime_point_in_time_lineage_acceptance",
        "decision": "accepted",
        "reviewer_role": "independent_codex_reviewer",
        "reviewer_identity": "reviewer-1",
        "producer_identity": "regime-engine-1",
        "regime_evidence_hash": structural["evidence_hash"],
        "source_registry_hash": source_registry_hash,
        "accepted_at": "2026-08-03",
        "reviewer_key_id": "reviewer-1",
    }
    message = json.dumps(acceptance, sort_keys=True, separators=(",", ":")).encode("utf-8")
    acceptance["signature"] = base64.b64encode(private_key.sign(message)).decode("ascii")
    trusted_keys = {"reviewer-1": {
        "public_key": base64.b64encode(
            private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        ).decode("ascii"),
        "identity": "reviewer-1",
        "roles": ["independent_codex_reviewer"],
    }}
    accepted = validate_regime_evidence(
        evidence,
        as_of_date=date(2026, 8, 3),
        lineage_acceptance=acceptance,
        source_registry=source_registry,
        trusted_reviewer_keys=trusted_keys,
    )
    assert accepted["complete"] is True


def test_sparse_cycle_panel_returns_insufficient_data_not_expansion():
    result = classify_regime({"vixcls": 18.0})

    assert result["regime"] == "insufficient_data"
    assert result["expansion_score"] is None


def test_stale_core_dimensions_override_superficially_positive_cycle_inputs():
    values = {
        "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 2.5, "core_cpi_yoy": 2.4, "pce_yoy": 2.3, "t5yifr": 2.2,
        "recproba": 5.0, "t10y2y": 0.5, "bamlh0a0hym2": 3.0, "vixcls": 15.0,
    }
    directions = {key: "rising" for key in values}
    panel = _panel(values, directions, stale=set(GROWTH + INFLATION))

    result = classify_regime(panel)

    assert result["regime"] == "insufficient_data"
    assert result["expansion_score"] is None
    assert result["regime_confidence"] == 0.0


def test_stale_cycle_inputs_cannot_vote_with_fresh_core_dimensions():
    values = {
        "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0, "retail_yoy": 3.0,
        "cpi_yoy": 2.5, "core_cpi_yoy": 2.4, "pce_yoy": 2.3, "t5yifr": 2.2,
        "t10y2y": 0.5, "bamlh0a0hym2": 2.5, "ism_mfg": 52.0,
    }
    directions = {key: "rising" for key in values}
    panel = _panel(
        values, directions,
        stale={"t10y2y", "lei_yoy", "bamlh0a0hym2", "ism_mfg"},
    )

    result = classify_regime(panel)

    assert result["regime"] == "insufficient_data"
    assert result["expansion_score"] is None


def test_production_metadata_path_supplies_fresh_cycle_votes():
    engine = create_engine("sqlite:///:memory:")
    latest = "2026-08-03"
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE macro_panel (asof_date TEXT, indicator TEXT, value REAL)"
        ))
        values = {
            "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0,
            "retail_yoy": 3.0, "cpi_yoy": 2.5, "core_cpi_yoy": 2.4,
            "pce_yoy": 2.3, "t5yifr": 2.2, "t10y2y": 0.5,
            "bamlh0a0hym2": 3.0,
        }
        conn.execute(
            text("INSERT INTO macro_panel VALUES (:d,:i,:v)"),
            [
                {"d": observed, "i": key, "v": value}
                for key, value in values.items()
                for observed in (latest, "2026-04-01")
            ],
        )
        metadata = _regime_indicator_metadata(conn, reference_date="2026-08-04")

    result = classify_regime({
        **values, "_indicator_meta": metadata, "_evidence_asof_date": latest,
    })

    assert all(metadata[key]["fresh"] for key in ("lei_yoy", "t10y2y", "bamlh0a0hym2"))
    assert result["regime"] == "expansion"


def test_future_dated_production_metadata_fails_freshness():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE macro_panel (asof_date TEXT, indicator TEXT, value REAL)"
        ))
        conn.execute(text(
            "INSERT INTO macro_panel VALUES ('2026-08-05','t10y2y',0.5)"
        ))
        metadata = _regime_indicator_metadata(conn, reference_date="2026-08-04")

    assert metadata["t10y2y"]["age_days"] == -1
    assert metadata["t10y2y"]["fresh"] is False
    assert metadata["t10y2y"]["freshness_score"] == 0.0


def test_refresh_persists_evidence_vintage_and_regime_dimensions(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'regime.db'}")
    run_migrations(engine=engine)

    from app.engines import macro_panel as mp

    monkeypatch.setattr("app.db.get_engine", lambda: engine)
    latest = date.today() - timedelta(days=1)
    with engine.begin() as conn:
        values = {
            "recproba": 10.0, "t10y2y": 0.5, "bamlh0a0hym2": 3.0,
            "gdpnow": 2.0, "lei_yoy": 1.0, "payems_mom": 150.0, "retail_yoy": 3.0,
            "cpi_yoy": 3.4, "core_cpi_yoy": 3.2, "pce_yoy": 3.1, "t5yifr": 2.9,
        }
        priors = {
            "gdpnow": 1.0, "lei_yoy": 0.0, "payems_mom": 100.0, "retail_yoy": 2.0,
            "cpi_yoy": 2.8, "core_cpi_yoy": 2.7, "pce_yoy": 2.6, "t5yifr": 2.5,
        }
        for key, value in values.items():
            if key in priors:
                lookback = 35 if key == "gdpnow" else 100
                if key == "t5yifr":
                    lookback = 35
                mp._upsert_panel_row(
                    conn, (latest - timedelta(days=lookback)).isoformat(), key,
                    priors[key], "test", "test",
                )
            mp._upsert_panel_row(conn, latest.isoformat(), key, value, "test", "test")

    result = refresh_macro_regime()

    assert result["growth_inflation_regime"] == "reflation"
    assert result["asof_date"] == latest.isoformat()
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT asof_date, growth_state, inflation_state, regime_confidence, regime_dimensions "
            "FROM macro_regime"
        )).one()
    assert row[0] == latest.isoformat()
    assert row[1] == "expansion"
    assert row[2] == "high"
    assert float(row[3]) > 0
    assert latest.isoformat() in row[4]
    with engine.connect() as conn:
        persisted = get_latest_regime(conn)
    assert persisted["inflation_level"] == "high"
    assert persisted["inflation_direction"] == "rising"
