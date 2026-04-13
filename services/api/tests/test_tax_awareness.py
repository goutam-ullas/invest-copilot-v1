"""Tests for multi-jurisdiction tax awareness — 12 personas (4 citizenships × 3 residences)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.account_type_utils import (
    VALID_ACCOUNT_TYPES,
    ACCOUNT_TYPE_LABELS,
    ACCOUNT_TYPE_GROUPS,
    get_tax_classification,
    is_tax_advantaged,
    has_dual_obligations,
    get_tax_notes,
    normalize_account_type,
    _residence_region,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# Expanded account types
# ---------------------------------------------------------------------------

class TestExpandedAccountTypes:
    def test_uk_types_present(self):
        for t in ("isa", "sipp", "lisa", "gia"):
            assert t in VALID_ACCOUNT_TYPES, f"Missing UK type: {t}"

    def test_eu_types_present(self):
        assert "pea" in VALID_ACCOUNT_TYPES

    def test_intl_generic_types(self):
        assert "tax_deferred_intl" in VALID_ACCOUNT_TYPES
        assert "tax_free_intl" in VALID_ACCOUNT_TYPES

    def test_all_types_have_labels(self):
        for t in VALID_ACCOUNT_TYPES:
            assert t in ACCOUNT_TYPE_LABELS, f"Missing label for {t}"

    def test_groups_cover_all_types(self):
        all_in_groups = set()
        for types in ACCOUNT_TYPE_GROUPS.values():
            all_in_groups.update(types)
        assert all_in_groups == VALID_ACCOUNT_TYPES

    def test_total_type_count(self):
        assert len(VALID_ACCOUNT_TYPES) == 18  # 11 original + 7 new


class TestBrokerMappingExpanded:
    def test_cash_isa_maps_to_isa(self):
        assert normalize_account_type("cash isa") == "isa"

    def test_isa_maps_to_isa(self):
        assert normalize_account_type("isa") == "isa"

    def test_sipp_maps_to_sipp(self):
        assert normalize_account_type("sipp") == "sipp"

    def test_lifetime_isa_maps_to_lisa(self):
        assert normalize_account_type("lifetime isa") == "lisa"

    def test_gia_maps_to_gia(self):
        assert normalize_account_type("gia") == "gia"

    def test_pea_maps_to_pea(self):
        assert normalize_account_type("pea") == "pea"

    def test_tfsa_maps_to_tax_free_intl(self):
        assert normalize_account_type("tfsa") == "tax_free_intl"

    def test_pension_maps_to_sipp(self):
        assert normalize_account_type("pension") == "sipp"

    def test_stocks_and_shares_isa(self):
        assert normalize_account_type("stocks and shares isa") == "isa"


# ---------------------------------------------------------------------------
# Residence region mapping
# ---------------------------------------------------------------------------

class TestResidenceRegion:
    def test_us(self):
        assert _residence_region("US") == "US"

    def test_gb(self):
        assert _residence_region("GB") == "UK"

    def test_france(self):
        assert _residence_region("FR") == "EU"

    def test_germany(self):
        assert _residence_region("DE") == "EU"

    def test_switzerland(self):
        assert _residence_region("CH") == "EU"  # Treated as EU-like

    def test_unknown(self):
        assert _residence_region("XX") == "OTHER"

    def test_case_insensitive(self):
        assert _residence_region("us") == "US"
        assert _residence_region("gb") == "UK"


# ---------------------------------------------------------------------------
# Tax classification — per persona
# ---------------------------------------------------------------------------

class TestTaxClassificationUS:
    """Personas 1-4: Residing in US."""

    # P1: US citizen in US
    def test_p1_401k(self):
        assert get_tax_classification("401k", "US", "US") == "tax_deferred"

    def test_p1_roth_ira(self):
        assert get_tax_classification("roth_ira", "US", "US") == "tax_free"

    def test_p1_taxable(self):
        assert get_tax_classification("taxable", "US", "US") == "taxable"

    def test_p1_hsa(self):
        assert get_tax_classification("hsa", "US", "US") == "tax_free"

    def test_p1_isa_not_recognized(self):
        assert get_tax_classification("isa", "US", "US") == "taxable"

    def test_p1_sipp_treaty(self):
        assert get_tax_classification("sipp", "US", "US") == "tax_deferred"

    # P2: UK citizen in US — same as P1 for US accounts
    def test_p2_401k(self):
        assert get_tax_classification("401k", "US", "GB") == "tax_deferred"

    def test_p2_isa_not_recognized(self):
        assert get_tax_classification("isa", "US", "GB") == "taxable"

    # P4: NRA in US — classification is same (NRA is handled via notes)
    def test_p4_taxable(self):
        assert get_tax_classification("taxable", "US", "IN") == "taxable"


class TestTaxClassificationUK:
    """Personas 5-8: Residing in UK."""

    # P6: UK citizen in UK
    def test_p6_isa(self):
        assert get_tax_classification("isa", "GB", "GB") == "tax_free"

    def test_p6_sipp(self):
        assert get_tax_classification("sipp", "GB", "GB") == "tax_deferred"

    def test_p6_gia(self):
        assert get_tax_classification("gia", "GB", "GB") == "taxable"

    def test_p6_lisa(self):
        assert get_tax_classification("lisa", "GB", "GB") == "tax_free"

    def test_p6_401k_foreign(self):
        assert get_tax_classification("401k", "GB", "GB") == "foreign_retirement"

    # P5: US citizen in UK — US accounts keep US treatment
    def test_p5_401k_deferred(self):
        assert get_tax_classification("401k", "GB", "US") == "tax_deferred"

    def test_p5_roth_ira_free(self):
        assert get_tax_classification("roth_ira", "GB", "US") == "tax_free"

    def test_p5_isa_free_locally(self):
        # ISA gets UK classification (tax_free) since residence is UK
        assert get_tax_classification("isa", "GB", "US") == "tax_free"

    def test_p5_hsa_stays_free(self):
        assert get_tax_classification("hsa", "GB", "US") == "tax_free"


class TestTaxClassificationEU:
    """Personas 9-12: Residing in EU."""

    # P11: EU citizen in EU (France)
    def test_p11_pea(self):
        assert get_tax_classification("pea", "FR", "FR") == "tax_advantaged"

    def test_p11_taxable(self):
        assert get_tax_classification("taxable", "FR", "FR") == "taxable"

    def test_p11_401k_foreign(self):
        assert get_tax_classification("401k", "FR", "FR") == "foreign_retirement"

    # P9: US citizen in EU — US accounts keep US treatment
    def test_p9_401k_deferred(self):
        assert get_tax_classification("401k", "FR", "US") == "tax_deferred"

    def test_p9_roth_free(self):
        assert get_tax_classification("roth_ira", "DE", "US") == "tax_free"

    # P10: UK citizen in EU
    def test_p10_isa_not_recognized(self):
        assert get_tax_classification("isa", "DE", "GB") == "taxable"

    def test_p10_pea_not_us(self):
        assert get_tax_classification("pea", "US", "GB") == "taxable"


# ---------------------------------------------------------------------------
# is_tax_advantaged
# ---------------------------------------------------------------------------

class TestIsTaxAdvantaged:
    def test_401k_us(self):
        assert is_tax_advantaged("401k", "US", "US") is True

    def test_roth_us(self):
        assert is_tax_advantaged("roth_ira", "US", "US") is True

    def test_taxable_us(self):
        assert is_tax_advantaged("taxable", "US", "US") is False

    def test_isa_uk(self):
        assert is_tax_advantaged("isa", "GB", "GB") is True

    def test_isa_us(self):
        assert is_tax_advantaged("isa", "US", "US") is False

    def test_pea_france(self):
        assert is_tax_advantaged("pea", "FR", "FR") is True

    def test_pea_us(self):
        assert is_tax_advantaged("pea", "US", "US") is False

    def test_sipp_uk(self):
        assert is_tax_advantaged("sipp", "GB", "GB") is True


# ---------------------------------------------------------------------------
# Dual obligations
# ---------------------------------------------------------------------------

class TestDualObligations:
    def test_us_citizen_us(self):
        assert has_dual_obligations("US", "US") is False

    def test_us_citizen_uk(self):
        assert has_dual_obligations("GB", "US") is True

    def test_us_citizen_eu(self):
        assert has_dual_obligations("FR", "US") is True

    def test_uk_citizen_us(self):
        assert has_dual_obligations("US", "GB") is False

    def test_uk_citizen_uk(self):
        assert has_dual_obligations("GB", "GB") is False


# ---------------------------------------------------------------------------
# Tax notes
# ---------------------------------------------------------------------------

class TestTaxNotes:
    def test_us_citizen_uk_dual(self):
        notes = get_tax_notes("isa", "GB", "US")
        joined = " ".join(notes)
        assert "DUAL" in joined
        assert "US" in joined

    def test_nra_notes(self):
        notes = get_tax_notes("taxable", "US", "IN", nra_status=True)
        joined = " ".join(notes)
        assert "NRA" in joined or "Non-Resident" in joined or "30%" in joined

    def test_non_dom_notes(self):
        notes = get_tax_notes("gia", "GB", "IN", non_domiciled=True)
        joined = " ".join(notes)
        assert "remittance" in joined.lower() or "non-domiciled" in joined.lower()

    def test_tax_deferred_withholding_note(self):
        notes = get_tax_notes("401k", "US", "US")
        joined = " ".join(notes)
        assert "withholding" in joined.lower() or "foreign tax credit" in joined.lower()

    def test_domestic_taxable_no_extra_notes(self):
        notes = get_tax_notes("taxable", "US", "US")
        # Should not have dual obligation or NRA notes
        joined = " ".join(notes)
        assert "DUAL" not in joined
        assert "NRA" not in joined

    def test_foreign_retirement_notes(self):
        notes = get_tax_notes("401k", "GB", "GB")
        joined = " ".join(notes)
        assert "foreign retirement" in joined.lower() or "cross-border" in joined.lower()


# ---------------------------------------------------------------------------
# Withholding rates
# ---------------------------------------------------------------------------

class TestWithholdingRates:
    def test_us_stock_uk_investor(self):
        from app.engines.withholding_rates import get_withholding_info
        info = get_withholding_info("AAPL", "GB")
        assert info is not None
        assert info["rate"] == 0.15

    def test_uk_stock_us_investor(self):
        from app.engines.withholding_rates import get_withholding_info
        info = get_withholding_info("SHEL.L", "US")
        assert info is not None
        assert info["rate"] == 0.0  # UK no withholding

    def test_eu_stock_us_investor(self):
        from app.engines.withholding_rates import get_withholding_info
        info = get_withholding_info("ASML.AS", "US")
        assert info is not None
        assert info["rate"] == 0.15

    def test_domestic_no_withholding(self):
        from app.engines.withholding_rates import get_withholding_info
        info = get_withholding_info("AAPL", "US")
        assert info is not None
        assert info["rate"] == 0.0

    def test_portfolio_withholding_notes(self):
        from app.engines.withholding_rates import get_portfolio_withholding_notes
        notes = get_portfolio_withholding_notes(["AAPL", "SHEL.L", "ASML.AS"], "GB")
        assert len(notes) >= 2  # At least US and UK source groups

    def test_nra_withholding_rate(self):
        from app.engines.withholding_rates import get_nra_withholding_rate
        info = get_nra_withholding_rate("GB")
        assert info["rate"] == 0.15

    def test_nra_default_rate(self):
        from app.engines.withholding_rates import get_nra_withholding_rate
        info = get_nra_withholding_rate("XX")
        assert info["rate"] == 0.30


# ---------------------------------------------------------------------------
# PFIC warnings
# ---------------------------------------------------------------------------

class TestPFIC:
    def test_pfic_us_citizen_non_us_etf(self):
        from app.engines.withholding_rates import get_pfic_warning
        warning = get_pfic_warning("VWRL.L", "US")
        assert warning is not None
        assert "PFIC" in warning

    def test_no_pfic_for_non_us_citizen(self):
        from app.engines.withholding_rates import get_pfic_warning
        warning = get_pfic_warning("VWRL.L", "GB")
        assert warning is None

    def test_no_pfic_for_us_stock(self):
        from app.engines.withholding_rates import get_pfic_warning
        warning = get_pfic_warning("AAPL", "US")
        assert warning is None


# ---------------------------------------------------------------------------
# Tax engine account-type awareness
# ---------------------------------------------------------------------------

class TestTaxEngineAccountAware:
    def test_harvest_empty_for_401k(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
        from app.engines.tax_engine import find_harvest_candidates
        result = find_harvest_candidates("user1", "primary", account_type="401k", tax_residence="US", citizenship="US")
        assert result["ok"] is True
        assert result["candidates"] == []
        assert "not applicable" in result.get("tax_note", "").lower()

    def test_harvest_empty_for_isa_uk(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
        from app.engines.tax_engine import find_harvest_candidates
        result = find_harvest_candidates("user1", "primary", account_type="isa", tax_residence="GB", citizenship="GB")
        assert result["ok"] is True
        assert result["candidates"] == []

    def test_harvest_allowed_for_us_citizen_isa(self, db_engine, monkeypatch):
        """US citizen with ISA in UK — harvesting IS relevant for US filing."""
        monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
        from app.engines.tax_engine import find_harvest_candidates
        result = find_harvest_candidates("user1", "primary", account_type="isa", tax_residence="GB", citizenship="US")
        # Should NOT return early with "not applicable" — dual obligations mean harvest is relevant
        assert "not applicable" not in result.get("tax_note", "").lower()

    def test_estimate_liability_zero_for_roth(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
        from app.engines.tax_engine import estimate_tax_liability
        result = estimate_tax_liability("user1", account_type="roth_ira", tax_residence="US", citizenship="US")
        assert result["ok"] is True
        assert result["estimated_total_tax"] == 0.0

    def test_estimate_liability_zero_for_sipp_uk(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
        from app.engines.tax_engine import estimate_tax_liability
        result = estimate_tax_liability("user1", account_type="sipp", tax_residence="GB", citizenship="GB")
        assert result["ok"] is True
        assert result["estimated_total_tax"] == 0.0

    def test_foreign_retirement_advisory(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
        from app.engines.tax_engine import estimate_tax_liability
        result = estimate_tax_liability("user1", account_type="401k", tax_residence="GB", citizenship="GB")
        assert result["ok"] is True
        assert "foreign retirement" in result.get("tax_note", "").lower() or "cross-border" in result.get("tax_note", "").lower()


# ---------------------------------------------------------------------------
# Tax context builder
# ---------------------------------------------------------------------------

class TestTaxContextBuilder:
    def test_format_produces_output(self):
        from app.engines.tax_context_builder import format_tax_context_for_llm
        ctx = {
            "enabled": True,
            "account_type": "401k",
            "account_label": "401(k)",
            "tax_classification": "tax_deferred",
            "tax_residence": "US",
            "jurisdiction_region": "US",
            "citizenship": "US",
            "dual_obligations": False,
            "nra_status": False,
            "non_domiciled": False,
            "tax_advantaged": True,
            "rates_summary": "Filing: single | LTCG: 15%",
            "tax_notes": [],
            "withholding_notes": [],
            "pfic_warnings": [],
            "nra_info": None,
            "gains_summary": None,
            "harvest_count": 0,
        }
        output = format_tax_context_for_llm(ctx)
        assert "TAX CONTEXT" in output
        assert "401(k)" in output
        assert "tax-deferred" in output
        assert "Do NOT suggest tax-loss harvesting" in output

    def test_format_dual_obligations(self):
        from app.engines.tax_context_builder import format_tax_context_for_llm
        ctx = {
            "enabled": True,
            "account_type": "isa",
            "account_label": "ISA",
            "tax_classification": "tax_free",
            "tax_residence": "GB",
            "jurisdiction_region": "UK",
            "citizenship": "US",
            "dual_obligations": True,
            "nra_status": False,
            "non_domiciled": False,
            "tax_advantaged": True,
            "rates_summary": "CGT Basic: 10% | CGT Higher: 20%",
            "tax_notes": ["⚠ DUAL TAX OBLIGATIONS"],
            "withholding_notes": ["AAPL (US-listed): ~15% dividend withholding."],
            "pfic_warnings": [],
            "nra_info": None,
            "gains_summary": None,
            "harvest_count": 0,
        }
        output = format_tax_context_for_llm(ctx)
        assert "DUAL" in output
        assert "ISA" in output
        assert "15%" in output

    def test_format_nra(self):
        from app.engines.tax_context_builder import format_tax_context_for_llm
        ctx = {
            "enabled": True,
            "account_type": "taxable",
            "account_label": "Taxable Brokerage",
            "tax_classification": "taxable",
            "tax_residence": "US",
            "jurisdiction_region": "US",
            "citizenship": "IN",
            "dual_obligations": False,
            "nra_status": True,
            "non_domiciled": False,
            "tax_advantaged": False,
            "rates_summary": "Filing: single",
            "tax_notes": ["⚠ NON-RESIDENT ALIEN"],
            "withholding_notes": [],
            "pfic_warnings": [],
            "nra_info": {"rate": 0.25, "treaty": "US-India", "note": "25% withholding"},
            "gains_summary": None,
            "harvest_count": 0,
        }
        output = format_tax_context_for_llm(ctx)
        assert "NRA" in output
        assert "25%" in output

    def test_format_disabled(self):
        from app.engines.tax_context_builder import format_tax_context_for_llm
        output = format_tax_context_for_llm({"enabled": False})
        assert output == ""


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------

class TestMigration:
    def test_tax_config_new_columns(self, db_engine):
        with db_engine.connect() as conn:
            cols = conn.execute(text("PRAGMA table_info(tax_config)")).fetchall()
            col_names = [c[1] for c in cols]
            assert "citizenship" in col_names
            assert "tax_residence" in col_names
            assert "nra_status" in col_names
            assert "non_domiciled" in col_names
