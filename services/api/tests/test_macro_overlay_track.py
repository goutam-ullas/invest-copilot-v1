# tests/test_macro_overlay_track.py
"""Phase 6-A: the macro-aware allocator track (multistrat_mvf_mo)."""
from __future__ import annotations

import json
import hashlib
import os
import base64
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.migrations.runner import run_migrations
from app.evals import combined_book as cb


_SIGNING_KEYS = {}


def _sign(payload, key):
    message = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {**payload, "signature": base64.b64encode(key.sign(message)).decode("ascii")}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    from app.evals import forward_ledger as fl
    from app import db
    monkeypatch.setattr(fl, "get_engine", lambda: eng)
    monkeypatch.setattr(db, "get_engine", lambda: eng)
    with eng.connect() as conn:
        fl._ensure_book_table(conn)  # self-bootstrapping table (not in migrations)
    monkeypatch.setenv("FUND_MACRO_STATE_INDEPENDENT_REVIEW_PATH", str(tmp_path / "macro-review.json"))
    monkeypatch.setenv("FUND_MACRO_STATE_OWNER_ACCEPTANCE_PATH", str(tmp_path / "macro-owner.json"))
    reviewer_key = Ed25519PrivateKey.generate()
    owner_key = Ed25519PrivateKey.generate()
    _SIGNING_KEYS.update(reviewer=reviewer_key, owner=owner_key)
    for name, key in (("REVIEWER", reviewer_key), ("OWNER", owner_key)):
        public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        monkeypatch.setenv(f"FUND_MACRO_STATE_{name}_PUBLIC_KEY_B64", base64.b64encode(public).decode("ascii"))
    monkeypatch.setenv("FUND_MACRO_STATE_REVIEWER_KEY_ID", "codex-reviewer-key-1")
    monkeypatch.setenv("FUND_MACRO_STATE_OWNER_KEY_ID", "project_owner-owner-key-1")
    monkeypatch.setenv("FUND_MACRO_STATE_REVIEWER_IDENTITY", "independent-codex-reviewer")
    monkeypatch.setenv("FUND_MACRO_STATE_OWNER_IDENTITY", "contact@example.com")
    monkeypatch.setenv("FUND_MACRO_STATE_PREFLIGHT_SHA256", "3" * 64)
    monkeypatch.setenv("FUND_MACRO_STATE_FROZEN_EVIDENCE_DIGEST", "4" * 64)
    return eng


def test_fragility_scalar_declared_bands():
    assert cb._mo_fragility_scalar(None) == 1.0
    assert cb._mo_fragility_scalar(-1.0) == 1.0
    assert cb._mo_fragility_scalar(0.0) == 1.0
    assert cb._mo_fragility_scalar(0.75) == pytest.approx(0.8)
    assert cb._mo_fragility_scalar(1.5) == cb.MO_FRAGILE_FLOOR
    assert cb._mo_fragility_scalar(5.0) == cb.MO_FRAGILE_FLOOR


def test_macro_track_refuses_retrospective_seal_before_ledger_access(monkeypatch):
    from app.evals import forward_ledger as fl

    monkeypatch.setattr(fl, "get_engine", lambda: pytest.fail("ledger must not be opened"))
    result = cb.persist_multistrat_mvf_mo("2000-01-01")
    assert result == {
        "ok": False,
        "error": "retrospective_macro_seal_prohibited",
        "anchor": "2000-01-01",
    }


