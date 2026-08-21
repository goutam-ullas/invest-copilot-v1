"""The saved af cohort must carry the RAW LLM drivers, not only the derived signals.

WHY. Every `sig_*` is `assumption_signals(ja, kernel)` -- a JOINT product of the LLM packet
and the kernel that repriced it. Persisting only the output welds each signal to one kernel
version, so a later kernel change cannot be tested against the LLM layer: recomputing needs
`ja`, and `ja` was dropped one line after it was created.

That is not hypothetical. It made B.4.1's gate (a) unevaluable on the frozen cohorts, and
regenerating the packets is inadmissible -- re-running an LLM over 2024-25 anchors reintroduces
the cutoff lookahead this program measured rather than assumed.

These tests pin the contract so it cannot silently regress again.
"""
from __future__ import annotations

import inspect

from app.evals import assumption_formation as af

# Exactly the fields `assumption_signals` consumes: the three growth scenarios, the terminal
# margin, and the three probabilities read via `_clip_probs`.
REQUIRED = ("af_g_base", "af_g_bull", "af_g_bear", "af_terminal_margin",
            "af_p_bull", "af_p_base", "af_p_bear")


def _keep_tuple() -> tuple[str, ...]:
    """The `keep` tuple as literally written in the persistence path."""
    src = inspect.getsource(af)
    i = src.index("keep = (")
    j = src.index(")", i)
    return tuple(t.strip().strip('"\'') for t in src[i + len("keep = ("):j].split(",")
                 if t.strip())


def test_keep_tuple_persists_every_driver_assumption_signals_consumes():
    keep = _keep_tuple()
    missing = [f for f in REQUIRED if f not in keep]
    assert not missing, (
        f"saved cohort would not be kernel-re-derivable; missing {missing}. "
        "Without these, a kernel change silently invalidates every stored LLM signal.")


def test_derived_signals_are_still_persisted():
    """The fix is ADDITIVE -- it must not drop what was already saved."""
    keep = _keep_tuple()
    for f in ("sym", "anchor", "realized", "val", "qual",
              "sig_base", "sig_ev_div", "sig_rand", "_has_af", "_has_base"):
        assert f in keep, f"regression: {f} no longer persisted"


def test_required_fields_match_what_assumption_signals_actually_reads():
    """Guards drift the other way: if the consumer starts reading a NEW driver, this fails.

    Rather than trusting the list above, read the consumer's source and check every `j.get(...)`
    key it touches has a persisted counterpart.
    """
    src = inspect.getsource(af.assumption_signals) + inspect.getsource(af._clip_probs)
    read = set()
    for marker in ('j.get("', "j.get('"):
        start = 0
        while True:
            i = src.find(marker, start)
            if i < 0:
                break
            q = marker[-1]
            end = src.index(q, i + len(marker))
            read.add(src[i + len(marker):end])
            start = end
    persisted = {f[len("af_"):] for f in REQUIRED}
    unpersisted = read - persisted
    assert not unpersisted, (
        f"assumption_signals reads {sorted(unpersisted)} but the cohort does not persist them; "
        "add them to REQUIRED and to the keep tuple or the cohort stops being re-derivable")


def test_sabotage_missing_driver_is_detected():
    """The check must FAIL when a driver is absent -- a guard that cannot fail is not evidence."""
    keep_without = tuple(f for f in _keep_tuple() if f != "af_g_base")
    missing = [f for f in REQUIRED if f not in keep_without]
    assert missing == ["af_g_base"]
