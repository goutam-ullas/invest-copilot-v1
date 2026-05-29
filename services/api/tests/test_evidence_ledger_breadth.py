"""WS1 — evidence ledger breadth: the builder must enumerate ALL wired
independent/market/company signals that have data, not just filings + a few
datapoints. Regression for the "AAPL shows only 2 sources" bug.

DB-free: we drive `_append_datapoints` directly with `_q1` stubbed to None
(skip the raw-SQL sell_side/consensus/forensic/insider pulls) and `_fetch`
stubbed to return canned signal dicts for the fetcher-based sources.
"""
from __future__ import annotations

import app.engines.evidence_ledger as el


def _make_append(ledger):
    def _append(entry):
        if len(ledger) >= el._MAX_LEDGER_SIZE:
            return
        n = len(ledger) + 1
        entry["id"] = n
        entry["evidence_id"] = f"E{n:03d}"
        entry.setdefault("label", entry.get("source_name") or "Source")
        entry.setdefault("source_line", entry.get("source_name") or "Source")
        ledger.append(entry)
    return _append


_CANNED = {
    "fetch_institutional_signal": {"holder_count": 18, "net_change_pct": 0.021, "as_of": "2026-03-31"},
    "fetch_short_interest_signal": {"pct_of_shares_outstanding": 0.9, "days_to_cover": 1.4,
                                    "settlement_date": "2026-05-15"},
    "fetch_guidance_consistency": {"band": "HIGH", "credibility_score": 87.5, "hits_count": 7,
                                   "misses_count": 1, "n_quarters_analyzed": 8, "as_of": "2026-05-29"},
    "fetch_peer_crossread": {"growth_vs_peers": "in line", "subject_growth_5y": 0.08,
                             "peer_count": 5, "guidance_divergence": False},
    "fetch_activist_signal": {"known_activist_count": 1, "known_activist_filers": ["Elliott"]},
    "fetch_short_seller_signal": None,
    "fetch_governance_signal": {"summary": "Board is 88% independent with a lead independent director.",
                                "board_independence_pct": 88.0, "filing_date": "2026-01-10"},
    "fetch_alt_demand_signal": {"note": "App-download nowcast up 12% QoQ.", "as_of": "2026-05-20"},
    "fetch_clinical_signal": None,        # non-pharma → None
    "fetch_energy_macro_signal": {"summary": "NA rigs 612; crude stocks -2.4M bbl.", "as_of": "2026-05-23"},
}


def _stub_fetch(module_name, fn_name, *args, **kwargs):
    return _CANNED.get(fn_name)


def test_append_datapoints_enumerates_all_wired_sources(monkeypatch):
    monkeypatch.setattr(el, "_q1", lambda *a, **k: None)   # skip raw-SQL pulls
    monkeypatch.setattr(el, "_fetch", _stub_fetch)
    ledger: list = []
    verdict = {"sector": "Technology"}
    el._append_datapoints(ledger, _make_append(ledger), verdict, "AAPL", object())

    types = {e["source_type"] for e in ledger}
    # The previously-omitted independent/market/company signals must appear:
    for expected in (
        "institutional", "short_interest", "guidance_consistency",
        "peer_crossread", "activist", "proxy_governance", "alt_demand",
    ):
        assert expected in types, f"{expected} missing from ledger ({types})"
    # Provenance is set correctly on a representative independent + market one.
    by_type = {e["source_type"]: e for e in ledger}
    assert by_type["institutional"]["provenance_class"] == "market_derived"
    assert by_type["short_interest"]["provenance_class"] == "market_derived"
    assert by_type["peer_crossread"]["provenance_class"] == "independent"
    assert by_type["guidance_consistency"]["provenance_class"] == "self_reported"


def test_energy_macro_only_for_energy_sector(monkeypatch):
    monkeypatch.setattr(el, "_q1", lambda *a, **k: None)
    monkeypatch.setattr(el, "_fetch", _stub_fetch)

    # Tech sector → no energy macro entry
    led_tech: list = []
    el._append_datapoints(led_tech, _make_append(led_tech), {"sector": "Technology"}, "AAPL", object())
    assert "energy_macro" not in {e["source_type"] for e in led_tech}

    # Energy sector → energy macro present
    led_energy: list = []
    el._append_datapoints(led_energy, _make_append(led_energy), {"sector": "Energy"}, "XOM", object())
    assert "energy_macro" in {e["source_type"] for e in led_energy}


def test_filings_capped_at_two_per_side():
    """Filing excerpts must not dominate — max 2 bull + 2 bear."""
    verdict = {
        "bull_champion": {"items": [
            {"title": f"Opp {i}", "body": "x" * 80, "source_line": "10-K filed 2025-11-01"} for i in range(4)
        ]},
        "adversarial_challenge": {"items": [
            {"title": f"Risk {i}", "body": "y" * 80, "source_line": "10-K filed 2025-11-01"} for i in range(4)
        ]},
    }
    led = el.build_evidence_ledger(verdict, "AAPL", conn=None)
    assert sum(1 for e in led if e["source_type"] == "sec_filing" and e["kind"] == "filing_bull") <= 2
    assert sum(1 for e in led if e["source_type"] == "sec_filing" and e["kind"] == "filing_bear") <= 2
