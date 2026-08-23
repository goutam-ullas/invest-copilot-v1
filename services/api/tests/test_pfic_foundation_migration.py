"""The PFIC foundation migration must apply cleanly and be idempotent."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


EXPECTED_TABLES = ("amfi_scheme", "amfi_nav_daily", "pfic_calculation")


@pytest.mark.parametrize("table", EXPECTED_TABLES)
def test_tables_exist(db_engine, table: str) -> None:
    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
            {"t": table},
        ).first()
    assert row is not None, f"{table} was not created"


def test_scheme_code_is_unique(db_engine) -> None:
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO amfi_scheme (scheme_code, scheme_name) "
                "VALUES ('119551', 'Example Fund - Growth')"
            )
        )
        conn.commit()
        with pytest.raises(Exception):
            conn.execute(
                text(
                    "INSERT INTO amfi_scheme (scheme_code, scheme_name) "
                    "VALUES ('119551', 'Duplicate')"
                )
            )
            conn.commit()


def test_nav_is_unique_per_scheme_and_date(db_engine) -> None:
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO amfi_nav_daily (scheme_code, nav_date, nav) "
                "VALUES ('119551', '2026-08-21', 101.5)"
            )
        )
        conn.commit()
        with pytest.raises(Exception):
            conn.execute(
                text(
                    "INSERT INTO amfi_nav_daily (scheme_code, nav_date, nav) "
                    "VALUES ('119551', '2026-08-21', 102.0)"
                )
            )
            conn.commit()


def test_funnel_row_holds_no_pii_columns(db_engine) -> None:
    """The calculator is public and anonymous; the schema must keep it that way."""
    with db_engine.connect() as conn:
        cols = {
            r[1].lower()
            for r in conn.execute(text("PRAGMA table_info(pfic_calculation)")).fetchall()
        }
    forbidden = {"email", "name", "user_id", "ip", "ip_address", "phone", "amount", "purchase_amount"}
    assert not (cols & forbidden), f"funnel table gained identifying columns: {cols & forbidden}"


def test_migration_is_idempotent(db_engine) -> None:
    run_migrations(engine=db_engine)
    with db_engine.connect() as conn:
        for table in EXPECTED_TABLES:
            row = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
                {"t": table},
            ).first()
            assert row is not None
