"""The fixed measurement universe, and sealing it alongside the readout rule.

The ledger's universe was recomputed at every anchor from a market-cap band
intersected with growing doc coverage, then truncated — four drift channels, one of
them return-correlated (in a rising tape winners exit the band's top and losers
enter from above). `score_forward` pools residuals across anchors into one
Spearman, so a drifting membership confounds every cross-sectional statistic it
produces. Meanwhile `universe` was stored on the row but appeared in no WHERE
clause, no unique index and not in the digest, so membership could change
invisibly; and lambda is deliberately never baked, so the seal locked the inputs
while leaving the readout free to be chosen after the outcome.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.evals import measurement_universe as mu
from app.evals import forward_ledger as fl


# ---------------------------------------------------------------------------
# the universe itself
# ---------------------------------------------------------------------------

def test_universe_is_frozen_sorted_and_unique():
    syms = mu.members()
    assert len(syms) == len(set(syms)), "no duplicate members"
    assert list(syms) == sorted(syms), "membership is canonically ordered"
    assert 30 <= len(syms) <= 80, f"unexpected size {len(syms)}"


def test_universe_excludes_etfs_and_duplicate_share_classes():
    """These are recorded exclusions, not accidents — an ETF has no company
    fundamentals to forecast, and one issuer must not hold two slots."""
    syms = set(mu.members())
    for etf in ("SLV", "USO", "SPY", "VTI"):
        assert etf not in syms, f"{etf} is an ETF"
    assert "GOOG" not in syms and "GOOGL" in syms, "one slot per issuer"


def test_universe_excludes_non_fcf_invertible_sectors():
    """Banks / insurers / REITs abstain from the kernel by design, so a
    DCF-derived reading has no defined output for them."""
    syms = set(mu.members())
    for name in ("JPM", "BAC", "GS", "WFC", "SPG", "O", "PLD", "AIG", "MET"):
        assert name not in syms, f"{name} is not FCF-invertible"


def test_universe_sha_is_membership_sensitive_and_order_insensitive():
    base = mu.universe_sha()
    assert base == mu.universe_sha(tuple(reversed(mu.members()))), "order must not matter"
    assert base != mu.universe_sha(mu.members() + ("ZZZZ",)), "an added name must move it"
    assert base != mu.universe_sha(mu.members()[:-1]), "a removed name must move it"
    assert len(base) == 64


def test_describe_discloses_exclusions_and_biases():
    """A pre-registration has to state its own exceptions and known biases up
    front, or it isn't one."""
    d = mu.describe()
    assert d["universe_id"] == mu.MEASUREMENT_UNIVERSE_ID
    assert d["n"] == len(mu.members())
    assert d["universe_sha"] == mu.universe_sha()
    assert "survivorship" in d["disclosed_biases"]
    assert d["excluded"]["etfs"] == ["SLV", "USO"]
    assert d["readout_rule"] == mu.READOUT_RULE


def test_readout_rule_names_estimator_orthogonalisation_statistic_and_horizon():
    """Sealing a vague label would not constrain anything."""
    r = mu.READOUT_RULE
    for part in ("equal_weight_5seat", "orth:qv", "stat:spearman", "h:365d", "lambda"):
        assert part in r, f"readout rule must pin {part}"


def test_is_member():
    assert mu.is_member("aapl") and mu.is_member("AAPL")
    assert not mu.is_member("JPM") and not mu.is_member("")


# ---------------------------------------------------------------------------
# sealing the universe + readout write-once
# ---------------------------------------------------------------------------

@pytest.fixture
def conn():
    eng = create_engine("sqlite:///:memory:")
    return eng.connect()


def _seal(conn, **kw):
    return fl._record_commitment(
        conn, "signal", "2026-07-30", "arm:v1", "",
        kw.pop("digest", "d" * 64), kw.pop("n", 10), **kw)


def test_first_seal_captures_universe_and_readout(conn):
    res = _seal(conn, universe_id="mu:v1", universe_sha="a" * 64,
                readout_rule=mu.READOUT_RULE)
    assert res["first_seal"] is True
    assert res["universe_id"] == "mu:v1"
    assert res["universe_sha"] == "a" * 64
    assert res["readout_rule"] == mu.READOUT_RULE
    assert res["universe_drift"] is False and res["readout_drift"] is False


def test_membership_change_surfaces_as_drift_and_never_overwrites(conn):
    _seal(conn, universe_id="mu:v1", universe_sha="a" * 64, readout_rule=mu.READOUT_RULE)

    again = _seal(conn, universe_id="mu:v1", universe_sha="b" * 64,
                  readout_rule=mu.READOUT_RULE)

    assert again["first_seal"] is False
    assert again["universe_drift"] is True, "an edited membership must be detectable"
    assert again["universe_sha"] == "a" * 64, "the ORIGINAL commitment is preserved"


def test_swapping_the_primary_readout_surfaces_as_drift(conn):
    """Post-hoc lambda shopping is the failure this closes."""
    _seal(conn, universe_id="mu:v1", universe_sha="a" * 64, readout_rule=mu.READOUT_RULE)

    again = _seal(conn, universe_id="mu:v1", universe_sha="a" * 64,
                  readout_rule="ensemble:fitted_weights|lambda:0.7")

    assert again["readout_drift"] is True
    assert again["readout_rule"] == mu.READOUT_RULE, "committed readout is preserved"


def test_digest_semantics_are_untouched(conn):
    """The whole point of using extra COLUMNS rather than digest inputs: a changed
    digest still reads as a violation, and an unchanged one still verifies."""
    _seal(conn, digest="d" * 64, universe_id="mu:v1", universe_sha="a" * 64,
          readout_rule=mu.READOUT_RULE)

    same = _seal(conn, digest="d" * 64, universe_id="mu:v1", universe_sha="a" * 64,
                 readout_rule=mu.READOUT_RULE)
    assert same["verified"] is True

    changed = _seal(conn, digest="e" * 64, universe_id="mu:v1", universe_sha="a" * 64,
                    readout_rule=mu.READOUT_RULE)
    assert changed["verified"] is False
    assert changed["committed_digest"] == "d" * 64


def test_legacy_commitment_without_universe_still_verifies(conn):
    """Existing sealed anchors carry NULL for the new fields. They must keep
    verifying — changing the digest recipe instead would have made every historical
    seal look tampered with."""
    fl._ensure_commitments_table(conn)
    conn.execute(text(
        "INSERT INTO ledger_seal_commitments (ledger, anchor_date, model_version, scope, "
        "committed_digest, n_rows, committed_at) VALUES ('signal','2026-01-01','old:v1','',:d,5,'x')"
    ), {"d": "c" * 64})
    conn.commit()

    res = fl._record_commitment(conn, "signal", "2026-01-01", "old:v1", "", "c" * 64, 5)
    assert res["verified"] is True
    assert res["universe_drift"] is False, "a NULL commitment cannot drift"
    assert res["readout_drift"] is False