def _seed_state(
    conn,
    asof,
    phase,
    pressure,
    governance_status="accepted",
    *,
    owner_profile_id="pilot_project_owner_personal_fund",
    generated_at=None,
    accepted_at=None,
    acceptance_created_at=None,
    effective_from_anchor=None,
    sustained_inflation=False,
):
    content_hash = hashlib.sha256(
        f"{asof}|{governance_status}|{phase}|{pressure}".encode("utf-8")
    ).hexdigest()
    model_hash = "1" * 64
    input_hash = "2" * 64
    generated_at = generated_at or f"{asof}T00:00:00+00:00"
    accepted_at = accepted_at or generated_at
    acceptance_created_at = acceptance_created_at or accepted_at
    effective_from_anchor = effective_from_anchor or accepted_at[:10]
    conn.execute(
        text(
            "INSERT INTO macro_cycle_state (region, asof_date, stdc_phase, ltdc_json, model_version, "
            "model_content_hash, input_manifest_hash, governance_status, content_hash, generated_at) "
            "VALUES ('us', :a, :p, :l, 'v', :mh, :ih, :gs, :ch, :generated)"
        ),
        {"a": asof, "p": phase, "l": json.dumps({"ewi_hedge_pressure_monitor": pressure}),
         "mh": model_hash, "ih": input_hash, "gs": governance_status, "ch": content_hash,
         "generated": generated_at},
    )
    if governance_status == "accepted":
        payload = {
            "schema_version": "1.0",
            "owner_profile_id": owner_profile_id,
            "region": "us",
            "state_content_hash": content_hash,
            "model_content_hash": model_hash,
            "input_manifest_hash": input_hash,
            "asof_date": asof,
            "generated_at": generated_at,
            "accepted_at": accepted_at,
            "acceptance_created_at": acceptance_created_at,
            "effective_from_anchor": effective_from_anchor,
            "stdc_phase": phase,
            "ewi_hedge_pressure_monitor": pressure,
            "sustained_inflation": sustained_inflation,
        }
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        payload_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        review = _sign({
            "schema_version": "1.0",
            "artifact": "dalio_macro_engine_allocator_independent_review",
            "owner_profile_id": owner_profile_id,
            "reviewed_preflight_sha256": "3" * 64,
            "frozen_evidence_digest": "4" * 64,
            "allocator_payload_hash": payload_hash,
            "reviewer": {
                "type": "process_separated_codex_reviewer",
                "identity": "independent-codex-reviewer",
                "key_id": "codex-reviewer-key-1",
                "process_session_id": "test-review-session",
            },
            "reviewed_at": generated_at,
            "final_disposition": "accepted_no_remaining_p0_p1_p2_findings",
            "finding_counts": {"p0": 0, "p1": 0, "p2": 0, "p3": 0},
            "authority": {
                "stage_3_accepted": False,
                "historical_pit_authorized": False,
                "candidate_admission_authorized": False,
                "capital_deployment_authorized": False,
                "orders_authorized": False,
                "trades_authorized": False,
            },
        }, _SIGNING_KEYS["reviewer"])
        review_path = Path(os.environ["FUND_MACRO_STATE_INDEPENDENT_REVIEW_PATH"])
        review_path.write_text(json.dumps(review, sort_keys=True), encoding="utf-8")
        review_hash = hashlib.sha256(review_path.read_bytes()).hexdigest()
        owner_acceptance = _sign({
            "schema_version": "1.0",
            "artifact": "macro_state_allocator_owner_acceptance",
            "owner_profile_id": owner_profile_id,
            "decision": "accepted_for_paper_allocator",
            "allocator_payload_hash": payload_hash,
            "independent_review_sha256": review_hash,
            "accepted_at": accepted_at,
            "acceptance_created_at": acceptance_created_at,
            "effective_from_anchor": effective_from_anchor,
            "signer": {
                "identity": "contact@example.com",
                "key_id": "project_owner-owner-key-1",
            },
            "authority": {
                "paper_allocator_authorized": True,
                "stage_3_accepted": False,
                "historical_pit_authorized": False,
                "candidate_admission_authorized": False,
                "capital_deployment_authorized": False,
                "orders_authorized": False,
                "trades_authorized": False,
            },
        }, _SIGNING_KEYS["owner"])
        owner_path = Path(os.environ["FUND_MACRO_STATE_OWNER_ACCEPTANCE_PATH"])
        owner_path.write_text(json.dumps(owner_acceptance, sort_keys=True), encoding="utf-8")
        owner_hash = hashlib.sha256(owner_path.read_bytes()).hexdigest()
        conn.execute(
            text(
                "INSERT INTO macro_cycle_state_acceptance "
                "(owner_profile_id, region, state_content_hash, model_content_hash, input_manifest_hash, "
                "independent_review_sha256, owner_acceptance_sha256, status, accepted_at, created_at, "
                "allocator_payload_json, allocator_payload_hash) "
                "VALUES (:profile,'us',:ch,:mh,:ih,:review,:owner,"
                "'accepted_for_paper_allocator',:accepted,:created,:payload,:payload_hash)"
            ),
            {"ch": content_hash, "mh": model_hash, "ih": input_hash,
             "review": review_hash, "owner": owner_hash, "profile": owner_profile_id,
             "accepted": accepted_at, "created": acceptance_created_at,
             "payload": payload_json, "payload_hash": payload_hash},
        )


