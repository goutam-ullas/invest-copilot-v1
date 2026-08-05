# tests/test_macro_overlay_track.py
"""Phase 6-A: the macro-aware allocator track (multistrat_mvf_mo)."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.evals import combined_book as cb


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    from app.evals import forward_ledger as fl
    monkeypatch.setattr(fl, "get_engine", lambda: eng)
    with eng.connect() as conn:
        fl._ensure_book_table(conn)  # self-bootstrapping table (not in migrations)
    return eng


def test_fragility_scalar_declared_bands():
    assert cb._mo_fragility_scalar(None) == 1.0
    assert cb._mo_fragility_scalar(-1.0) == 1.0
    assert cb._mo_fragility_scalar(0.0) == 1.0
    assert cb._mo_fragility_scalar(0.75) == pytest.approx(0.8)
    assert cb._mo_fragility_scalar(1.5) == cb.MO_FRAGILE_FLOOR
    assert cb._mo_fragility_scalar(5.0) == cb.MO_FRAGILE_FLOOR


def _seed_state(conn, asof, phase, pressure):
    conn.execute(
        text(
            "INSERT INTO macro_cycle_state (region, asof_date, stdc_phase, ltdc_json, model_version, "
            "model_content_hash, input_manifest_hash, governance_status, content_hash, generated_at) "
            "VALUES ('us', :a, :p, :l, 'v', 'h', 'h2', 'research_candidate_unaccepted', :ch, :a)"
        ),
        {"a": asof, "p": phase, "l": json.dumps({"ewi_hedge_pressure_monitor": pressure}), "ch": f"ch-{asof}"},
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


def test_overlay_state_reads_and_staleness(db_engine):
    with db_engine.connect() as conn:
        _seed_state(conn, "2026-07-28", "recession_tight", 1.2)
        _seed_cpi(conn, [3.5] * 12)
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
        assert mo["crisis"] is True and mo["pressure"] == 1.2 and mo["sustained_inflation"] is True

        # one CPI month below threshold -> not sustained
        conn.execute(text("UPDATE macro_country_series SET value=2.9 WHERE date LIKE '2026-03%'"))
        conn.commit()
        assert cb._mo_overlay_state(conn, "2026-08-06")["sustained_inflation"] is False

    # stale state (>45d) -> neutral
    with db_engine.connect() as conn:
        conn.execute(text("DELETE FROM macro_cycle_state"))
        _seed_state(conn, "2026-05-01", "recession_tight", 2.0)
        conn.commit()
        mo = cb._mo_overlay_state(conn, "2026-08-06")
        assert mo["crisis"] is False and mo["pressure"] is None


def test_persist_applies_declared_mechanisms(db_engine, monkeypatch):
    anchor = "2026-08-06"
    specs = [("m1", "qv_factor"), ("m2", "fx_carry")]
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: None)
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
        _seed_state(conn, "2026-07-28", "recession_tight", 1.5)  # crisis + max pressure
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
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: None)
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


def test_mo_registration_committed_before_first_seal():
    from app.evals import book_registry as br

    assert br.MO_PRE_REGISTRATION["registration_id"] == "book:v1-mo"
    assert "multistrat_mvf_mo" in br.MO_SECONDARY_ALLOCATORS
    assert br.MO_PRE_REGISTRATION["multiplicity"]["family_size"] == 4
    assert br.MO_PRE_REGISTRATION["multiplicity"]["adjusted_alpha"] == pytest.approx(0.0125)
    assert len(br.mo_registration_sha()) == 64
    # the original sealed registration is untouched
    assert br.PRE_REGISTRATION["multiplicity"]["family_size"] == 3