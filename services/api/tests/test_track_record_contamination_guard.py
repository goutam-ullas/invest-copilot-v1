"""The public /track-record/book surface must never present a de-admitted-sleeve seal as clean.

WHY A ROUTE TEST AND NOT JUST A UNIT TEST. The contamination set was already declared in
`combined_book.py` and already enforced by a unit test -- and the public surface rendered the
contaminated anchors anyway, because nothing connected the declaration to the thing users see.
Track-Along's entire pitch is verifiability, so a known defect omitted from the surface is the
specific failure it claims immunity to. This test asserts the connection, not the declaration.
"""
from __future__ import annotations

import pytest

from app.evals import combined_book as cb


def _fake_record():
    """A book record shaped like `book_public_record`, carrying one clean and one contaminated book.

    `performance` is present on the contaminated book on purpose: the guard must withhold the WHOLE
    book, because that aggregate is computed over the contaminated anchors.
    """
    return {
        "ok": True, "horizon_days": 365, "as_of": "2026-08-02",
        "maturity_cutoff": "2025-08-02", "universe": "ru:v2",
        "books": [
            {"model_version": "combined_multistrat:v1", "book_type": "multistrat_mvf",
             "anchors": [{"anchor_date": "2026-07-28"}], "performance": None},
            {"model_version": "combined_multistrat:v1", "book_type": "multistrat_mv",
             "anchors": [{"anchor_date": "2026-07-27"}, {"anchor_date": "2026-07-28"}],
             "performance": {"median_return": 0.12}},
            {"model_version": "combined_multistrat:v1", "book_type": "multistrat_ec",
             "anchors": [{"anchor_date": "2026-07-22"}], "performance": {"median_return": 0.09}},
        ],
        "disclaimer": "x",
    }


@pytest.fixture
def route(monkeypatch):
    from app.routes import track_record as tr
    monkeypatch.setattr(tr, "_cache_get", lambda *_a, **_k: None)
    monkeypatch.setattr(tr, "_cache_set", lambda *_a, **_k: None)
    import app.evals.forward_ledger as fl
    monkeypatch.setattr(fl, "book_public_record", lambda **_k: _fake_record())
    return tr


def test_contaminated_books_never_reach_the_live_surface(route):
    out = route.get_book_public_record(horizon=365)
    shown = {b["book_type"] for b in out["books"]}
    assert "multistrat_mv" not in shown, "options_flow-contaminated book published as clean"
    assert "multistrat_ec" not in shown, "trend_tsmom-contaminated book published as clean"
    assert shown == {"multistrat_mvf"}


def test_withholding_is_disclosed_with_the_reason(route):
    out = route.get_book_public_record(horizon=365)
    w = {b["book_type"]: b for b in out["withheld_contaminated_books"]}
    assert set(w) == {"multistrat_mv", "multistrat_ec"}
    assert w["multistrat_mv"]["de_admitted_sleeves"] == ["options_flow"]
    # The defect that the hand-maintained list missed entirely.
    assert w["multistrat_ec"]["de_admitted_sleeves"] == ["trend_tsmom"]


def test_no_withheld_performance_figure_is_published(route):
    """Disclose that a book was withheld and why -- never its return."""
    out = route.get_book_public_record(horizon=365)
    for b in out["withheld_contaminated_books"]:
        assert "performance" not in b
        assert "median_return" not in str(b.get("de_admitted_sleeves", ""))


def test_unclassified_multistrat_book_fails_closed(route, monkeypatch):
    """A multistrat book sealed tomorrow must not default onto the public surface."""
    import app.evals.forward_ledger as fl
    rec = _fake_record()
    rec["books"].append({"model_version": "combined_multistrat:v1",
                         "book_type": "multistrat_brand_new",
                         "anchors": [{"anchor_date": "2027-01-01"}], "performance": None})
    monkeypatch.setattr(fl, "book_public_record", lambda **_k: rec)
    out = route.get_book_public_record(horizon=365)
    assert "multistrat_brand_new" not in {b["book_type"] for b in out["books"]}
    assert "multistrat_brand_new" in {b["book_type"] for b in out["withheld_contaminated_books"]}


def test_non_multistrat_books_are_unaffected(route, monkeypatch):
    """The guard must not silently swallow unrelated books it was never meant to police."""
    import app.evals.forward_ledger as fl
    rec = _fake_record()
    rec["books"].append({"model_version": "qv_active:v1", "book_type": "qv_active_lo",
                         "anchors": [{"anchor_date": "2026-07-28"}], "performance": None})
    monkeypatch.setattr(fl, "book_public_record", lambda **_k: rec)
    out = route.get_book_public_record(horizon=365)
    assert "qv_active_lo" in {b["book_type"] for b in out["books"]}


def test_the_audited_clean_set_is_exactly_two_books():
    clean = sorted(k for k, v in cb.SEAL_SLEEVE_AUDIT.items() if v == set())
    assert clean == [("multistrat_mvf", "2026-07-28"), ("multistrat_mvf_vt", "2026-07-28")]


def test_de_admitted_pods_are_controls_not_live_books(route, monkeypatch):
    """options_flow was killed for LOOKAHEAD -- its edge was not real -- and the surface was emitting
    it in `books` with exactly the shape of a live book. DE_ADMITTED_USE_RULE says CONTROL only."""
    import app.evals.forward_ledger as fl
    rec = _fake_record()
    rec["books"].append({"model_version": "options_flow:v1", "book_type": "options_flow",
                         "anchors": [{"anchor_date": "2026-07-28"}], "performance": None})
    rec["books"].append({"model_version": "trend_tsmom:v1", "book_type": "trend_tsmom",
                         "anchors": [{"anchor_date": "2026-07-22"}], "performance": None})
    monkeypatch.setattr(fl, "book_public_record", lambda **_k: rec)
    out = route.get_book_public_record(horizon=365)

    shown = {b["book_type"] for b in out["books"]}
    assert "options_flow" not in shown, "a LOOKAHEAD-killed pod published as a live book"
    assert "trend_tsmom" not in shown

    ctl = {b["book_type"]: b for b in out["de_admitted_controls"]}
    assert set(ctl) == {"options_flow", "trend_tsmom"}
    assert ctl["options_flow"]["de_admitted"] is True
    assert ctl["options_flow"]["de_admitted_on"] == "2026-07-27"
    assert "look-ahead" in ctl["options_flow"]["de_admitted_reason"]
    assert "CONTROL only" in ctl["options_flow"]["use_rule"]