def _seed_cpi(conn, values, end="2026-07-31"):
    y, m = int(end[:4]), int(end[5:7])
    rows = []
    for i, v in enumerate(reversed(values)):
        idx = y * 12 + (m - 1) - i
        yy, mm = divmod(idx, 12)
        d = f"{yy:04d}-{mm + 1:02d}-28"
        rows.append({"d": d, "v": v})
    conn.execute(
        text(
            "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
            "VALUES ('us','bis','cpi_yoy',:d,:v,:d)"
        ),
        rows,
    )


def _rebind_payload_and_owner(conn, payload_json: str):
    payload_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
    review_path = Path(os.environ["FUND_MACRO_STATE_INDEPENDENT_REVIEW_PATH"])
    review = json.loads(review_path.read_text(encoding="utf-8"))
    review.pop("signature")
    review["allocator_payload_hash"] = payload_hash
    review = _sign(review, _SIGNING_KEYS["reviewer"])
    review_path.write_text(json.dumps(review, sort_keys=True), encoding="utf-8")
    review_hash = hashlib.sha256(review_path.read_bytes()).hexdigest()
    owner_path = Path(os.environ["FUND_MACRO_STATE_OWNER_ACCEPTANCE_PATH"])
    owner = json.loads(owner_path.read_text(encoding="utf-8"))
    owner["allocator_payload_hash"] = payload_hash
    owner["independent_review_sha256"] = review_hash
    owner.pop("signature")
    owner = _sign(owner, _SIGNING_KEYS["owner"])
    owner_path.write_text(json.dumps(owner, sort_keys=True), encoding="utf-8")
    owner_hash = hashlib.sha256(owner_path.read_bytes()).hexdigest()
    conn.execute(
        text(
            "UPDATE macro_cycle_state_acceptance SET allocator_payload_json=:payload, "
            "allocator_payload_hash=:payload_hash, independent_review_sha256=:review_hash, "
            "owner_acceptance_sha256=:owner_hash"
        ),
        {"payload": payload_json, "payload_hash": payload_hash, "review_hash": review_hash,
         "owner_hash": owner_hash},
    )


def test_overlay_state_reads_and_staleness(db_engine):
    with db_engine.connect() as conn:
        _seed_state(conn, "2026-07-28", "recession_tight", 1.2, sustained_inflation=True)
        _seed_cpi(conn, [3.5] * 12)
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
        assert mo["crisis"] is True and mo["pressure"] == 1.2 and mo["sustained_inflation"] is True
        assert mo["state_governance"] == "accepted"

        # Mutable source rows cannot alter an immutable accepted snapshot.
        conn.execute(text("UPDATE macro_country_series SET value=2.9 WHERE date LIKE '2026-03%'"))
        conn.commit()
        assert cb._mo_overlay_state(conn, "2026-08-06")["sustained_inflation"] is True

    # stale state (>45d) -> neutral
    with db_engine.connect() as conn:
        conn.execute(text("DELETE FROM macro_cycle_state"))
        conn.execute(text("UPDATE macro_country_series SET value=3.5"))
        _seed_state(conn, "2026-05-01", "recession_tight", 2.0)
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
        assert mo["crisis"] is False and mo["pressure"] is None
        assert mo["sustained_inflation"] is False


