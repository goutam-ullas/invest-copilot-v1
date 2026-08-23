# app/evals/effective_config.py
"""Does the RUNNING configuration support the claims the code makes about itself?

WHY THIS EXISTS — the dominant defect class in this repo, at 8+ independent instances:
an instrument that verifies INTENT rather than BEHAVIOUR. `_anchor_block_ci` reported the
iid SE while named a block bootstrap; `ff_alpha` was built to separate alpha from factor
premia and pointed only at momentum; `ftd_pod`'s mandatory tradability guard excluded
0.0000% of names; `cot_pod.LAG_DAYS` was defined and never applied.

The most expensive instance could not have been caught by reading code AT ALL. The Lead
Analyst system prompt states "the view is NOT an agent parameter — finalize_report derives
it server-side". That is true in the source. But the handler is gated on
`LA_RECONCILE_VERDICT`, which defaults OFF, so in the run that mattered the LLM-authored
view was accepted and treated as authoritative. The claim was true in the CODE and false in
the RUNNING CONFIGURATION. It cost a paid run to discover
(`program4-lead-analyst-cost-discovery-result-v1`), and the same shape has appeared as
`LEAD_ANALYST_MODEL` unset on Fly, `ASSUMPTIONS_RESEARCHER_ENABLED` unset, and the recorded
note that `config.py` is not the effective model default.

WHAT THIS DOES. Each entry pairs a CLAIM the codebase makes with the RUNTIME PREDICATE that
must hold for the claim to be true, and resolves the predicate by asking the CONSUMING
MODULE — never by re-reading `os.getenv`, because re-reading the environment is precisely
the check that missed the bug. Run it against any environment (dev, CI, or prod over
`fly ssh`) to get that environment's honest answer.

This module DECIDES NOTHING and CHANGES NOTHING. It reports.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

log = logging.getLogger(__name__)

SEV_CRITICAL = "critical"
SEV_WARN = "warn"

# Series versions built AFTER the 2026-07-31 restatement (F2 outcome-winsorization removed,
# F3 exit-side survivorship, F4 borrow, F9 per-instrument cost on sum|dw|, F12 anchor-price
# value denominators). Anything outside this set is a PRE-remediation series whose Sharpe and
# alpha are known to be inflated — see docs/forecasting/restatement-v2-2026-07-31.md.
CORRECTED_QV_SERIES = frozenset({
    "qv_factor:v1r2", "qv_factor:v1r3_b00", "qv_factor:v1r3_b05", "qv_factor:v1r3_b10",
    "qv_factor:v1r3_b20", "qv_factor:v1r4_ftd", "qv_factor:v5_f9f12",
    "qv_factor:v2r2", "qv_factor:v2_f9f12",
})

# Kernel channel -> the module-level constant that actually gates it, so the fingerprint's
# assumed default can be checked against the real one.
_KERNEL_CHANNEL_CONSTANTS = {
    "buyback": "XE_INVERSION_BUYBACK_ENABLED",
    "exit_multiple": "XE_INVERSION_EXIT_MULTIPLE_ENABLED",
    "quality_exit_premium": "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED",
    "quality_wacc": "XE_INVERSION_QUALITY_WACC_ENABLED",
    "margin_start_latest": "XE_INVERSION_MARGIN_START_LATEST",
    "growth_reinvestment": "XE_INVERSION_GROWTH_REINVESTMENT",
}


# --------------------------------------------------------------------------- checks
def _check_la_view_derivation() -> dict:
    """The LA system prompt asserts server-side view derivation. Is that handler ON?

    This is the check that would have caught the cost-discovery defect for free.
    """
    import inspect
    from ..engines import analyst_tools as at
    from ..engines import lead_analyst as la

    # Test the ASSEMBLED section, not the module source. Both variants now exist
    # as constants in that source, so a source-level string search would report the
    # claim asserted forever and fail whenever the flag is off — the check would
    # have become a permanent false alarm, which is worse than the hole it closes.
    claim_marker = "view is derived, not chosen"
    try:
        section = la._view_derivation_section()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"could not assemble the prompt section: {e}"}
    asserted = claim_marker in section
    enabled = bool(at._reconcile_enabled())
    return {
        "ok": (not asserted) or enabled,
        "claim_asserted_in_prompt": asserted,
        "handler_enabled": enabled,
        "detail": ("prompt tells the model its view is DERIVED server-side while "
                   "LA_RECONCILE_VERDICT is off — the model's own view is accepted and "
                   "treated as authoritative"
                   if (asserted and not enabled)
                   else ("coherent — prompt says the view is agent-chosen and the flag "
                         "is off" if not asserted and not enabled
                         else "coherent — prompt says derived and the flag is on")),
    }


def _check_kernel_fingerprint_defaults() -> dict:
    """`kernel_fingerprint()` assumes every channel defaults OFF (`os.getenv(env, "0")`).

    If a channel actually defaults ON in its module, the fingerprint mislabels the kernel
    that priced a cell, and post-fix cells become silently incomparable to pre-fix ones
    while both cite the same registration sha.
    """
    import os
    from . import arm_registry as ar
    try:
        from ..engines.expectations import expectations_inversion as xi
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"could not import expectations_inversion: {e}"}

    chans = (ar.PRE_REGISTRATION.get("signal_derivation") or {}).get("kernel_channels") or {}
    mismatched = []
    for ch, env in sorted(chans.items()):
        const = _KERNEL_CHANNEL_CONSTANTS.get(ch)
        if not const or not hasattr(xi, const):
            continue                      # no module-level constant to compare against
        fingerprint_says = os.getenv(env, "0").lower() in ("1", "true", "yes")
        actual = bool(getattr(xi, const))
        if fingerprint_says != actual:
            mismatched.append({"channel": ch, "env": env,
                               "fingerprint_says": fingerprint_says, "module_actual": actual})
    return {"ok": not mismatched, "mismatched": mismatched,
            "fingerprint": ar.kernel_fingerprint(),
            "detail": ("kernel_fingerprint mislabels these channels, so accrued cells "
                       "record the wrong kernel identity" if mismatched else "coherent")}


def _check_qv_series_corrected() -> dict:
    """Every constant that selects a QV return series must select a RESTATED one.

    The restatement wrote corrected series under NEW version ids rather than overwriting
    (correct write-once discipline) — which means a constant left pointing at the old id
    silently keeps consuming the defective series.
    """
    from . import qv_pod as qp
    # ONLY the analysis-series pointers belong here. QV_MODEL_VERSION / QV2_MODEL_VERSION are
    # write-once SEAL identities and are SUPPOSED to keep their historical names — repointing one
    # forks the forward track. Checking a seal identity against this set would be a category error
    # that pressures exactly the wrong fix.
    pointers = {
        "QV_SERIES_VERSION": getattr(qp, "QV_SERIES_VERSION", None),
        "QV2_SERIES_VERSION": getattr(qp, "QV2_SERIES_VERSION", None),
    }
    stale = {k: v for k, v in pointers.items() if v and v not in CORRECTED_QV_SERIES}
    return {"ok": not stale, "pointers": pointers, "stale": stale,
            "detail": ("these constants select PRE-remediation series whose Sharpe and "
                       "alpha are inflated (see restatement-v2-2026-07-31.md)"
                       if stale else "coherent")}


def _check_outcome_winsorization_off() -> dict:
    """F2: realized forward returns must not be clipped — that is a look-ahead."""
    from . import realized as rz
    enabled = bool(getattr(rz, "WINSOR_REALIZED_ENABLED", False))
    return {"ok": not enabled, "winsor_realized_enabled": enabled,
            "detail": ("outcome winsorization is ON — forward returns are being clipped at "
                       "percentiles unknowable at trade time, which inflates every Sharpe"
                       if enabled else "coherent")}


def _check_borrow_treatment_on() -> dict:
    """F4: the short leg must exclude hard-to-borrow names and carry a borrow charge."""
    from . import qv_pod as qp
    excl = bool(getattr(qp, "BORROW_EXCLUDE_HTB", False))
    mult = float(getattr(qp, "BORROW_MULTIPLIER", 0.0) or 0.0)
    ok = excl and mult > 0.0
    return {"ok": ok, "exclude_htb": excl, "borrow_multiplier": mult,
            "detail": ("the QV short leg is priced without borrow cost or without the "
                       "hard-to-borrow exclusion; its alpha is not implementable"
                       if not ok else "coherent")}


CHECKS: dict[str, tuple[Callable[[], dict], str, str]] = {
    "la_view_derivation": (
        _check_la_view_derivation, SEV_CRITICAL,
        "LA prompt asserts server-side view derivation => LA_RECONCILE_VERDICT must be on"),
    "kernel_fingerprint_defaults": (
        _check_kernel_fingerprint_defaults, SEV_CRITICAL,
        "kernel_fingerprint's assumed OFF default must match each channel's real default"),
    "qv_series_corrected": (
        _check_qv_series_corrected, SEV_CRITICAL,
        "QV series pointers must select post-restatement series"),
    "outcome_winsorization_off": (
        _check_outcome_winsorization_off, SEV_CRITICAL,
        "F2: realized forward returns must not be winsorized"),
    "borrow_treatment_on": (
        _check_borrow_treatment_on, SEV_WARN,
        "F4: short leg must carry HTB exclusion and a borrow charge"),
}


def audit(*, only: list[str] | None = None) -> dict[str, Any]:
    """Resolve every coherence check against the RUNNING configuration. Never raises."""
    results: dict[str, Any] = {}
    for name, (fn, sev, claim) in CHECKS.items():
        if only and name not in only:
            continue
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            log.warning("effective_config check %s failed: %s", name, e)
            r = {"ok": False, "detail": f"check raised: {str(e)[:160]}"}
        r["severity"] = sev
        r["claim"] = claim
        results[name] = r
    incoherent = [k for k, v in results.items() if not v.get("ok")]
    critical = [k for k in incoherent if results[k].get("severity") == SEV_CRITICAL]
    return {"checks": results, "n_checks": len(results),
            "incoherent": incoherent, "critical_incoherent": critical,
            "ok": not incoherent}


def format_audit(a: dict) -> str:
    L = [f"EFFECTIVE-CONFIG AUDIT — {a['n_checks']} checks, "
         f"{len(a['incoherent'])} incoherent ({len(a['critical_incoherent'])} critical)"]
    for name, r in a.get("checks", {}).items():
        mark = "OK  " if r.get("ok") else ("FAIL" if r.get("severity") == SEV_CRITICAL else "WARN")
        L.append(f"  [{mark}] {name}")
        L.append(f"         claim : {r.get('claim')}")
        if not r.get("ok"):
            L.append(f"         FOUND : {r.get('detail')}")
    return "\n".join(L)
