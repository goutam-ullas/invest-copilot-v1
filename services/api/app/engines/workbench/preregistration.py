"""Pre-registration: fix the hypothesis before the result exists.

The order of operations is the whole point. A study is declared and sealed, and
only then may it be run. Nothing in the seal path touches price data, so there
is no way to peek, adjust, and register the version that already looked good —
which is the ordinary way backtests come to be believed.

The second job here is counting. A study belongs to a *family*: the underlying
question, derived from the instruments involved rather than from the exact
weights, so that nudging 60/40 to 62/38 stays the same question instead of
resetting the count. The family's variant count drives the Holm bar in
:mod:`multiplicity`, and it is derived from what has actually been registered
rather than from anything the caller supplies.
"""

from __future__ import annotations

import hashlib
import json
import logging

from sqlalchemy import text

from ...db import get_engine
from . import multiplicity

log = logging.getLogger(__name__)

ENGINE_VERSION = "workbench_prereg:v1"


def family_key(weights: dict[str, float], rebalance_every_days: int) -> str:
    """Identify the *question*, not the exact parameterisation.

    Deliberately coarse. Two allocations over the same instruments are versions
    of one idea, and if a small weight change minted a fresh family the variant
    counter — and therefore the entire multiplicity correction — could be reset
    at will. Rebalancing cadence is bucketed for the same reason.
    """
    instruments = ",".join(sorted(s.upper() for s in weights))
    if rebalance_every_days <= 0:
        cadence = "never"
    elif rebalance_every_days <= 31:
        cadence = "monthly_or_faster"
    elif rebalance_every_days <= 126:
        cadence = "quarterly"
    else:
        cadence = "annual_or_slower"
    return f"{instruments}|{cadence}"


def study_hash(session_key: str, hypothesis: dict, success_criterion: str) -> str:
    payload = json.dumps(
        {"session": session_key, "hypothesis": hypothesis, "criterion": success_criterion},
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def count_family_variants(session_key: str, family: str) -> int:
    """How many studies this session has already registered in this family."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT COUNT(*) FROM workbench_study "
                    "WHERE session_key = :s AND family_key = :f"
                ),
                {"s": session_key, "f": family},
            ).fetchone()
        return int(row[0]) if row else 0
    except Exception as exc:
        log.warning("count_family_variants failed: %s", exc)
        # Fail toward caution: an unknown count must not be read as "first try".
        return multiplicity.EXHAUSTION_LIMIT


def preregister(
    session_key: str,
    weights: dict[str, float],
    rebalance_every_days: int,
    success_criterion: str,
) -> dict:
    """Seal a study. Always returns ``{"ok": bool, ...}``; never raises.

    Returns the variant index and the bar it will have to clear, *before* any
    result is computed — so the user learns the cost of their search at the
    moment they commit to it rather than after seeing whether it worked.
    """
    try:
        if not session_key or not session_key.strip():
            return {"ok": False, "error": "session_key_required"}
        if not weights:
            return {"ok": False, "error": "no_weights"}
        if not (success_criterion or "").strip():
            # A study with no stated success condition can be declared a success
            # afterwards whatever happens, which is the failure mode this whole
            # module exists to prevent.
            return {"ok": False, "error": "success_criterion_required"}

        family = family_key(weights, rebalance_every_days)
        already = count_family_variants(session_key, family)
        variant_index = already + 1

        hypothesis = {
            "weights": {s.upper(): round(float(w), 6) for s, w in weights.items()},
            "rebalance_every_days": int(rebalance_every_days),
        }
        digest = study_hash(session_key, hypothesis, success_criterion)

        eng = get_engine()
        with eng.connect() as conn:
            existing = conn.execute(
                text("SELECT id, variant_index FROM workbench_study WHERE study_hash = :h"),
                {"h": digest},
            ).fetchone()
            if existing:
                # Re-registering the identical study is not a new variant.
                study_id, variant_index = int(existing[0]), int(existing[1])
            else:
                conn.execute(
                    text(
                        """
                        INSERT INTO workbench_study
                            (study_hash, session_key, family_key, variant_index,
                             hypothesis_json, success_criterion)
                        VALUES (:h, :s, :f, :v, :hyp, :crit)
                        """
                    ),
                    {
                        "h": digest,
                        "s": session_key,
                        "f": family,
                        "v": variant_index,
                        "hyp": json.dumps(hypothesis, sort_keys=True),
                        "crit": success_criterion.strip(),
                    },
                )
                conn.commit()
                row = conn.execute(
                    text("SELECT id FROM workbench_study WHERE study_hash = :h"), {"h": digest}
                ).fetchone()
                study_id = int(row[0]) if row else 0

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "study_id": study_id,
            "study_hash": digest,
            "family_key": family,
            "variant_index": variant_index,
            "adjusted_threshold": round(multiplicity.holm_threshold(variant_index), 6),
            "exhausted": multiplicity.is_exhausted(variant_index),
            "explanation": multiplicity.describe_penalty(variant_index),
        }
    except Exception as exc:
        log.exception("preregister failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def record_run(study_id: int, result: dict) -> dict:
    """Append a run to a study's permanent record. Never raises.

    Append-only on purpose: a study tried four times says so, and the count is
    what a later reader needs in order to discount the fourth result correctly.
    """
    try:
        gate = result.get("gate", {})
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO workbench_run
                        (study_id, engine_version, in_sample_json, out_of_sample_json,
                         nominal_p, adjusted_threshold, passed, variants_at_run)
                    VALUES (:sid, :ver, :ins, :outs, :p, :thr, :passed, :variants)
                    """
                ),
                {
                    "sid": int(study_id),
                    "ver": result.get("engine_version", ENGINE_VERSION),
                    "ins": json.dumps(result.get("in_sample", {})),
                    "outs": json.dumps(result.get("out_of_sample", {})),
                    "p": gate.get("nominal_p"),
                    "thr": gate.get("adjusted_threshold"),
                    "passed": bool(gate.get("passed")),
                    "variants": int(gate.get("variant_index", 1)),
                },
            )
            conn.commit()
        return {"ok": True}
    except Exception as exc:
        log.warning("record_run failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def family_history(session_key: str, family: str) -> list[dict]:
    """Every study in a family and how each fared. Returns [] on failure.

    Surfaced next to a new result so the current attempt is read in the context
    of the search that produced it.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT s.variant_index, s.success_criterion,
                           r.nominal_p, r.adjusted_threshold, r.passed
                    FROM workbench_study s
                    LEFT JOIN workbench_run r ON r.study_id = s.id
                    WHERE s.session_key = :s AND s.family_key = :f
                    ORDER BY s.variant_index ASC
                    """
                ),
                {"s": session_key, "f": family},
            ).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as exc:
        log.warning("family_history failed: %s", exc)
        return []
