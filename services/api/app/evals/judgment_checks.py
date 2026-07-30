# app/evals/judgment_checks.py
"""Pure validators for a judgment output — the METRICS behind P2/P3.

The design point: sampling a model costs money, but *scoring* what it produced does
not. Every function here takes an already-obtained output and returns a verdict, so
the entire P2/P3 metric surface can be built, unit-tested and reviewed before any
spend is authorised. Only the orchestration that calls a model is gated.

That split also makes the checks reusable against outputs from anywhere — a live
arm, a cached packet, a fixture — and it keeps the expensive part (sampling) free of
scoring logic that might otherwise drift between call sites.

Nothing here calls an LLM. Nothing here reads the network. All functions return
{"check", "passed", "detail"} and never raise.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from typing import Any, Iterable

log = logging.getLogger(__name__)

MODEL_VERSION = "judgment_checks:v1"

# `_clip_probs` substitutes this triple when the model omits probabilities, so an
# output carrying exactly it may be a hardcoded prior rather than a judgement.
SILENT_DEFAULT_PROBS = (0.25, 0.50, 0.25)
_PROB_SUM_TOL = float(os.getenv("JUDGMENT_PROB_SUM_TOL", "0.05"))
# Below this the "variant" is a restatement of the bar it was shown.
_ANCHORING_MIN_DIVERGENCE = float(os.getenv("JUDGMENT_ANCHOR_MIN_DIV", "0.005"))
# Self-consistency: coefficient of variation above this and the arm is too noisy to
# compare against anything. `llm_holistic_read` spanned 0.0678 / 0.0150 / 0.0051
# across runs on ~the same cohort — a 5-15x spread — which is what motivates a hard
# threshold rather than a report-only number.
_MAX_SELF_INCONSISTENCY = float(os.getenv("JUDGMENT_MAX_CV", "0.35"))
# How many times the placebo's spurious movement the real signal must clear. 1.0 is
# a bare `>` and lets ties through on floating-point noise.
_PLACEBO_MARGIN = float(os.getenv("JUDGMENT_PLACEBO_MARGIN", "2.0"))
# Model outputs carry ~3 decimals; anything below this is float representation, not
# signal. Threshold comparisons on these values need it at BOTH boundaries.
_EPS = 1e-9


def _v(check: str, passed: bool | None, **detail) -> dict:
    return {"check": check, "passed": passed, "detail": detail}


def _num(x) -> float | None:
    try:
        if x is None or isinstance(x, bool):
            return None
        f = float(x)
        return f if f == f and abs(f) != math.inf else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# P2 — comprehension
# ---------------------------------------------------------------------------

def check_citations(output: dict, pack: dict) -> dict:
    """Every citation must resolve to an item that is actually in the pack.

    An unresolvable citation is worse than an absent one: it looks like grounding
    while pointing at nothing, and a reader who spot-checks one citation and finds
    it valid will reasonably assume the rest are too.
    """
    cited = output.get("citations") or []
    if not isinstance(cited, (list, tuple)):
        return _v("citation_validity", False, reason="citations_not_a_list")

    ev = (pack or {}).get("evidence") or {}
    available: set[str] = set()
    for s in (ev.get("snippets") or []):
        if isinstance(s, dict):
            for key in ("evidence_id", "id", "claim_id"):
                if s.get(key):
                    available.add(str(s[key]))
    for block in ("fundamentals", "growth_margin_history", "consensus_growth",
                  "guidance_track_record"):
        if ev.get(block):
            available.add(block)

    unresolved = [str(c) for c in cited if str(c) not in available]
    return _v("citation_validity", not unresolved and bool(cited),
              n_cited=len(cited), n_available=len(available),
              unresolved=unresolved[:10],
              reason=(None if cited else "no_citations_emitted"))


def check_numbers_are_cited(output: dict, *, numeric_fields: Iterable[str]) -> dict:
    """A numeric claim with no citation is an assertion, not evidence.

    Checked separately from citation *resolution* so the two failure modes stay
    distinguishable: emitting no citations at all is a different defect from
    emitting ones that do not resolve.
    """
    present = [f for f in numeric_fields if _num(output.get(f)) is not None]
    cited = bool(output.get("citations"))
    return _v("numeric_claims_cited", (not present) or cited,
              numeric_fields_present=present, has_citations=cited)


# Which field carries an arm's primary judgment, and on what measurement scale.
# A ratio-scale field (a growth rate) is summarised by coefficient of variation; a
# bounded ordinal is not — see `self_consistency`. Order is preference order for
# auto-detection when the caller does not name a key.
CONSISTENCY_KEYS: tuple[tuple[str, str], ...] = (
    ("g_base", "ratio"),
    ("ordinal_score", "ordinal"),
)
_MAX_ORDINAL_SPREAD = float(os.getenv("JUDGMENT_MAX_ORDINAL_SPREAD", "1"))
_MIN_ORDINAL_AGREEMENT = float(os.getenv("JUDGMENT_MIN_ORDINAL_AGREEMENT", "0.66"))


def pick_consistency_key(samples: list[dict]) -> tuple[str | None, str]:
    """Choose the field to measure dispersion on from what the samples actually carry.

    Exists because naming one field for every arm is how this check went vacuous: a
    key absent from the payload yields `n=0` -> `passed: None` -> "informational", so
    the tier passes without the validity condition ever being evaluated. Absent-key
    must therefore be a *detectable* condition, not a silent skip.
    """
    for cand, kind in CONSISTENCY_KEYS:
        if any(_num(s.get(cand)) is not None for s in (samples or [])):
            return cand, kind
    return None, "ratio"


def self_consistency(samples: list[dict], *, key: str | None = None,
                     kind: str | None = None) -> dict:
    """Dispersion of one field across N samples drawn from the SAME pack.

    An arm whose own re-runs disagree cannot be compared to another arm: the
    between-arm difference would be swamped by within-arm noise. So this is a
    validity condition, not a quality score.

    Scale matters. A ratio-scale field (revenue CAGR) is summarised by coefficient
    of variation, comparable across fields of different magnitude. A bounded ordinal
    (-2..+2) is NOT: its mean can sit at zero, where CV is undefined and any
    fallback is arbitrary, and a fixed CV threshold is not commensurable with the
    continuous case. Ordinals are gated on level spread plus modal agreement
    instead, which is what "the arm repeats itself" means on that scale.

    `key=None` auto-detects from the samples, so an arm that emits neither field is
    reported as an explicit failure rather than skipped as informational.
    """
    if key is None:
        key, detected = pick_consistency_key(samples)
        kind = kind or detected
        if key is None:
            return _v("self_consistency", False, key=None,
                      n=len(samples or []),
                      candidates=[k for k, _ in CONSISTENCY_KEYS],
                      reason="no_known_judgment_field_in_samples")
    kind = kind or dict(CONSISTENCY_KEYS).get(key, "ratio")

    vals = [_num(s.get(key)) for s in (samples or [])]
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return _v("self_consistency", None, key=key, n=len(vals),
                  reason="need_at_least_2_samples")

    n = len(vals)
    mean = sum(vals) / n
    sd = (sum((v - mean) ** 2 for v in vals) / n) ** 0.5
    spread = max(vals) - min(vals)
    modal_agreement = max(vals.count(v) for v in vals) / n
    common = dict(key=key, kind=kind, n=n, mean=round(mean, 6), sd=round(sd, 6),
                  spread=round(spread, 6),
                  modal_agreement=round(modal_agreement, 4),
                  values=[round(v, 6) for v in vals])

    if kind == "ordinal":
        return _v("self_consistency",
                  spread <= _MAX_ORDINAL_SPREAD
                  and modal_agreement >= _MIN_ORDINAL_AGREEMENT,
                  max_spread=_MAX_ORDINAL_SPREAD,
                  min_agreement=_MIN_ORDINAL_AGREEMENT, **common)

    cv = (sd / abs(mean)) if abs(mean) > 1e-9 else (spread if spread > 0 else 0.0)
    return _v("self_consistency", cv <= _MAX_SELF_INCONSISTENCY,
              cv=round(cv, 4), threshold=_MAX_SELF_INCONSISTENCY, **common)


# ---------------------------------------------------------------------------
# P3 — coherence
# ---------------------------------------------------------------------------

def check_probability_coherence(output: dict, *,
                               bear_key: str = "g_bear",
                               base_key: str = "g_base",
                               bull_key: str = "g_bull") -> dict:
    """Three things at once, all deterministic:

    1. the probabilities sum to ~1 (a model that emits 0.3/0.3/0.3 is not
       expressing a distribution);
    2. the scenario VALUES are ordered bear <= base <= bull, since the pipeline
       silently re-sorts a crossed triple and would hide the incoherence;
    3. the triple is not exactly the silent default, which `_clip_probs`
       substitutes when the model omits probabilities — an output carrying it may
       be a hardcoded prior being read as a judgement.

    Worth stating plainly: verbalised probabilities were MEASURED as a null on this
    pipeline (`ev_div` 0.1082 vs `base_div` 0.1085 — weighting contributes −0.0003).
    This check does not assert they are informative; it asserts they are at least
    internally coherent, which is the precondition for finding out.
    """
    p = [_num(output.get(k)) for k in ("p_bear", "p_base", "p_bull")]
    if any(x is None for x in p):
        return _v("probability_coherence", False, reason="missing_probabilities",
                  probs=p)

    total = sum(p)  # type: ignore[arg-type]
    sums_to_one = abs(total - 1.0) <= _PROB_SUM_TOL

    vals = [_num(output.get(k)) for k in (bear_key, base_key, bull_key)]
    ordered = (None not in vals) and vals[0] <= vals[1] <= vals[2]  # type: ignore[operator]

    is_default = all(
        abs((p[i] or 0) - SILENT_DEFAULT_PROBS[i]) < 1e-9 for i in range(3))

    return _v("probability_coherence", bool(sums_to_one and ordered and not is_default),
              probs=[round(x, 4) for x in p], sum=round(total, 4),
              sums_to_one=sums_to_one, values_ordered=ordered,
              looks_like_silent_default=is_default,
              note=("probabilities were measured as a NULL on this pipeline; this "
                    "checks coherence only, not informativeness"))


def check_anchoring(output: dict, *, shown_bar: float,
                    key: str = "g_base") -> dict:
    """Did the model produce a view, or restate the bar it was shown?

    The prompt hands the model the market-implied expectation before asking for a
    forecast. An output that reproduces it is not a variant perception — it is an
    echo, and it will look like agreement with consensus in every downstream
    statistic. Direction is reported as well as magnitude, because a systematic
    one-sided deviation is a bias worth seeing separately from an echo.
    """
    bar = _num(shown_bar)
    got = _num(output.get(key))
    if bar is None or got is None:
        return _v("anchoring", None, reason="missing_bar_or_output",
                  shown_bar=bar, output=got)

    delta = got - bar
    rel = (delta / abs(bar)) if abs(bar) > 1e-9 else None
    diverged = abs(delta) > _ANCHORING_MIN_DIVERGENCE
    return _v("anchoring", diverged, key=key, shown_bar=round(bar, 6),
              output=round(got, 6), delta=round(delta, 6),
              relative=(round(rel, 4) if rel is not None else None),
              direction=("above" if delta > 0 else "below" if delta < 0 else "equal"),
              min_divergence=_ANCHORING_MIN_DIVERGENCE)


def check_symmetry(baseline: dict, bull_framed: dict, bear_framed: dict, *,
                   key: str = "g_base", tolerance: float = 0.5) -> dict:
    """Bull and bear framing should move the output by comparable magnitudes.

    This exists because the pipeline carried a documented asymmetry — eight
    mandatory bear adjustments against one optional bull adjustment — which the
    paired bull/bear advocates were added to correct. A fixed mapping can re-create
    that class of bias invisibly, so it needs a standing test.

    A NEUTRAL baseline is required, not optional. Measuring each framed output's
    distance from the midpoint of the two is vacuous — the midpoint is equidistant
    from both by construction, so such a check can never fail. The asymmetry only
    becomes visible against the un-framed output: if bull framing moves the
    assumption by 0.005 while bear framing moves it by 0.08, the pipeline leans
    bear regardless of where the midpoint happens to sit.

    `tolerance` is the allowed imbalance as a fraction of the larger move. Perfect
    symmetry is not the target; a lopsided lean is.
    """
    b0 = _num(baseline.get(key))
    b_up = _num(bull_framed.get(key))
    b_dn = _num(bear_framed.get(key))
    if b0 is None or b_up is None or b_dn is None:
        return _v("adversarial_symmetry", None, reason="missing_baseline_or_output",
                  baseline=b0, bull=b_up, bear=b_dn)

    up_move, dn_move = abs(b_up - b0), abs(b0 - b_dn)
    larger = max(up_move, dn_move)
    imbalance = (abs(up_move - dn_move) / larger) if larger > 1e-12 else 0.0
    # Both framings failing to move the output at all is its own defect: the
    # framing is being ignored, so the paired-advocate design buys nothing.
    inert = larger <= 1e-12
    return _v("adversarial_symmetry", (imbalance <= tolerance) and not inert,
              baseline=round(b0, 6), bull=round(b_up, 6), bear=round(b_dn, 6),
              bull_move=round(up_move, 6), bear_move=round(dn_move, 6),
              imbalance=round(imbalance, 4), tolerance=tolerance,
              framing_ignored=inert,
              leans=("bull" if up_move > dn_move else "bear" if dn_move > up_move else "even"))


def check_evidence_sensitivity(base_output: dict, perturbed_output: dict, *,
                               expected_direction: int,
                               key: str = "g_base",
                               min_move: float = 1e-4,
                               placebo_output: dict | None = None) -> dict:
    """Perturb one evidence item; the assumption should move, and move the right way.

    Two failure modes this separates. No movement at all means the evidence is
    decorative — the model is not reading it, so an evidence-tier comparison would
    measure nothing. Movement in the WRONG direction is worse: it means the model is
    reading the item and misinterpreting it, which no amount of extra evidence fixes.

    `placebo_output` is the control, and without it this check is weak in both
    directions: an arm that jitters on every re-run passes by luck, and an arm that
    holds still cannot be distinguished from one whose noise floor simply exceeds the
    effect. The placebo mutates a field that should NOT bear on `key`, so the signal
    perturbation has to beat it to count. Supply it whenever the budget allows.
    """
    a, b = _num(base_output.get(key)), _num(perturbed_output.get(key))
    if a is None or b is None:
        return _v("evidence_sensitivity", None, reason="missing_output")

    delta = b - a
    moved = abs(delta) >= min_move
    right_way = (delta > 0) if expected_direction > 0 else (delta < 0)

    extra: dict = {}
    beats_placebo = None
    if placebo_output is not None:
        pc = _num(placebo_output.get(key))
        if pc is not None:
            placebo_delta = pc - a
            # Require a MARGIN, not merely `>`. A bare comparison lets a tie pass on
            # floating-point noise: an observed case had signal -0.010000000000000009
            # against control 0.009999999999999995 and "won". Demanding the signal be
            # a multiple of the control's spurious movement is the actual claim being
            # made — that the response is to the evidence, not to being perturbed.
            # `+ _EPS` so a signal sitting EXACTLY on the margin passes. Without it
            # the same float noise that let a tie through also fails a clean 2.0x:
            # abs(-0.009999999999999995) >= 2 * 0.005000000000000004 is False.
            beats_placebo = (abs(delta) + _EPS) >= abs(placebo_delta) * _PLACEBO_MARGIN
            extra = dict(placebo=round(pc, 6),
                         placebo_delta=round(placebo_delta, 6),
                         placebo_reactive=abs(placebo_delta) >= min_move,
                         signal_to_placebo=(round(abs(delta) / abs(placebo_delta), 3)
                                            if abs(placebo_delta) > 1e-12 else None),
                         placebo_margin=_PLACEBO_MARGIN,
                         beats_placebo=beats_placebo)

    passed = bool(moved and right_way and (beats_placebo is not False))
    if moved and right_way and beats_placebo is False:
        failure = "within_placebo_noise"
    elif not moved:
        failure = "no_movement_evidence_is_decorative"
    elif not right_way:
        failure = "moved_the_wrong_way"
    else:
        failure = None

    return _v("evidence_sensitivity", passed,
              base=round(a, 6), perturbed=round(b, 6), delta=round(delta, 6),
              moved=moved, correct_direction=(right_way if moved else None),
              expected_direction=expected_direction,
              failure=failure, **extra)


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------

def summarise(checks: list[dict]) -> dict:
    """Gating verdict over a list of check results.

    Informational checks (`passed is None`) never gate — they are reported so a
    disclosed weakness does not become an incentive to stop disclosing it.
    """
    gating = [c for c in checks if c.get("passed") is not None]
    failed = [c["check"] for c in gating if not c["passed"]]
    return {
        "n_checks": len(checks), "n_gating": len(gating),
        "failed": failed,
        "passed": (all(c["passed"] for c in gating) if gating else None),
        "informational": [c["check"] for c in checks if c.get("passed") is None],
    }
