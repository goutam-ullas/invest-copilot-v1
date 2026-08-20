"""Tests for app/evals/effective_config.py.

TWO KINDS OF TEST HERE, AND THE SECOND KIND IS THE POINT.

1. Ordinary behaviour tests.
2. SABOTAGE TESTS — for every check, break the thing it guards and assert the check goes
   RED, then restore it and assert it goes GREEN. This repo has had at least four guards
   pass on deliberately broken code (a vacuous PSD assertion, a recovery test on a branch
   production never takes, an idempotency test asserting a derived view that collapsed
   duplicates, an "inert" tradability guard excluding 0.0000% of names). A guard that
   cannot be shown to fail is not evidence.

The suite deliberately does NOT assert that the current environment is coherent — dev and
CI legitimately run with flags unset, and a test that fails there would be noise. Instead
`test_known_incoherences_are_exactly_the_declared_baseline` pins the KNOWN-BAD set, so a
NEW incoherence breaks the build and FIXING a known one also breaks it, forcing the
baseline to be updated deliberately rather than drifting.
"""
from __future__ import annotations

from app.evals import effective_config as ec


# Incoherences known and accepted as of 2026-08-19. Each must be either fixed (and removed
# from here) or explicitly justified. Update this set ONLY with the change that moves it.
KNOWN_INCOHERENT = {
    # The Lead Analyst system prompt asserts server-side view derivation while
    # LA_RECONCILE_VERDICT defaults off. Found by a paid run
    # (program4-lead-analyst-cost-discovery-result-v1); prod may set the flag, but the
    # DEFAULT is incoherent and that default is what the cost-discovery run used.
    "la_view_derivation",
}


# --------------------------------------------------------------------------- behaviour
def test_audit_runs_every_check_and_reports_shape():
    a = ec.audit()
    assert a["n_checks"] == len(ec.CHECKS)
    for name, r in a["checks"].items():
        assert "ok" in r and "severity" in r and "claim" in r
        assert r["severity"] in (ec.SEV_CRITICAL, ec.SEV_WARN)


def test_audit_never_raises_when_a_check_explodes(monkeypatch):
    def boom():
        raise RuntimeError("synthetic")
    monkeypatch.setitem(ec.CHECKS, "boom", (boom, ec.SEV_CRITICAL, "synthetic"))
    a = ec.audit()
    assert a["checks"]["boom"]["ok"] is False
    assert "check raised" in a["checks"]["boom"]["detail"]


def test_only_filter_restricts_the_run():
    a = ec.audit(only=["outcome_winsorization_off"])
    assert list(a["checks"]) == ["outcome_winsorization_off"]


def test_known_incoherences_are_exactly_the_declared_baseline():
    """A NEW incoherence fails here. So does fixing a known one — update the baseline."""
    found = set(ec.audit()["incoherent"])
    assert found == KNOWN_INCOHERENT, (
        f"effective-config baseline moved.\n"
        f"  newly incoherent : {sorted(found - KNOWN_INCOHERENT)}\n"
        f"  newly fixed      : {sorted(KNOWN_INCOHERENT - found)}\n"
        f"Update KNOWN_INCOHERENT in this file with the change that moves it.")


# --------------------------------------------------------------------------- sabotage
def test_sabotage_outcome_winsorization_off(monkeypatch):
    """Turn F2's look-ahead back on; the check must go red."""
    from app.evals import realized as rz
    assert ec._check_outcome_winsorization_off()["ok"] is True      # baseline green
    monkeypatch.setattr(rz, "WINSOR_REALIZED_ENABLED", True, raising=False)
    r = ec._check_outcome_winsorization_off()
    assert r["ok"] is False and "clipped" in r["detail"]


def test_sabotage_borrow_treatment_on(monkeypatch):
    from app.evals import qv_pod as qp
    assert ec._check_borrow_treatment_on()["ok"] is True
    monkeypatch.setattr(qp, "BORROW_EXCLUDE_HTB", False, raising=False)
    assert ec._check_borrow_treatment_on()["ok"] is False
    monkeypatch.setattr(qp, "BORROW_EXCLUDE_HTB", True, raising=False)
    monkeypatch.setattr(qp, "BORROW_MULTIPLIER", 0.0, raising=False)
    assert ec._check_borrow_treatment_on()["ok"] is False


def test_sabotage_qv_series_corrected(monkeypatch):
    """Point the pointer at a corrected series -> green; at a stale one -> red.

    Proves the check reads the pointer rather than asserting a constant.
    """
    from app.evals import qv_pod as qp
    monkeypatch.setattr(qp, "QV_SERIES_VERSION", "qv_factor:v5_f9f12", raising=False)
    monkeypatch.setattr(qp, "QV2_SERIES_VERSION", "qv_factor:v2_f9f12", raising=False)
    assert ec._check_qv_series_corrected()["ok"] is True            # can go green
    monkeypatch.setattr(qp, "QV2_SERIES_VERSION", "qv_factor:v2", raising=False)
    r = ec._check_qv_series_corrected()
    assert r["ok"] is False and "QV2_SERIES_VERSION" in r["stale"]
    monkeypatch.setattr(qp, "QV_SERIES_VERSION", "qv_factor:v1", raising=False)
    assert "QV_SERIES_VERSION" in ec._check_qv_series_corrected()["stale"]


def test_sabotage_la_view_derivation(monkeypatch):
    """Flip the handler on -> coherent; off -> incoherent. Both directions must move."""
    from app.engines import analyst_tools as at
    monkeypatch.setattr(at, "_reconcile_enabled", lambda: True)
    assert ec._check_la_view_derivation()["ok"] is True             # can go green
    monkeypatch.setattr(at, "_reconcile_enabled", lambda: False)
    r = ec._check_la_view_derivation()
    assert r["ok"] is False
    assert r["claim_asserted_in_prompt"] is True and r["handler_enabled"] is False


def test_sabotage_kernel_fingerprint_defaults(monkeypatch):
    """Make a channel default ON in its module while the env is unset.

    The fingerprint assumes OFF, so it would mislabel the kernel — the check must catch it.
    """
    from app.engines.expectations import expectations_inversion as xi
    assert ec._check_kernel_fingerprint_defaults()["ok"] is True    # baseline green
    monkeypatch.delenv("XE_INVERSION_BUYBACK_ENABLED", raising=False)
    monkeypatch.setattr(xi, "XE_INVERSION_BUYBACK_ENABLED", True, raising=False)
    r = ec._check_kernel_fingerprint_defaults()
    assert r["ok"] is False
    assert any(m["channel"] == "buyback" for m in r["mismatched"])


def test_every_check_has_a_sabotage_test():
    """Completeness: adding a check without a sabotage test fails here.

    The failure mode this whole module exists to fight is a guard nobody proved can fail.
    """
    import inspect
    src = inspect.getsource(__import__(__name__, fromlist=["x"]))
    missing = [name for name in ec.CHECKS if f"def test_sabotage_{name}(" not in src]
    assert not missing, f"checks without a sabotage test: {missing}"


def test_format_audit_renders_failures():
    out = ec.format_audit(ec.audit())
    assert "EFFECTIVE-CONFIG AUDIT" in out
    assert "FOUND :" in out          # at least one known incoherence is rendered