def test_overlay_state_missing_state_ignores_high_cpi(db_engine):
    with db_engine.connect() as conn:
        _seed_cpi(conn, [3.5] * 12)
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
    assert mo["state_governance"] == "no_accepted_state"
    assert mo["sustained_inflation"] is False


def test_overlay_state_rejects_unaccepted_research_row(db_engine):
    with db_engine.connect() as conn:
        _seed_state(
            conn, "2026-07-28", "recession_tight", 1.5,
            governance_status="research_candidate_unaccepted",
        )
        _seed_cpi(conn, [3.5] * 12)
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
    assert mo["crisis"] is False
    assert mo["pressure"] is None
    assert mo["state_asof"] is None
    assert mo["state_governance"] == "no_accepted_state"
    assert mo["sustained_inflation"] is False


def test_overlay_state_rejects_status_without_hash_bound_acceptance(db_engine):
    with db_engine.connect() as conn:
        _seed_state(conn, "2026-07-28", "recession_tight", 1.5)
        conn.execute(text("DELETE FROM macro_cycle_state_acceptance"))
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
    assert mo["state_governance"] == "no_accepted_state"
    assert mo["pressure"] is None


def test_overlay_state_rejects_wrong_owner_and_hash_mismatch_with_high_cpi(db_engine):
    with db_engine.connect() as conn:
        _seed_state(conn, "2026-07-28", "recession_tight", 1.5)
        _seed_cpi(conn, [3.5] * 12)
        conn.commit()
        wrong_owner = cb._mo_overlay_state(conn, "2026-08-06", owner_profile_id="another_owner")
        conn.execute(text("UPDATE macro_cycle_state_acceptance SET model_content_hash=:bad"), {"bad": "f" * 64})
        conn.commit()
        bad_hash = cb._mo_overlay_state(conn, "2026-08-06")
    for mo in (wrong_owner, bad_hash):
        assert mo["state_governance"] == "no_accepted_state"
        assert mo["crisis"] is False
        assert mo["pressure"] is None
        assert mo["sustained_inflation"] is False


@pytest.mark.parametrize(
    ("generated_at", "accepted_at", "created_at"),
    [
        ("2026-08-07T00:00:00+00:00", "2026-08-07T00:00:00+00:00", "2026-08-07T00:00:00+00:00"),
        ("2026-07-28T00:00:00+00:00", "2026-08-07T00:00:00+00:00", "2026-08-07T00:00:00+00:00"),
        ("2026-07-28T00:00:00+00:00", "2026-07-27T00:00:00+00:00", "2026-07-27T00:00:00+00:00"),
        ("2026-07-28T00:00:00+00:00", "2026-07-28T00:00:00+00:00", "2026-08-07T00:00:00+00:00"),
        ("2026-07-28T00:00:00+00:00", "2026-07-29T00:00:00+00:00", "2026-07-27T00:00:00+00:00"),
        ("2026-07-28T00:00:00+00:00", "2026-08-06T23:30:00-10:00", "2026-08-06T23:30:00-10:00"),
    ],
)
def test_overlay_state_rejects_non_prospective_timestamps(
    db_engine, generated_at, accepted_at, created_at
):
    with db_engine.connect() as conn:
        _seed_state(
            conn,
            "2026-07-28",
            "recession_tight",
            1.5,
            generated_at=generated_at,
            accepted_at=accepted_at,
            acceptance_created_at=created_at,
        )
        _seed_cpi(conn, [3.5] * 12)
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
    assert mo["state_governance"] == "no_accepted_state"
    assert mo["sustained_inflation"] is False


