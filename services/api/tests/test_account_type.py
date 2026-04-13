"""Tests for account type support (401k, IRA, Roth, etc.)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.account_type_utils import (
    VALID_ACCOUNT_TYPES,
    ACCOUNT_TYPE_LABELS,
    normalize_account_type,
    upsert_account_type,
    get_account_type,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# normalize_account_type
# ---------------------------------------------------------------------------

class TestNormalizeAccountType:
    def test_none_returns_taxable(self):
        assert normalize_account_type(None) == "taxable"

    def test_empty_returns_taxable(self):
        assert normalize_account_type("") == "taxable"

    def test_plaid_401k(self):
        assert normalize_account_type("401k") == "401k"

    def test_plaid_ira(self):
        assert normalize_account_type("ira") == "traditional_ira"

    def test_plaid_roth(self):
        assert normalize_account_type("roth") == "roth_ira"

    def test_plaid_brokerage(self):
        assert normalize_account_type("brokerage") == "taxable"

    def test_plaid_hsa(self):
        assert normalize_account_type("hsa") == "hsa"

    def test_plaid_403b(self):
        assert normalize_account_type("403B") == "403b"  # case insensitive

    def test_plaid_resp_maps_to_529(self):
        assert normalize_account_type("resp") == "529"

    def test_snaptrade_individual(self):
        assert normalize_account_type("individual") == "taxable"

    def test_snaptrade_joint(self):
        assert normalize_account_type("joint") == "joint"

    def test_unknown_maps_to_other(self):
        assert normalize_account_type("some_random_thing") == "other"

    def test_whitespace_stripped(self):
        assert normalize_account_type("  roth  ") == "roth_ira"

    def test_ugma_maps_to_custodial(self):
        assert normalize_account_type("UGMA") == "custodial"

    def test_trust(self):
        assert normalize_account_type("trust") == "trust"


# ---------------------------------------------------------------------------
# VALID_ACCOUNT_TYPES and labels
# ---------------------------------------------------------------------------

class TestValidTypes:
    def test_all_types_have_labels(self):
        for t in VALID_ACCOUNT_TYPES:
            assert t in ACCOUNT_TYPE_LABELS, f"Missing label for {t}"

    def test_expected_types_present(self):
        expected = {
            "taxable", "traditional_ira", "roth_ira", "401k", "403b", "hsa", "529",
            "trust", "joint", "custodial", "other",
            # International types (Phase 2)
            "isa", "sipp", "lisa", "gia", "pea", "tax_deferred_intl", "tax_free_intl",
        }
        assert expected == VALID_ACCOUNT_TYPES


# ---------------------------------------------------------------------------
# upsert_account_type / get_account_type (DB operations)
# ---------------------------------------------------------------------------

class TestUpsertGetAccountType:
    def test_upsert_and_get(self, db_engine):
        with db_engine.connect() as conn:
            upsert_account_type("user1", "primary", "401k", conn)
            conn.commit()
        with db_engine.connect() as conn:
            assert get_account_type("user1", "primary", conn) == "401k"

    def test_get_missing_returns_taxable(self, db_engine):
        with db_engine.connect() as conn:
            assert get_account_type("nonexistent", "primary", conn) == "taxable"

    def test_upsert_updates_existing(self, db_engine):
        with db_engine.connect() as conn:
            upsert_account_type("user1", "primary", "taxable", conn)
            conn.commit()
        with db_engine.connect() as conn:
            upsert_account_type("user1", "primary", "roth_ira", conn)
            conn.commit()
        with db_engine.connect() as conn:
            assert get_account_type("user1", "primary", conn) == "roth_ira"

    def test_upsert_invalid_type_noop(self, db_engine):
        with db_engine.connect() as conn:
            upsert_account_type("user1", "primary", "invalid_type", conn)
            conn.commit()
        with db_engine.connect() as conn:
            # Should not have created a row
            assert get_account_type("user1", "primary", conn) == "taxable"

    def test_upsert_preserves_other_metadata(self, db_engine):
        """Upserting account_type should not clobber client_name etc."""
        with db_engine.connect() as conn:
            conn.execute(text(
                "INSERT INTO client_portfolio_metadata (user_id, account_id, client_name, account_type) "
                "VALUES ('u1', 'primary', 'John Doe', 'taxable')"
            ))
            conn.commit()
        with db_engine.connect() as conn:
            upsert_account_type("u1", "primary", "401k", conn)
            conn.commit()
        with db_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT client_name, account_type FROM client_portfolio_metadata "
                "WHERE user_id = 'u1' AND account_id = 'primary'"
            )).fetchone()
            assert row[0] == "John Doe"  # preserved
            assert row[1] == "401k"      # updated

    def test_multiple_accounts(self, db_engine):
        with db_engine.connect() as conn:
            upsert_account_type("user1", "primary", "taxable", conn)
            upsert_account_type("user1", "IRA_ACCOUNT", "traditional_ira", conn)
            upsert_account_type("user1", "ROTH", "roth_ira", conn)
            conn.commit()
        with db_engine.connect() as conn:
            assert get_account_type("user1", "primary", conn) == "taxable"
            assert get_account_type("user1", "IRA_ACCOUNT", conn) == "traditional_ira"
            assert get_account_type("user1", "ROTH", conn) == "roth_ira"


# ---------------------------------------------------------------------------
# Migration check
# ---------------------------------------------------------------------------

class TestMigration:
    def test_account_type_column_exists(self, db_engine):
        """The migration should have added account_type column."""
        with db_engine.connect() as conn:
            # SQLite: check pragma
            cols = conn.execute(text("PRAGMA table_info(client_portfolio_metadata)")).fetchall()
            col_names = [c[1] for c in cols]
            assert "account_type" in col_names

    def test_default_is_taxable(self, db_engine):
        """New rows should default to 'taxable'."""
        with db_engine.connect() as conn:
            conn.execute(text(
                "INSERT INTO client_portfolio_metadata (user_id, account_id) VALUES ('test', 'MAIN')"
            ))
            conn.commit()
        with db_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT account_type FROM client_portfolio_metadata WHERE user_id = 'test'"
            )).fetchone()
            assert row[0] == "taxable"
