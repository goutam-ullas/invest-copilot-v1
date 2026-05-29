"""Tests for Evidence Ledger v2: news symbol-scoping fix, friendly labels,
the ledger builder, and the narrative-composer jargon/pool wiring.

All deterministic — no LLM, no live DB (DB-touching paths are exercised with
conn=None so they degrade gracefully)."""
from __future__ import annotations

import pytest

from app.engines import news_summarizer as ns
from app.engines import friendly_labels as fl
from app.engines import evidence_ledger as el
from app.engines import narrative_composer as nc


# ── Phase 2: news symbol-scoping ─────────────────────────────────────────────

class TestNewsSymbolScoping:
    def test_parse_comma_joined(self):
        assert ns.parse_hint_symbols("INTC,AAPL,NVDA") == ["INTC", "AAPL", "NVDA"]

    def test_parse_bare(self):
        assert ns.parse_hint_symbols("AAPL") == ["AAPL"]

    def test_parse_json_array(self):
        assert ns.parse_hint_symbols('["AAPL","MSFT"]') == ["AAPL", "MSFT"]

    def test_parse_empty(self):
        assert ns.parse_hint_symbols(None) == []
        assert ns.parse_hint_symbols("") == []

    def test_token_exact_membership(self):
        assert ns.symbol_in_hint("INTC,AAPL,NVDA", "AAPL") is True
        assert ns.symbol_in_hint("AAPL", "AAPL") is True

    def test_substring_false_positive_eliminated(self):
        # The core bug: GOOG must NOT match GOOGL.
        assert ns.symbol_in_hint("GOOGL,MSFT", "GOOG") is False
        # BRK.B substring inside BRK.B-only hint still matches exactly.
        assert ns.symbol_in_hint("GOOG,GOOGL,BRK.B", "GOOGL") is True

    def test_primary_pinning(self):
        # Intel-primary article must not read as AAPL-primary.
        assert ns.is_primary_symbol("INTC,AAPL,NVDA", "AAPL") is False
        assert ns.is_primary_symbol("INTC,AAPL,NVDA", "INTC") is True
        assert ns.is_primary_symbol("AAPL", "AAPL") is True

    def test_primary_empty(self):
        assert ns.is_primary_symbol("", "AAPL") is False

    def test_headline_relevance_drops_off_symbol(self, monkeypatch):
        # An Intel article mistagged under an AAPL feed must be rejected for
        # the cited path: the headline resolves to INTC, not AAPL.
        monkeypatch.setattr(
            "app.engines.company_name_index.match_companies_in_text",
            lambda h, **k: {"INTC"} if "Intel" in h else ({"AAPL"} if "Apple" in h else set()),
        )
        assert ns.headline_about_symbol("Intel Has Tripled in 2026.", "AAPL") is False
        assert ns.headline_about_symbol("Apple Stock Hits All-Time High", "AAPL") is True

    def test_headline_relevance_forget_guard(self):
        # "Forget X, buy Y" pieces are never cited as evidence for X.
        assert ns.headline_about_symbol("Forget Apple: Buy This Instead", "AAPL") is False

    def test_headline_relevance_keeps_when_unrecognized(self, monkeypatch):
        # No company recognized (generic headline / index unavailable) → keep.
        monkeypatch.setattr(
            "app.engines.company_name_index.match_companies_in_text",
            lambda h, **k: set(),
        )
        assert ns.headline_about_symbol("5 Stocks to Hold Forever", "AAPL") is True


# ── Phase 3: friendly labels + jargon ────────────────────────────────────────

class TestFriendlyLabels:
    def test_source_name_filing(self):
        assert fl.source_name("filing_bull") == "SEC filing"
        assert fl.source_name("sec_filing") == "SEC filing"

    def test_source_name_news(self):
        assert fl.source_name("news") == "News article"

    def test_source_name_unknown_humanized(self):
        # Never leak a raw snake_case enum.
        out = fl.source_name("some_weird_kind")
        assert "_" not in out

    def test_provenance_bucket(self):
        assert fl.provenance_bucket("self_reported") == "company"
        assert fl.provenance_bucket("independent") == "independent"
        assert fl.provenance_bucket("market_derived") == "market"
        assert fl.provenance_bucket("derived") == "model"

    def test_contains_jargon_detects_internal_terms(self):
        hits = fl.contains_jargon("Our Lead Analyst built a modeling_frame and cited E007.")
        assert "lead analyst" in hits
        assert "modeling_frame" in hits
        assert "E007" in hits

    def test_contains_jargon_clean_prose(self):
        clean = "Apple's services revenue grew double digits and the buyback supports the floor."
        assert fl.contains_jargon(clean) == []

    def test_friendly_provider_polygon_publisher(self):
        assert fl.friendly_provider("polygon:The Motley Fool") == "The Motley Fool"
        assert fl.friendly_provider("yahoo") == "Yahoo Finance"


# ── Phase 1: the ledger builder ──────────────────────────────────────────────