def test_overlay_uses_immutable_snapshot_and_rejects_snapshot_tamper(db_engine):
    with db_engine.connect() as conn:
        _seed_state(
            conn, "2026-07-28", "recession_tight", 1.5,
            sustained_inflation=True,
        )
        conn.commit()
        before = cb._mo_overlay_state(conn, "2026-08-06")
        conn.execute(
            text("UPDATE macro_cycle_state SET stdc_phase='mid_cycle', ltdc_json=:ltdc"),
            {"ltdc": json.dumps({"ewi_hedge_pressure_monitor": -2.0})},
        )
        conn.commit()
        state_mutated = cb._mo_overlay_state(conn, "2026-08-06")
        payload = conn.execute(text(
            "SELECT allocator_payload_json FROM macro_cycle_state_acceptance"
        )).scalar()
        changed = json.loads(payload)
        changed["ewi_hedge_pressure_monitor"] = -2.0
        conn.execute(
            text("UPDATE macro_cycle_state_acceptance SET allocator_payload_json=:payload"),
            {"payload": json.dumps(changed, sort_keys=True, separators=(",", ":"))},
        )
        conn.commit()
        snapshot_mutated = cb._mo_overlay_state(conn, "2026-08-06")
        changed_json = json.dumps(changed, sort_keys=True, separators=(",", ":"))
        changed_hash = hashlib.sha256(changed_json.encode("utf-8")).hexdigest()
        conn.execute(
            text(
                "UPDATE macro_cycle_state_acceptance SET "
                "allocator_payload_json=:payload, allocator_payload_hash=:payload_hash"
            ),
            {"payload": changed_json, "payload_hash": changed_hash},
        )
        conn.commit()
        paired_mutated = cb._mo_overlay_state(conn, "2026-08-06")
    assert before["state_governance"] == "accepted"
    assert before["crisis"] is True and before["pressure"] == 1.5
    assert state_mutated["state_governance"] == "accepted"
    assert state_mutated["crisis"] is True and state_mutated["pressure"] == 1.5
    assert snapshot_mutated["state_governance"] == "no_accepted_state"
    assert paired_mutated["state_governance"] == "no_accepted_state"


@pytest.mark.parametrize("bad_pressure", [True, "1.0", [], {}, float("nan"), float("inf")])
def test_overlay_rejects_invalid_pressure_types_and_nonfinite_values(db_engine, bad_pressure):
    with db_engine.connect() as conn:
        _seed_state(conn, "2026-07-28", "recession_tight", 1.5)
        payload = json.loads(conn.execute(text(
            "SELECT allocator_payload_json FROM macro_cycle_state_acceptance"
        )).scalar())
        payload["ewi_hedge_pressure_monitor"] = bad_pressure
        _rebind_payload_and_owner(
            conn, json.dumps(payload, sort_keys=True, separators=(",", ":"))
        )
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
    assert mo["state_governance"] == "no_accepted_state"


def test_overlay_rejects_duplicate_payload_keys_and_non_sha_bindings(db_engine):
    with db_engine.connect() as conn:
        _seed_state(conn, "2026-07-28", "recession_tight", 1.5)
        valid = conn.execute(text(
            "SELECT allocator_payload_json FROM macro_cycle_state_acceptance"
        )).scalar()
        duplicate = valid[:-1] + ',"stdc_phase":"mid_cycle"}'
        _rebind_payload_and_owner(conn, duplicate)
        conn.commit()
        duplicate_result = cb._mo_overlay_state(conn, "2026-08-06")
        conn.execute(text(
            "UPDATE macro_cycle_state SET content_hash='not-a-sha'"
        ))
        conn.execute(text(
            "UPDATE macro_cycle_state_acceptance SET state_content_hash='not-a-sha'"
        ))
        conn.commit()
        bad_hash_result = cb._mo_overlay_state(conn, "2026-08-06")
    assert duplicate_result["state_governance"] == "no_accepted_state"
    assert bad_hash_result["state_governance"] == "no_accepted_state"


