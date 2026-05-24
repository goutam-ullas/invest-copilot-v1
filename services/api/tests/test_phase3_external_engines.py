from __future__ import annotations

"""Phase 3 — entity resolution + regulatory + alt-demand engines."""

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.entity_resolution as er
import app.integrations.gov_data as gov
import app.integrations.web_signals as web
import app.engines.regulatory_engine as reg
import app.engines.alt_demand_engine as alt


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path}/p3.db")
    run_migrations(engine=eng)
    monkeypatch.setattr(reg, "get_engine", lambda: eng)
    monkeypatch.setattr(alt, "get_engine", lambda: eng)
    return eng


# ── Entity resolution ───────────────────────────────────────────────────────

def test_override_resolves_with_high_confidence():
    e = er.resolve("JNJ")
    assert e and e["source"] == "override" and e["match_confidence"] == 1.0
    assert "Janssen" in (e.get("fda_sponsor_names") or [])


def test_name_derivation_when_no_override():
    e = er.resolve("ZZZZ", company_name="Zeta Widgets Corporation")
    assert e and e["source"] == "auto"
    # suffix stripped for the clean candidate
    assert any("Zeta Widgets" == n for n in e["fda_sponsor_names"])
    assert e["wikipedia_title"] == "Zeta Widgets Corporation"
    assert e["github_org"] is None  # name-derivation can't guess this


def test_resolve_none_without_name_or_override():
    assert er.resolve("ZZZZ") is None


def test_iter_override_profiles_has_sector():
    profs = er.iter_override_profiles()
    syms = {p["symbol"] for p in profs}
    assert {"JNJ", "LMT", "AAPL"} <= syms
    jnj = next(p for p in profs if p["symbol"] == "JNJ")
    assert jnj["sector"] == "Healthcare" and jnj["company_name"]


# ── Regulatory engine ───────────────────────────────────────────────────────

def test_regulatory_fda_route_for_healthcare(monkeypatch):
    monkeypatch.setattr(gov, "fetch_fda_drug_signals",
                        lambda names: {"fda_approvals_total": 12, "fda_recall_count_12mo": 2})
    monkeypatch.setattr(gov, "fetch_usaspending_awards", lambda r: None)
    monkeypatch.setattr(gov, "fetch_uspto_patents", lambda a: None)
    sig = reg.compute_regulatory_signal("JNJ", "Johnson & Johnson", "Healthcare")
    assert sig and "openfda" in sig["sources"]
    assert sig["fda_recall_count"] == 2
    assert "recall" in sig["note"]


def test_regulatory_gov_route_for_industrials(monkeypatch):
    monkeypatch.setattr(gov, "fetch_fda_drug_signals", lambda names: None)
    monkeypatch.setattr(gov, "fetch_usaspending_awards",
                        lambda r: {"gov_award_usd_12mo": 5.0e9, "gov_award_count": 40})
    monkeypatch.setattr(gov, "fetch_uspto_patents", lambda a: None)
    sig = reg.compute_regulatory_signal("LMT", "Lockheed Martin Corporation", "Industrials")
    assert sig and "usaspending" in sig["sources"]
    assert sig["gov_award_usd_12mo"] == 5.0e9


def test_regulatory_none_when_no_sources(monkeypatch):
    monkeypatch.setattr(gov, "fetch_fda_drug_signals", lambda names: None)
    monkeypatch.setattr(gov, "fetch_usaspending_awards", lambda r: None)
    monkeypatch.setattr(gov, "fetch_uspto_patents", lambda a: None)
    assert reg.compute_regulatory_signal("JNJ", "Johnson & Johnson", "Healthcare") is None


def test_regulatory_run_gated_off_by_default(db):
    # default REGULATORY_ENGINE_ENABLED is False
    r = reg.run_regulatory_engine([{"symbol": "JNJ", "company_name": "Johnson & Johnson", "sector": "Healthcare"}])
    assert r.get("skipped") is True


def test_regulatory_run_persists_and_fetches(db, monkeypatch):
    monkeypatch.setattr(reg, "REGULATORY_ENGINE_ENABLED", True)
    monkeypatch.setattr(gov, "fetch_fda_drug_signals",
                        lambda names: {"fda_approvals_total": 5, "fda_recall_count_12mo": 1})
    monkeypatch.setattr(gov, "fetch_usaspending_awards", lambda r: None)
    monkeypatch.setattr(gov, "fetch_uspto_patents", lambda a: None)
    out = reg.run_regulatory_engine([{"symbol": "JNJ", "company_name": "Johnson & Johnson", "sector": "Healthcare"}])
    assert out["ok"] and out["written"] == 1
    fetched = reg.fetch_regulatory_signal("JNJ")
    assert fetched and fetched["fda_recall_count"] == 1 and fetched["note"]