def _verdict_with_filing():
    return {
        "bull_champion": {"items": [{
            "title": "Datacenter demand",
            "body": ("Management noted accelerating datacenter demand across all "
                     "regions in fiscal 2025, framing it as a multi-year tailwind for the platform."),
            "category": "technology_opportunity",
            "source_line": "10-K Item 7 (MD&A) · Accession 0000320193-25-000001 · filed 2025-09-28",
            "source_url": "https://www.sec.gov/Archives/edgar/data/320193/x-index.htm",
        }]},
        "adversarial_challenge": {"items": [{
            "title": "Regulatory exposure",
            "body": ("The company faces antitrust scrutiny in multiple jurisdictions that could "
                     "materially affect its services segment economics over the coming years."),
            "category": "regulatory_risk",
            "source_line": "10-K Item 1A · Accession 0000320193-25-000001 · filed 2025-09-28",
            "source_url": "https://www.sec.gov/Archives/edgar/data/320193/x-index.htm",
        }]},
        "per_scenario_assumptions": {
            "base": {"catalyst": "Services growth holds in the low teens"},
            "bull": {"catalyst": "AI-driven device upgrade cycle accelerates"},
        },
    }


class TestEvidenceLedgerBuilder:
    def test_builds_filing_entries_with_excerpts(self):
        led = el.build_evidence_ledger(_verdict_with_filing(), "AAPL", conn=None)
        assert led, "ledger should be non-empty"
        # ids are sequential and evidence_ids stable.
        assert [e["id"] for e in led][:2] == [1, 2]
        assert led[0]["evidence_id"] == "E001"
        # Filing entries carry verbatim excerpts + working links + provenance.
        filings = [e for e in led if e["source_type"] == "sec_filing"]
        assert len(filings) == 2
        bull = next(e for e in filings if e["kind"] == "filing_bull")
        assert bull["source_name"] == "10-K management discussion"
        assert "datacenter demand" in (bull["excerpt"] or "").lower()
        assert bull["source_url"].startswith("https://www.sec.gov/")
        assert bull["as_of"] == "2025-09-28"
        assert bull["provenance_class"] == "self_reported"

    def test_scenario_catalysts_as_datapoints(self):
        led = el.build_evidence_ledger(_verdict_with_filing(), "AAPL", conn=None)
        scen = [e for e in led if e["source_type"] == "scenario"]
        assert scen, "scenario catalysts should be in the ledger"
        assert scen[0]["provenance_class"] == "derived"
        assert scen[0]["datapoint"]["label"]

    def test_never_raises_on_empty(self):
        assert el.build_evidence_ledger({}, "", conn=None) == []

    def test_capped_size(self):
        # Stuff many filing items; ledger respects the cap.
        big = {"bull_champion": {"items": [
            {"title": f"Item {i}", "body": "x" * 60, "category": "technology_opportunity",
             "source_line": "10-K Item 7", "source_url": None} for i in range(40)
        ]}}
        led = el.build_evidence_ledger(big, "AAPL", conn=None)
        assert len(led) <= el._MAX_LEDGER_SIZE


# ── Phase 3: composer pool rendering + jargon validator ──────────────────────

class TestComposerWiring:
    def test_format_source_pool_renders_excerpt_and_datapoint(self):
        pool = [
            {"id": 1, "kind": "filing_bull", "source_name": "10-K management discussion",
             "as_of": "2025-09-28", "excerpt": "Accelerating datacenter demand.",
             "source_url": "https://sec.gov/x"},
            {"id": 2, "kind": "sell_side_consensus", "source_name": "Sell-side analysts",
             "as_of": "2026-05-01",
             "datapoint": {"label": "Wall Street price target (mean of 32 analysts)",
                           "value": 324.21, "unit": "$"}},
        ]
        block = nc._format_source_pool_block(pool)
        assert "[^1]" in block and "[^2]" in block
        assert "Accelerating datacenter demand." in block
        assert "Wall Street price target (mean of 32 analysts)" in block
        assert "324.21" in block
        assert "https://sec.gov/x" in block

    def test_jargon_validator_rejects_internal_terms(self):
        narrative = {
            "thesis": ("Our Lead Analyst's modeling_frame implies the stock is worth far more, "
                       "with expected price well above spot and a favorable risk/reward setup here."),
            "variant_perception": ("The Street underrates the services franchise and its durable "
                                   "pricing power, which we think the market is missing entirely."),
            "explanation_short": "Undervalued on services strength.",
            "why_now": "Earnings catalyst approaching.",
            "primary_risk": "Regulatory action could dent services margins.",
            "citations": [],
        }
        with pytest.raises(nc.NarrativeValidationError) as exc:
            nc._validate_narrative(narrative, {"target_base": 250.0}, "AAPL",
                                   current_price=200.0, source_pool=None)
        assert "jargon" in str(exc.value).lower()

    def test_normalize_passes_through_rich_fields(self):
        pool = [{
            "id": 1, "kind": "news", "label": "Headline", "source_line": "Headline",
            "source_url": "https://x", "source_name": "Reuters", "source_type": "news",
            "provenance_class": "independent", "as_of": "2026-05-01",
            "excerpt": "A verbatim quote.", "datapoint": None, "trust_tier": 1,
        }]
        raw = {"thesis": "Claim grounded in reporting [^1].", "variant_perception": "",
               "citations": [{"id": 1, "kind": "news"}]}
        out = nc._normalize_narrative(raw, source_pool=pool)
        c = out["citations"][0]
        assert c["excerpt"] == "A verbatim quote."
        assert c["source_name"] == "Reuters"
        assert c["provenance_class"] == "independent"
        assert c["as_of"] == "2026-05-01"
        assert c["trust_tier"] == 1
