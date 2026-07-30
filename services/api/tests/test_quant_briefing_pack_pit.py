"""Per-block temporal provenance for the evidence pack.

Five of the pack's six evidence blocks ignored `as_of` — only `snippets` was
filtered. That was verified on 2026-07-14 and routed around in the eval layer
(`app/evals/pit_fundamentals.py`) rather than fixed, so the production seat path
kept consuming a pack whose structured evidence was byte-identical across anchors,
i.e. it leaked the future.

Two of the five are gateable by simply forwarding a parameter that already exists:
`_extract_historical(anchor_date=)` and `get_guidance_track_record(as_of=)`. The
other three have no as-of capable reader, and a `published_at <= anchor` rule is
structurally inapplicable to them anyway — `piotroski_f`, `revision_momentum_90d`
are bare floats with no date. So the pack now reports provenance PER BLOCK instead
of making a blanket claim, and the claim string is deliberately
"no_naive_lookahead_on_gated_blocks", never "point-in-time correct".
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import quant_briefing as qb


@pytest.fixture
def conn():
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("""
        CREATE TABLE company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT, value REAL,
            period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT
        )
    """))
    return c


def _seed_years(c, symbol="TEST", years=range(2017, 2024)):
    """FY revenue/OI/D&A for each year, filed ~2 months after the period ends."""
    for i, y in enumerate(years):
        rev = 1000.0 * (1.12 ** i)
        pe, filed = f"{y}-12-31", f"{y + 1}-02-28"
        for concept, val in (
            ("Revenues", rev),
            ("OperatingIncomeLoss", rev * 0.20),
            ("DepreciationDepletionAndAmortization", rev * 0.05),
        ):
            c.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fp, filed) "
                "VALUES (:s, :c, 'USD', :v, :pe, 'FY', :f)"
            ), {"s": symbol, "c": concept, "v": val, "pe": pe, "f": filed})


# ---------------------------------------------------------------------------
# anchor normalisation
# ---------------------------------------------------------------------------

def test_pit_anchor_str_normalises_shapes():
    from datetime import date, datetime, timezone

    assert qb._pit_anchor_str(None) is None
    assert qb._pit_anchor_str("2026-07-30") == "2026-07-30"
    assert qb._pit_anchor_str("2026-07-30T12:00:00+00:00") == "2026-07-30"
    assert qb._pit_anchor_str(date(2026, 7, 30)) == "2026-07-30"
    assert qb._pit_anchor_str(datetime(2026, 7, 30, 12, tzinfo=timezone.utc)) == "2026-07-30"
    assert qb._pit_anchor_str("garbage") is None


# ---------------------------------------------------------------------------
# the leak test: a gated block MUST change across anchors
# ---------------------------------------------------------------------------

def test_growth_margin_history_differs_across_anchors(conn):
    """The `pit_fundamentals.leak_audit` heuristic as a unit test: a feature that
    does NOT change across a multi-year anchor gap is a suspected leak. Before the
    fix this block was byte-identical at every anchor."""
    _seed_years(conn)

    early = qb._pack_growth_margin_history("TEST", conn, as_of="2021-06-30")
    late = qb._pack_growth_margin_history("TEST", conn, as_of="2024-06-30")

    assert early, "an anchored read must still return data"
    assert late
    assert early != late, "block did not move across a 3-year anchor gap -> leaking"


def test_growth_margin_history_ignores_filings_after_the_anchor(conn):
    """A filing published after the anchor must be invisible."""
    _seed_years(conn, years=range(2017, 2021))          # filed through 2021-02
    baseline = qb._pack_growth_margin_history("TEST", conn, as_of="2021-06-30")

    # a later year arrives, filed well after the anchor
    _seed_years(conn, years=range(2021, 2024))
    after = qb._pack_growth_margin_history("TEST", conn, as_of="2021-06-30")

    assert after == baseline, "post-anchor filings must not change an anchored read"


def test_growth_margin_history_live_path_sees_everything(conn):
    """as_of=None keeps the existing live behaviour."""
    _seed_years(conn, years=range(2017, 2021))
    before = qb._pack_growth_margin_history("TEST", conn)
    _seed_years(conn, years=range(2021, 2024))
    after = qb._pack_growth_margin_history("TEST", conn)

    assert before != after, "the live path should reflect newly-arrived facts"


# ---------------------------------------------------------------------------
# per-block provenance
# ---------------------------------------------------------------------------

def test_per_block_pit_separates_gated_from_ungated():
    evidence = {
        "snippets": [{"title": "x"}],
        "growth_margin_history": {"rev_cagr_5y": 0.1},
        "guidance_track_record": {"band": "meets"},
        "fundamentals": {"piotroski_f": 7},
        "segments": [{"name": "A"}],
        "consensus_growth": {"revision_momentum_90d": 0.02},
    }
    rep = qb._per_block_pit(evidence, "2026-07-30")

    assert rep["mode"] == "anchored"
    assert rep["anchor"] == "2026-07-30"
    assert set(rep["gated_blocks"]) == {
        "snippets", "growth_margin_history", "guidance_track_record"}
    assert set(rep["ungated_blocks"]) == {
        "fundamentals", "segments", "consensus_growth"}


def test_per_block_pit_never_claims_point_in_time_correctness():
    """The guarantee is narrow on purpose: vendor restatements, current-value
    stores and undated documents all sit outside it."""
    rep = qb._per_block_pit({"snippets": [1]}, "2026-07-30")
    assert rep["claim"] == "no_naive_lookahead_on_gated_blocks"
    assert "point_in_time_correct" not in rep["claim"]


def test_per_block_pit_live_mode_makes_no_temporal_claim():
    rep = qb._per_block_pit({"snippets": [1], "fundamentals": {"x": 1}}, None)
    assert rep["mode"] == "live"
    assert rep["claim"] == "current_data"
    # `gated` is None (not False) — no anchor was requested, so the question
    # of gating does not apply.
    assert all(b["gated"] is None for b in rep["blocks"].values())
    assert rep["gated_blocks"] == [] and rep["ungated_blocks"] == []


def test_per_block_pit_reports_absent_blocks_and_reasons():
    rep = qb._per_block_pit({"snippets": []}, "2026-07-30")
    assert rep["blocks"]["snippets"]["present"] is False
    assert rep["blocks"]["consensus_growth"]["gated"] is False
    # the reason a block cannot be gated is recorded, not implied
    assert "now()" in rep["blocks"]["consensus_growth"]["note"]
    assert "as_of" in rep["blocks"]["fundamentals"]["note"]
    # and the mechanism for the gated ones is named
    assert "anchor_date" in rep["blocks"]["growth_margin_history"]["via"]


def test_undated_snippet_caveat_is_recorded():
    """The snippets gate admits documents with a NULL published_at, so it is not a
    hard gate. That has to be visible rather than assumed away."""
    rep = qb._per_block_pit({"snippets": [1]}, "2026-07-30")
    note = rep["blocks"]["snippets"]["note"].lower()
    assert "undated" in note and "not a hard gate" in note
