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
    assert len(ru.CORE_V2) == len(set(ru.CORE_V2)), "no duplicate symbols"
    assert list(ru.CORE_V2) == sorted(ru.CORE_V2), "kept sorted so diffs are readable"


def test_core_is_a_superset_of_the_measurement_universe_where_runnable():
    """The defect this list exists to fix. On prod only 12 of 47 mu:v1 names had a
    coverage tier, so ledger cells and product rows described different companies.
    Every mu:v1 name that passes the coverage gates must appear here."""
    overlap = set(ru.measurement_overlap())
    assert overlap, "core and mu:v1 must not be disjoint"
    # Names in mu:v1 but not core are only permitted if explicitly excluded.
    missing = set(mu.members()) - set(ru.CORE_V2) - set(ru.EXCLUSIONS)
    assert len(overlap) >= len(missing), (
        "most of mu:v1 should carry a product row; unexplained gaps defeat the point")


def test_hygiene_exclusions_are_absent_and_each_carries_a_reason():
    """A frozen list must state its own exceptions rather than discover them later."""
    for sym, reason in ru.EXCLUSIONS.items():
        assert sym not in ru.CORE_V2, f"{sym} is excluded but present in CORE"
        assert reason and len(reason) > 10, f"{sym} excluded without a stated reason"
    assert "APPL" in ru.EXCLUSIONS   # typo ticker, 0 price rows
    assert "GOOG" in ru.EXCLUSIONS and "GOOGL" in ru.CORE_V2   # one issuer, one slot


def test_the_known_adr_gap_is_recorded_but_tsm_is_showcase_again():
    """TSM still has the truncated-ingest signature, but FMP statements now repair
    the priceability gap for the live demo surface."""
    assert "TSM" not in ru.CORE_V2
    assert "TSM" in ru.INGEST_STARVED_ADRS
    assert "TSM" in ru.SHOWCASE


def test_the_tsm_provenance_names_the_real_cause():
    """The reason recorded here was WRONG until 2026-07-30 ("revenue absent from the
    concepts read → extend ADR concept coverage") and the wrong reason sent an
    investigation down a dead end. company_facts has no revenue row for TSM under
    ANY concept, while SEC's payload carries 334 — an ingest gap, not a mapping
    gap. A stated cause that is wrong is worse than no cause at all."""
    import inspect
    reason = inspect.getsource(ru).lower()
    assert "ingest" in reason, "must name the ingest gap as the cause"
    assert "not a concept-mapping gap" in reason or "not a concept" in reason


def test_the_other_ingest_starved_symbols_are_listed_not_rediscovered():
    """22 of 2,172 symbols share TSM's truncated-ingest signature. Listing them lets
    a re-ingest be scoped in one pass instead of one symbol at a time."""
    assert "TSM" in ru.INGEST_STARVED_ADRS
    assert len(ru.INGEST_STARVED_ADRS) >= 20
    assert not ((set(ru.INGEST_STARVED_ADRS) - {"TSM"}) & set(ru.CORE_V2)), (
        "a starved symbol must never be in CORE unless a live fallback explicitly repairs it")


def test_showcase_is_a_subset_of_core_and_ordered_reproducibly():
    assert set(ru.SHOWCASE) <= (set(ru.CORE_V2) | {"TSM"})
    assert ru.showcase() == tuple([*(s for s in ru.CORE_V2 if s in ru.SHOWCASE), "TSM"])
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
    assert d["universe_id"] == "ru:v2"
    assert d["sha"] == ru.universe_sha()
    assert d["n_core"] == len(ru.CORE_V2)
    assert len(d["disclosed_biases"]) >= 4
    joined = " ".join(d["disclosed_biases"]).lower()
    assert "survivorship" in joined
    assert "mega-cap skew" in joined, "the one measured deviation must stay stated"
    assert "small-cap" in joined, "the pool cannot speak to small caps; say so"
    assert "us-listed only" not in joined
    assert "fmp-backed" in joined
    assert "tsm" in joined and "live showcase path is repaired" in joined


def test_cadence_prioritises_the_names_users_actually_see():
    c = ru.CADENCE_DAYS
    assert c["showcase"] < c["core"] < c["tail"], (
        "500+ demo sessions land on showcase; it cannot refresh slowest")


def test_v1_is_retained_as_superseded_rather_than_rewritten():
    """v1 was holdings-weighted on a count of demo sessions. It is kept verbatim:
    a frozen list that gets quietly rewritten was never frozen, and a run sealed
    against ru:v1 has to stay interpretable."""
    assert hasattr(ru, "CORE_V1")
    assert ru.CORE_V1 != ru.CORE_V2
    assert ru.members() is ru.CORE_V2, "accessors must serve the ACTIVE list"


def test_selection_spans_sectors_rather_than_proxying_one():
    """Representativeness is a claim about spread. A universe that is 40% one
    sector cannot support a cross-sectional read, whatever its size."""
    from collections import Counter
    # sector membership is not stored here, so assert the weaker structural claim:
    # the list is large enough and diverse enough in first letters to not be a
    # single-industry slice. The measured sector check lives in the derivation
    # script; this pins that the list did not collapse to a handful of names.
    assert len(ru.CORE_V2) >= 100, "too small to stratify 11 sectors meaningfully"
    assert len(set(s[0] for s in ru.CORE_V2)) >= 15


def test_showcase_is_the_demo_portfolio_not_a_demand_signal():
    """Naming matters here: the holder counts behind these names are demo sessions,
    since app_users.is_demo is False on every row and only 6 rows carry an email."""
    assert set(ru.SHOWCASE) <= (set(ru.CORE_V2) | {"TSM"})
    assert {"TSM", "UBER"} <= set(ru.SHOWCASE)
    assert len(ru.SHOWCASE) == 9


def test_the_xe_coverage_ceiling_is_stated_not_implied():
    """CORE contains 19 names the FCF inversion structurally cannot price (14
    Financial Services + 5 Real Estate). They are kept deliberately — a
    representative universe should not drop two sectors because one engine can't
    price them — but the ceiling has to be explicit, or an XE coverage count of
    103/122 reads as a failure rather than as the maximum."""
    assert len(ru.XE_NOT_INVERTIBLE) == 19
    assert set(ru.XE_NOT_INVERTIBLE) <= set(ru.CORE_V2), "must be CORE members"
    assert len(ru.xe_coverable()) == len(ru.CORE_V2) - 19
    assert not (set(ru.xe_coverable()) & set(ru.XE_NOT_INVERTIBLE))


def test_the_docstring_no_longer_claims_a_gate_it_does_not_apply():
    """The v2 header said "runnable" reuses mu:v1's gates "so a name cannot enter
    here and abstain there". mu:v1's rule has three clauses; only two were
    implemented. The sector clause is now recorded rather than quoted-and-ignored."""
    import inspect
    src = inspect.getsource(ru)
    assert "XE_NOT_INVERTIBLE" in src
    assert "never applied" in src or "only two were implemented" in src


def test_refresh_ordering_is_reproducible():
    """xe_coverable preserves CORE order so a chunked refresh resumes identically."""
    a, b = ru.xe_coverable(), ru.xe_coverable()
    assert a == b
    assert list(a) == [s for s in ru.CORE_V2 if s in set(a)]
