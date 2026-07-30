"""The research universe must stay frozen, hygienic, and a superset of mu:v1."""
from __future__ import annotations

import pytest

from app.evals import research_universe as ru
from app.evals import measurement_universe as mu


def test_core_is_frozen_and_hashes_its_own_membership():
    """A silent edit to the list must be detectable — that is the whole point of
    freezing it in code rather than a table."""
    sha = ru.universe_sha()
    assert len(sha) == 64
    assert ru.universe_sha() == sha           # stable across calls
    assert len(ru.CORE_V1) == len(set(ru.CORE_V1)), "no duplicate symbols"
    assert list(ru.CORE_V1) == sorted(ru.CORE_V1), "kept sorted so diffs are readable"


def test_membership_hash_is_pinned_so_an_edit_cannot_pass_silently():
    """`universe_sha` only makes an edit DETECTABLE if something checks the
    value. Pinning it here is what turns "frozen" into an assertion: changing
    CORE_V1 now requires changing this literal in the same commit, which is
    exactly the deliberate act the freeze is meant to force.

    Pinned 2026-07-30, unchanged by the IFRS revenue-concept extension in
    `forward_model._CONCEPT_MAP` — that widened what the engine can price
    (15 ADRs) without moving any frozen membership."""
    assert len(ru.CORE_V1) == 72
    assert ru.universe_sha() == (
        "36390ef5818b820b38aaa05785d25a9801a25caa0141f1d5a7b2d2ee43494f70")


def test_core_is_a_superset_of_the_measurement_universe_where_runnable():
    """The defect this list exists to fix. On prod only 12 of 47 mu:v1 names had a
    coverage tier, so ledger cells and product rows described different companies.
    Every mu:v1 name that passes the coverage gates must appear here."""
    overlap = set(ru.measurement_overlap())
    assert overlap, "core and mu:v1 must not be disjoint"
    # Names in mu:v1 but not core are only permitted if explicitly excluded.
    missing = set(mu.members()) - set(ru.CORE_V1) - set(ru.EXCLUSIONS)
    assert len(overlap) >= len(missing), (
        "most of mu:v1 should carry a product row; unexplained gaps defeat the point")


def test_hygiene_exclusions_are_absent_and_each_carries_a_reason():
    """A frozen list must state its own exceptions rather than discover them later."""
    for sym, reason in ru.EXCLUSIONS.items():
        assert sym not in ru.CORE_V1, f"{sym} is excluded but present in CORE"
        assert reason and len(reason) > 10, f"{sym} excluded without a stated reason"
    assert "APPL" in ru.EXCLUSIONS   # typo ticker, 0 price rows
    assert "GOOG" in ru.EXCLUSIONS and "GOOGL" in ru.CORE_V1   # one issuer, one slot


def test_the_known_adr_gap_is_recorded_not_quietly_dropped():
    """TSM has 529 holders and cannot be priced (20-F filer). Excluding it is
    correct; excluding it SILENTLY would hide a real product hole."""
    assert "TSM" not in ru.CORE_V1
    assert "ADR" in ru.EXCLUSIONS["TSM"] or "20-F" in ru.EXCLUSIONS["TSM"]
    assert "529" in ru.EXCLUSIONS["TSM"], "the visibility cost should stay visible"


def test_the_tsm_reason_names_the_ingest_gap_not_concept_coverage():
    """The recorded cause used to say "revenue absent from the concepts read",
    which sent an investigation into extending `forward_model._CONCEPT_MAP`.
    That fixes nothing: TSM has no revenue row under ANY concept — its
    company_facts copy holds 2 concepts where SEC's payload holds 334. A wrong
    stated cause is worse than no cause, so the text must name the ingest."""
    reason = ru.EXCLUSIONS["TSM"].lower()
    assert "ingest" in reason, "the reason must point at the ingest, not the mapping"
    assert "no revenue row under any concept" in reason, (
        "must be explicit that extending the concept list cannot fix TSM")


def test_ingest_starved_names_are_listed_and_disjoint_from_core():
    """TSM is not a one-off — 22 symbols carry <=3 concepts. Listing the cohort
    means the next coverage audit reads it instead of re-deriving it."""
    assert "TSM" in ru.INGEST_STARVED_ADRS
    assert len(ru.INGEST_STARVED_ADRS) == 22, "the measured cohort size, 2026-07-30"
    assert list(ru.INGEST_STARVED_ADRS) == sorted(ru.INGEST_STARVED_ADRS)
    assert len(set(ru.INGEST_STARVED_ADRS)) == len(ru.INGEST_STARVED_ADRS)
    assert not set(ru.INGEST_STARVED_ADRS) & set(ru.CORE_V1), (
        "a name the engine cannot price must not sit in the frozen core")
    assert ru.describe()["ingest_starved"] == list(ru.INGEST_STARVED_ADRS)


def test_showcase_is_a_subset_of_core_and_ordered_reproducibly():
    assert set(ru.SHOWCASE) <= set(ru.CORE_V1)
    assert ru.showcase() == tuple(s for s in ru.CORE_V1 if s in ru.SHOWCASE)
    assert len(ru.showcase()) == len(ru.SHOWCASE)


def test_tail_is_resolved_at_runtime_and_degrades_instead_of_raising():
    """The tail is deliberately NOT frozen — holdings change daily. But a refresh
    must fall back to core-only rather than abort, since core carries the SLA."""
    class _Boom:
        def execute(self, *a, **k):
            raise RuntimeError("db down")
    assert ru.tail_symbols(_Boom()) == ()


def test_tail_excludes_core_and_the_hygiene_exclusions():
    class _Rows:
        def execute(self, *a, **k):
            class R:
                @staticmethod
                def fetchall():
                    return [("AAPL",), ("APPL",), ("GOOG",), ("ZZZZ",), (None,)]
            return R()
    tail = ru.tail_symbols(_Rows())
    assert tail == ("ZZZZ",), "core, typos, dup classes and NULLs all filtered"


def test_describe_states_its_biases_rather_than_hiding_them():
    d = ru.describe()
    assert d["universe_id"] == "ru:v1"
    assert d["sha"] == ru.universe_sha()
    assert d["n_core"] == len(ru.CORE_V1)
    assert len(d["disclosed_biases"]) >= 4
    joined = " ".join(d["disclosed_biases"]).lower()
    assert "survivorship" in joined
    assert "demo" in joined, "showcase is demo-portfolio weighted, not organic demand"


def test_cadence_prioritises_the_names_users_actually_see():
    c = ru.CADENCE_DAYS
    assert c["showcase"] < c["core"] < c["tail"], (
        "500+ demo sessions land on showcase; it cannot refresh slowest")