# ── gov_data query construction (live-defect regressions) ───────────────────

def test_fda_url_uses_literal_plus_not_percent_encoded():
    # The original bug: requests turned `+AND+` into %2BAND%2B and openFDA's
    # boolean parser choked. The raw query must keep `+` literal for AND/TO/space
    # and percent-encode only the range brackets.
    u = gov._fda_url(
        "https://api.fda.gov/drug/enforcement.json",
        "openfda.manufacturer_name:(Janssen Johnson) "
        "AND report_date:[20240524 TO 99991231]",
    )
    assert "%2B" not in u
    assert "+AND+" in u and "+TO+" in u
    assert "%5B" in u and "%5D" in u  # brackets encoded
    assert "[" not in u and "]" not in u


def test_first_token_normalizes_org_names():
    assert gov._first_token("Johnson & Johnson") == "JOHNSON"
    assert gov._first_token("Janssen Biotech") == "JANSSEN"
    assert gov._first_token("Lockheed Martin Corporation") == "LOCKHEED"
    assert gov._first_token("") == ""


def test_fda_drug_signals_query_is_prefix_wildcard_or(monkeypatch):
    # sponsor_name is a keyword field: a quoted brand ('Janssen') never matched.
    # The fix ORs deduped first-token prefix-wildcards (JANSSEN* JOHNSON*).
    captured: dict[str, str] = {}

    def fake_count(base: str, search: str):
        captured[base.rsplit("/", 1)[-1]] = search
        return 101 if "drugsfda" in base else 0

    monkeypatch.setattr(gov, "_fda_count", fake_count)
    out = gov.fetch_fda_drug_signals(
        ["Janssen", "Johnson & Johnson", "Janssen Biotech", "Janssen Pharmaceuticals"]
    )
    assert out == {"fda_approvals_total": 101, "fda_recall_count_12mo": 0}
    approvals_q = captured["drugsfda.json"]
    assert approvals_q == "sponsor_name:(JANSSEN* JOHNSON*)"  # deduped, sorted
    recalls_q = captured["enforcement.json"]
    assert recalls_q.startswith("openfda.manufacturer_name:(JANSSEN JOHNSON)")
    assert "report_date:[" in recalls_q


def test_usaspending_sums_period_obligations_and_filters_fuzzy(monkeypatch):
    # Category endpoint returns period obligations per recipient row; we sum the
    # rows whose name carries the leading token, dropping fuzzy false-positives.
    class _Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [
                {"name": "LOCKHEED MARTIN CORPORATION", "amount": 24_000_000_000.0},
                {"name": "LOCKHEED MARTIN SERVICES, LLC", "amount": 1_000_000_000.0},
                {"name": "SOME UNRELATED VENDOR", "amount": 999_999_999.0},
            ]}

    monkeypatch.setattr(gov.requests, "post", lambda *a, **k: _Resp())
    out = gov.fetch_usaspending_awards("LOCKHEED MARTIN CORPORATION")
    assert out["gov_award_usd_12mo"] == 25_000_000_000.0  # unrelated row dropped
    assert out["gov_award_count"] == 2


# ── Alt-demand engine ───────────────────────────────────────────────────────

def test_alt_demand_wiki_always_github_sector_gated(monkeypatch):
    monkeypatch.setattr(web, "fetch_wikipedia_pageviews",
                        lambda t: {"wiki_pageviews_90d": 100000, "wiki_pageview_trend_90d": 0.12})
    monkeypatch.setattr(web, "fetch_github_activity",
                        lambda o: {"github_activity_trend_90d": 0.8})
    # MSFT override has github_org + Technology sector → both fire
    sig = alt.compute_alt_demand_signal("MSFT", "Microsoft Corporation", "Technology")
    assert "wikipedia" in sig["sources"] and "github" in sig["sources"]
    assert "accelerating" in sig["note"]
    # JNJ (Healthcare, no github_org) → wiki only
    sig2 = alt.compute_alt_demand_signal("JNJ", "Johnson & Johnson", "Healthcare")
    assert sig2["sources"] == ["wikipedia"]


def test_alt_demand_none_when_no_sources(monkeypatch):
    monkeypatch.setattr(web, "fetch_wikipedia_pageviews", lambda t: None)
    monkeypatch.setattr(web, "fetch_github_activity", lambda o: None)
    assert alt.compute_alt_demand_signal("MSFT", "Microsoft Corporation", "Technology") is None


def test_alt_demand_run_gated_off_by_default(db):
    r = alt.run_alt_demand_engine([{"symbol": "MSFT", "company_name": "Microsoft Corporation", "sector": "Technology"}])
    assert r.get("skipped") is True