def test_persist_applies_declared_mechanisms(db_engine, monkeypatch):
    anchor = "2026-08-06"
    specs = [("m1", "qv_factor"), ("m2", "fx_carry")]
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: {"2026-07": 0.0})
    monkeypatch.setattr(cb, "_combined_trailing_stats", lambda *a, **k: (None, None))

    with db_engine.connect() as conn:
        for mv, bt, sym in (("m1", "qv_factor", "AAA"), ("m2", "fx_carry", "FX_AUD")):
            conn.execute(
                text(
                    "INSERT INTO paper_book_positions (model_version, book_type, anchor_date, symbol, weight, sector, region) "
                    "VALUES (:mv, :bt, :a, :s, 1.0, 'x', 'us')"
                ),
                {"mv": mv, "bt": bt, "a": anchor, "s": sym},
            )
        _seed_state(
            conn, "2026-07-28", "recession_tight", 1.5,
            sustained_inflation=True,
        )  # crisis + max pressure
        _seed_cpi(conn, [3.5] * 12, end="2026-07-31")  # all 12 published <= anchor
        conn.commit()

    out = cb.persist_multistrat_mvf_mo(anchor, pod_specs=specs)
    assert out["ok"] is True
    ov = out["macro_overlay"]
    assert ov["crisis"] is True and ov["fragile_scalar"] == cb.MO_FRAGILE_FLOOR
    assert ov["derisk_g"] == 0.6 and ov["vol_uplift_applied"] is True
    # weights: qv gets floor 0.60 x lev(=1.0 fallback x g 0.6); fx gets 0.40 x 0.6(fragile) x 0.6
    with db_engine.connect() as conn:
        rows = dict(
            conn.execute(
                text(
                    "SELECT symbol, weight FROM paper_book_positions "
                    "WHERE book_type='multistrat_mvf_mo' AND anchor_date=:a"
                ),
                {"a": anchor},
            ).fetchall()
        )
    assert rows["AAA"] == pytest.approx(0.60 * 0.6, abs=1e-6)
    assert rows["FX_AUD"] == pytest.approx(0.40 * 0.6 * 0.6, abs=1e-6)


def test_persist_neutral_without_state(db_engine, monkeypatch):
    anchor = "2026-08-06"
    specs = [("m1", "qv_factor"), ("m2", "fx_carry")]
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: {"2026-07": 0.0})
    monkeypatch.setattr(cb, "_combined_trailing_stats", lambda *a, **k: (None, None))
    with db_engine.connect() as conn:
        for mv, bt, sym in (("m1", "qv_factor", "AAA"), ("m2", "fx_carry", "FX_AUD")):
            conn.execute(
                text(
                    "INSERT INTO paper_book_positions (model_version, book_type, anchor_date, symbol, weight, sector, region) "
                    "VALUES (:mv, :bt, :a, :s, 1.0, 'x', 'us')"
                ),
                {"mv": mv, "bt": bt, "a": anchor, "s": sym},
            )
        conn.commit()
    out = cb.persist_multistrat_mvf_mo(anchor, pod_specs=specs)
    assert out["ok"] is True
    ov = out["macro_overlay"]
    assert ov["crisis"] is False and ov["fragile_scalar"] == 1.0 and ov["derisk_g"] == 1.0
    with db_engine.connect() as conn:
        rows = dict(
            conn.execute(
                text(
                    "SELECT symbol, weight FROM paper_book_positions "
                    "WHERE book_type='multistrat_mvf_mo' AND anchor_date=:a"
                ),
                {"a": anchor},
            ).fetchall()
        )
    # neutral overlay == plain floored weights at lev 1.0
    assert rows["AAA"] == pytest.approx(0.60, abs=1e-6)
    assert rows["FX_AUD"] == pytest.approx(0.40, abs=1e-6)


