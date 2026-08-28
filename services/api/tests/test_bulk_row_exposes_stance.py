"""List surfaces need the stance, or they can only show the old label.

Opportunities, the screener table and the chat cards all render from
`_shape_analyst_row_dual_channel`. Without `methods_vs_price` on that row they
have nothing to show but POSITIVE / NEUTRAL / NEGATIVE — which on the eight
demo symbols was NEUTRAL for every one of them, across expected upside running
from -15.8% to +42.8%.

They also need to know when a verdict was manufactured rather than analysed,
so a list cannot present a fabricated NEUTRAL as though it were analysis.
"""
from __future__ import annotations

from app.routes.engines import _shape_analyst_row_dual_channel as shape


def test_the_stance_reaches_list_surfaces():
    out = shape({"symbol": "MSFT", "checklist_json": {
        "methods_vs_price": {"stance": "split", "label": "Our methods disagree"},
        "methodology_used": ["revenue_dcf", "forward_pe"]}})
    assert out["methods_vs_price"]["stance"] == "split"
    assert out["analysis_degraded"] is False


def test_it_is_also_found_nested_inside_the_matrix():
    """Written at the top level now, but older rows carry it only inside
    `valuation_by_method`."""
    out = shape({"symbol": "X", "checklist_json": {
        "valuation_by_method": {"methods_vs_price": {"stance": "supported"}}}})
    assert out["methods_vs_price"]["stance"] == "supported"


def test_a_manufactured_verdict_is_flagged_to_the_list():
    out = shape({"symbol": "AVGO", "checklist_json": {
        "methodology_used": ["timeout_fallback"]}})
    assert out["analysis_degraded"] is True
    assert out["methods_vs_price"] is None


def test_legacy_rows_degrade_quietly_rather_than_raising():
    """Rows written before any of this must still shape."""
    out = shape({"symbol": "OLD", "checklist_json": {}})
    assert out["methods_vs_price"] is None
    assert out["analysis_degraded"] is False
    out2 = shape({"symbol": "OLD2"})
    assert out2["analysis_degraded"] is False
