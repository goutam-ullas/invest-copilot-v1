"""shape_ledger_for_reader — shared ledger→buckets transform (chat + research)."""
from __future__ import annotations

from app.engines.evidence_ledger import shape_ledger_for_reader


def test_empty_inputs():
    for v in (None, [], "x", {}):
        s = shape_ledger_for_reader(v)
        assert s["evidence"] == [] and s["evidence_buckets"] is None
        assert s["total"] == 0 and s["independence_ratio"] is None


def test_buckets_and_independence_ratio():
    raw = [
        {"id": 1, "source_type": "sec_filing", "provenance_class": "self_reported",
         "as_of": "2026-01-01", "excerpt": "Risk factor text"},
        {"id": 2, "source_type": "sell_side", "provenance_class": "independent",
         "datapoint": {"label": "PT", "value": 100}},
        {"id": 3, "source_type": "short_interest", "provenance_class": "market_derived"},
    ]
    s = shape_ledger_for_reader(raw)
    assert s["total"] == 3
    assert s["independent"] == 2  # independent + market_derived count toward independence
    assert abs(s["independence_ratio"] - (2 / 3)) < 1e-9
    keys = {b["key"] for b in s["evidence_buckets"]["buckets"]}
    assert {"independent", "market", "company"} <= keys
    # reader fields present + jargon-free labels
    for e in s["evidence"]:
        assert e["provenance_label"] and e["bucket"] in ("independent", "market", "company", "model")


def test_skips_non_dict_items():
    s = shape_ledger_for_reader([{"id": 1, "provenance_class": "independent"}, "junk", None])
    assert s["total"] == 1