def test_persist_rejects_empty_merged_allocation(db_engine, monkeypatch):
    anchor = "2026-08-06"
    specs = [("m1", "qv_factor"), ("m2", "fx_carry")]
    monkeypatch.setattr(
        cb,
        "meanvar_floored_weights",
        lambda *_args, **_kwargs: ({specs[0]: 0.5, specs[1]: 0.5}, {"scheme": "test"}),
    )
    monkeypatch.setattr(cb, "_combined_trailing_stats", lambda *_args, **_kwargs: (None, None))
    with db_engine.connect() as conn:
        for mv, bt, weight in (("m1", "qv_factor", 1.0), ("m2", "fx_carry", -1.0)):
            conn.execute(
                text(
                    "INSERT INTO paper_book_positions "
                    "(model_version, book_type, anchor_date, symbol, weight, sector, region) "
                    "VALUES (:mv, :bt, :a, 'AAA', :weight, 'x', 'us')"
                ),
                {"mv": mv, "bt": bt, "a": anchor, "weight": weight},
            )
        conn.commit()

    out = cb.persist_multistrat_mvf_mo(anchor, pod_specs=specs)
    assert out["ok"] is False
    assert out["error"] == "empty_allocated_book"
    with db_engine.connect() as conn:
        assert conn.execute(
            text(
                "SELECT COUNT(*) FROM paper_book_positions "
                "WHERE book_type='multistrat_mvf_mo' AND anchor_date=:a"
            ),
            {"a": anchor},
        ).scalar() == 0


def test_plain_mv_and_mvf_reject_empty_merged_allocations(db_engine, monkeypatch):
    anchor = "2026-08-06"
    specs = [("m1", "qv_factor"), ("m2", "fx_carry")]
    weights = {specs[0]: 0.5, specs[1]: 0.5}
    with db_engine.connect() as conn:
        for mv, bt, weight in (("m1", "qv_factor", 1.0), ("m2", "fx_carry", -1.0)):
            conn.execute(
                text(
                    "INSERT INTO paper_book_positions "
                    "(model_version, book_type, anchor_date, symbol, weight, sector, region) "
                    "VALUES (:mv, :bt, :a, 'AAA', :weight, 'x', 'us')"
                ),
                {"mv": mv, "bt": bt, "a": anchor, "weight": weight},
            )
        conn.commit()

    monkeypatch.setattr(cb, "meanvar_weights", lambda *_args, **_kwargs: (weights, {"scheme": "test"}))
    mv = cb.persist_multistrat_mv(anchor, pod_specs=specs, label="test_empty_mv")
    monkeypatch.setattr(
        cb, "meanvar_floored_weights", lambda *_args, **_kwargs: (weights, {"scheme": "test"})
    )
    mvf = cb.persist_multistrat_mvf(anchor, pod_specs=specs, label="test_empty_mvf")
    assert mv["ok"] is False and mv["error"] == "empty_allocated_book"
    assert mvf["ok"] is False and mvf["error"] == "empty_allocated_book"
    with db_engine.connect() as conn:
        assert conn.execute(
            text(
                "SELECT COUNT(*) FROM paper_book_positions "
                "WHERE book_type IN ('test_empty_mv','test_empty_mvf') AND anchor_date=:a"
            ),
            {"a": anchor},
        ).scalar() == 0


def test_rp_and_vt_reject_empty_merged_allocations(db_engine, monkeypatch):
    anchor = "2026-08-06"
    specs = [("m1", "qv_factor"), ("m2", "fx_carry")]
    weights = {specs[0]: 0.5, specs[1]: 0.5}
    with db_engine.connect() as conn:
        for mv, bt, weight in (("m1", "qv_factor", 1.0), ("m2", "fx_carry", -1.0)):
            conn.execute(
                text(
                    "INSERT INTO paper_book_positions "
                    "(model_version, book_type, anchor_date, symbol, weight, sector, region) "
                    "VALUES (:mv, :bt, :a, 'AAA', :weight, 'x', 'us')"
                ),
                {"mv": mv, "bt": bt, "a": anchor, "weight": weight},
            )
        conn.commit()
    monkeypatch.setattr(cb, "riskparity_weights", lambda *_args, **_kwargs: (weights, {"scheme": "test"}))
    monkeypatch.setattr(cb, "meanvar_floored_weights", lambda *_args, **_kwargs: (weights, {"scheme": "test"}))
    monkeypatch.setattr(cb, "_combined_trailing_stats", lambda *_args, **_kwargs: (None, None))
    rp = cb.persist_multistrat_riskparity(anchor, pod_specs=specs, label="test_empty_rp")
    vt = cb.persist_multistrat_mvf_vt(anchor, pod_specs=specs, label="test_empty_vt")
    assert rp["ok"] is False and rp["error"] == "empty_allocated_book"
    assert vt["ok"] is False and vt["error"] == "empty_allocated_book"


def test_original_combined_book_rejects_empty_merge(db_engine):
    anchor = "2026-08-06"
    model_version = "same-model:v1"
    pods = ("pod_a", "pod_b")
    with db_engine.connect() as conn:
        for book_type, weight in (("pod_a", 1.0), ("pod_b", -1.0)):
            conn.execute(
                text(
                    "INSERT INTO paper_book_positions "
                    "(model_version, book_type, anchor_date, symbol, weight, sector, region) "
                    "VALUES (:mv, :bt, :a, 'AAA', :weight, 'x', 'us')"
                ),
                {"mv": model_version, "bt": book_type, "a": anchor, "weight": weight},
            )
        conn.commit()
    out = cb.persist_combined_book(anchor, model_version=model_version, pods=pods, label="test_empty_combined")
    assert out["ok"] is False and out["error"] == "empty_allocated_book"


@pytest.mark.parametrize(
    "bad_source",
    [None, [0.01], "bad", True, {"2024-01": float("nan")}, {"2024-02-31": 0.01}],
)
def test_drawdown_stop_persistence_rejects_malformed_source(db_engine, monkeypatch, bad_source):
    anchor = "2026-08-06"
    specs = [("m1", "qv_factor"), ("m2", "fx_carry")]
    with db_engine.connect() as conn:
        for mv, bt, symbol in (("m1", "qv_factor", "AAA"), ("m2", "fx_carry", "BBB")):
            conn.execute(
                text(
                    "INSERT INTO paper_book_positions "
                    "(model_version, book_type, anchor_date, symbol, weight, sector, region) "
                    "VALUES (:mv, :bt, :a, :symbol, 1.0, 'x', 'us')"
                ),
                {"mv": mv, "bt": bt, "a": anchor, "symbol": symbol},
            )
        conn.commit()
    monkeypatch.setattr(cb, "_pod_net_series", lambda _book_type: bad_source)
    out = cb.persist_multistrat_book(
        anchor, pod_specs=specs, label="test_bad_drawdown_source", drawdown_stops=True
    )
    assert out["ok"] is False and out["error"] == "empty_allocated_book"
    with db_engine.connect() as conn:
        positions = conn.execute(
            text(
                "SELECT COUNT(*) FROM paper_book_positions "
                "WHERE book_type='test_bad_drawdown_source' AND anchor_date=:a"
            ),
            {"a": anchor},
        ).scalar()
        commitments = 0
        if inspect(conn).has_table("ledger_seal_commitments"):
            commitments = conn.execute(
                text(
                    "SELECT COUNT(*) FROM ledger_seal_commitments "
                    "WHERE scope='test_bad_drawdown_source' AND anchor_date=:a"
                ),
                {"a": anchor},
            ).scalar()
    assert positions == 0 and commitments == 0


def test_mo_registration_committed_before_first_seal():
    from app.evals import book_registry as br

    assert br.MO_PRE_REGISTRATION["registration_id"] == "book:v1-mo"
    assert "multistrat_mvf_mo" in br.MO_SECONDARY_ALLOCATORS
    assert br.MO_PRE_REGISTRATION["multiplicity"]["family_size"] == 4
    assert br.MO_PRE_REGISTRATION["multiplicity"]["adjusted_alpha"] == pytest.approx(0.0125)
    assert len(br.mo_registration_sha()) == 64
    # the original sealed registration is untouched
    assert br.PRE_REGISTRATION["multiplicity"]["family_size"] == 3
