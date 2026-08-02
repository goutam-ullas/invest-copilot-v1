# app/evals/mvo.py
"""Mean-variance construction against the PIT factor risk model — the transfer-coefficient lever.

WHAT THIS REPLACES. `qv_pod` builds its book from a within-sector TERCILE SORT: a name at z=+3.0 and
a name at z=+0.9 get the SAME weight and the middle third gets ZERO. Measured over 18 anchors, that
construction transfers **TC = 0.361** of the forecast into positions
(`scripts/measure_transfer_coefficient.py`). Since `IR = IC x sqrt(BR) x TC`, everything the sort
discards is IR given away for nothing — no new signal, no new data, no new pod.

WHAT IT SOLVES.

    max_w   w'alpha - lambda w'Sigma w      s.t.  net 0, gross 1, |w_i| <= name_cap     (L/S)
                                                  sum 1, w >= 0, name_cap, sector_cap   (long-only)

**Solved in closed form, not by iteration.** The unconstrained optimum is `w ∝ Sigma^-1 alpha`, and
under a GROSS-1 constraint that direction does not depend on lambda at all — lambda only sets a
scale the gross constraint then overwrites. The first version of this module missed that and
bisected lambda against a volatility target, which is asking a knob that cannot move the answer to
hit a number: it diverged (0.039 -> 0.230 vol while trying to REDUCE risk), and its own guards
passed anyway because the synthetic book never made the target binding.

`Sigma^-1 alpha` is obtained by Woodbury, so the N x N matrix is still never formed:

    Sigma^-1 = D^-1 - D^-1 B (I + F B'D^-1 B)^-1 F B' D^-1        O(NK^2 + K^3)

written in the form that avoids `F^-1` — F is PSD-CLIPPED by the risk model and may legitimately be
singular, so anything requiring its inverse is a latent crash.

RISK_WEIGHT IS THE REAL DIAL. Since lambda is inert here, the meaningful control is how far to lean
on the covariance estimate at all: `Sigma_theta = theta*Sigma + (1-theta)*mean(d)*I`. theta=0 gives
`w ∝ alpha` (TC ~1, risk-blind); theta=1 gives full MVO. Estimation error in Sigma is real, so the
honest thing is to report TC and vol ACROSS theta rather than assert a single setting.

VOL IS NOT TARGETED, IT IS REPORTED. Two gross-1 books simply have the volatilities they have.
Comparing them at equal risk is done by scaling the RETURN SERIES afterwards (`vol_ann` is returned
for exactly that), which is honest arithmetic — not by pretending a knob exists that equalises them.

The projection is the EXISTING water-fill from `book_construction`, so the MVO book satisfies exactly
the same invariants as the heuristic one. `_waterfill_np` is a vectorised restatement of
`book_construction._waterfill`, guarded for equivalence in `tests/test_mvo.py` — two constructions
that silently disagree about their own constraint set would make the TC comparison meaningless.

THE UNIVERSE MUST BE THE INTERSECTION. The risk model drops names without enough PIT history
(81-223 per anchor). Scoring on the full universe and pricing risk on the subset silently deletes
those weights and hands a dollar-neutral-by-arithmetic book a net market bet of +0.16 to +0.55. This
module intersects first, then re-neutralises, and reports what it dropped.
"""
from __future__ import annotations

import logging
import os

import numpy as np

from .book_construction import CAP_ITERS, NAME_CAP, SECTOR_CAP, _TOL, _waterfill

log = logging.getLogger(__name__)

MVO_RISK_WEIGHT = float(os.getenv("MVO_RISK_WEIGHT", "1.0"))   # theta: 0 = risk-blind, 1 = full MVO
MVO_NEUTRAL_ITERS = int(os.getenv("MVO_NEUTRAL_ITERS", "6"))   # sector-demean <-> project passes
TRADING_DAYS = 252.0


# --------------------------------------------------------------------------------------------------
# vectorised projection (equivalent to book_construction._waterfill, guarded in tests)
# --------------------------------------------------------------------------------------------------

def _waterfill_np(strength: np.ndarray, total: float, cap: float) -> np.ndarray:
    """w_i = min(cap, lambda * strength_i) with sum(w) = total, over strength > 0.

    Solved by bisection on lambda rather than by enumerating which names bind. sum(min(cap, l*s)) is
    monotone non-decreasing in l, so bisection is exact to machine precision and cannot pick the
    wrong active set — the failure mode a hand-rolled combinatorial version invites."""
    out = np.zeros_like(strength, dtype=float)
    pos = strength > 0
    n = int(pos.sum())
    if n == 0:
        return out
    s = strength[pos].astype(float)
    if cap * n <= total + _TOL:                    # cap too tight to matter -> equal weight
        out[pos] = total / n
        return out
    lo, hi = 0.0, (total / s.max()) if s.max() > 0 else 1.0
    while np.minimum(cap, hi * s).sum() < total:   # grow until the target is bracketed
        hi *= 2.0
        if hi > 1e18:
            break
    for _ in range(CAP_ITERS):
        mid = 0.5 * (lo + hi)
        if np.minimum(cap, mid * s).sum() < total:
            lo = mid
        else:
            hi = mid
    out[pos] = np.minimum(cap, 0.5 * (lo + hi) * s)
    return out


def _project_ls_np(w: np.ndarray, name_cap: float) -> np.ndarray:
    """Project signed weights onto net 0, gross 1, |w_i| <= cap. Sign-split, water-fill each side to
    0.5 — the same operator as `book_construction._project_ls`."""
    out = _waterfill_np(np.where(w > 0, w, 0.0), 0.5, name_cap)
    out -= _waterfill_np(np.where(w < 0, -w, 0.0), 0.5, name_cap)
    return out


def _project_lo_np(w: np.ndarray, sec_idx: np.ndarray, n_sec: int,
                   name_cap: float, sector_cap: float) -> np.ndarray:
    """Project onto sum 1, w >= 0, name cap, sector cap. Water-fill names, then iteratively water-fill
    the sector totals and re-apply the name cap — mirrors `book_construction._project_lo`."""
    pos = np.maximum(w, 0.0)
    if pos.sum() <= 0:
        pos = np.ones_like(w)
    out = _waterfill_np(pos, 1.0, name_cap)
    if sector_cap and sector_cap < 1.0 and n_sec > 0:
        for _ in range(CAP_ITERS):
            tot = np.bincount(sec_idx, weights=out, minlength=n_sec)
            if not (tot > sector_cap + 1e-12).any():
                break
            sw = _waterfill_np(tot, 1.0, sector_cap)
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(tot > 0, sw / np.where(tot > 0, tot, 1.0), 0.0)
            out = _waterfill_np(out * ratio[sec_idx], 1.0, name_cap)
    return out


# --------------------------------------------------------------------------------------------------
# the optimiser
# --------------------------------------------------------------------------------------------------

def _sigma_inv_alpha(a: np.ndarray, B: np.ndarray, F: np.ndarray, d: np.ndarray,
                     theta: float) -> np.ndarray:
    """Sigma_theta^-1 @ a by Woodbury, where Sigma_theta = theta*(B F B' + D) + (1-theta)*mean(d)*I.

    Written as `(I + F B'D^-1 B)^-1 F` rather than `(F^-1 + B'D^-1 B)^-1` so F is never inverted: the
    risk model PSD-clips F, so a zero eigenvalue is a legitimate output and F^-1 is a latent crash.
    O(NK^2 + K^3) — the N x N matrix is never formed."""
    theta = min(1.0, max(0.0, float(theta)))
    d_eff = theta * d + (1.0 - theta) * float(np.mean(d))
    F_eff = theta * F
    dinv = 1.0 / np.maximum(d_eff, 1e-18)
    Bd = dinv[:, None] * B                                   # N x K
    K = F.shape[0]
    inner = np.eye(K) + F_eff @ (B.T @ Bd)                   # K x K
    x = dinv * a
    try:
        X = np.linalg.solve(inner, F_eff)
    except np.linalg.LinAlgError:
        X = np.linalg.pinv(inner) @ F_eff
    return x - Bd @ (X @ (B.T @ x))


def _vol(w: np.ndarray, rm, idx: np.ndarray) -> float:
    B, F, d = rm.B[idx], rm.F, rm.d[idx]
    f = B.T @ w
    return float(np.sqrt(max(0.0, (f @ F @ f + float(d @ (w * w))) * TRADING_DAYS)))


def book_weights_mvo(scores: dict, sectors: dict, rm, *, prev: dict | None = None,
                     book_type: str = "ls", name_cap: float = NAME_CAP,
                     sector_cap: float = SECTOR_CAP, risk_weight: float = MVO_RISK_WEIGHT,
                     turnover_budget: float | None = None,
                     return_diagnostics: bool = False):
    """Mean-variance book for ONE anchor. Returns {symbol: weight} (or (weights, diagnostics)).

    Never raises — returns {} on degenerate input, so a caller degrades to the heuristic book rather
    than losing an anchor."""
    diag: dict = {"ok": False}
    try:
        scores = {s: v for s, v in (scores or {}).items() if v is not None and v == v}
        if rm is None or len(scores) < 20:
            return ({}, diag) if return_diagnostics else {}

        # --- INTERSECTION with the risk-model universe. Doing this late is the bug described in the
        #     module docstring: dropped names take their weights with them and leave a net bet.
        syms = [s for s in scores if s in rm.index]
        diag["n_scored"], diag["n_priced"] = len(scores), len(syms)
        diag["n_uncovered"] = len(scores) - len(syms)
        if len(syms) < 20:
            return ({}, diag) if return_diagnostics else {}
        idx = np.array([rm.index[s] for s in syms])

        a = np.array([float(scores[s]) for s in syms])
        # Sector-demean the alpha for the L/S book so the optimiser is not handed a sector bet it
        # then has to spend risk budget undoing.
        sec_names = sorted({sectors.get(s) or "_UNK_" for s in syms})
        sec_pos = {n: i for i, n in enumerate(sec_names)}
        sec_idx = np.array([sec_pos[sectors.get(s) or "_UNK_"] for s in syms])
        if book_type != "long_only":
            cnt = np.bincount(sec_idx, minlength=len(sec_names))
            mu = np.bincount(sec_idx, weights=a, minlength=len(sec_names)) / np.maximum(cnt, 1)
            a = a - mu[sec_idx]

        if book_type == "long_only":
            def project(x):
                return _project_lo_np(x, sec_idx, len(sec_names), name_cap, sector_cap)
        else:
            def project(x):
                return _project_ls_np(x, name_cap)

        # --- the closed-form optimum, then onto the constraint set -----------------------------
        w_raw = _sigma_inv_alpha(a, rm.B[idx], rm.F, rm.d[idx], risk_weight)
        w = project(w_raw)
        if book_type != "long_only":
            # The water-fill projection is not a Euclidean projection, so it can nudge the book off
            # sector-neutrality; alternate demean and project until both hold. The heuristic
            # `_ls_book` is exactly sector-neutral, and comparing a neutral book to a non-neutral one
            # would let a sector bet masquerade as a construction gain.
            for _ in range(MVO_NEUTRAL_ITERS):
                cnt = np.bincount(sec_idx, minlength=len(sec_names))
                mu = np.bincount(sec_idx, weights=w, minlength=len(sec_names)) / np.maximum(cnt, 1)
                w_n = project(w - mu[sec_idx])
                if not w_n.any() or np.abs(w_n - w).max() < 1e-12:
                    w = w_n if w_n.any() else w
                    break
                w = w_n

        # --- turnover control: the SAME linear blend the heuristic book uses, then re-project, so
        #     the two constructions are not being charged different transition rules.
        if prev and turnover_budget:
            w_prev = np.array([float(prev.get(s, 0.0)) for s in syms])
            one_way = 0.5 * float(np.abs(w - w_prev).sum())
            if one_way > turnover_budget > 0:
                frac = turnover_budget / one_way
                w = project(w_prev + frac * (w - w_prev))
            diag["turnover_pre_blend"] = round(one_way, 4)

        diag.update({
            "ok": True, "risk_weight": risk_weight,
            "vol_ann": round(_vol(w, rm, idx), 5),
            "vol_alpha_only": round(_vol(project(a.copy()), rm, idx), 5),
            "net": round(float(w.sum()), 8),
            "gross": round(float(np.abs(w).sum()), 6),
            "n_nonzero": int((np.abs(w) > 1e-12).sum()),
            "tc": _tc(a, w),
        })
        return ({s: float(w[i]) for i, s in enumerate(syms)}, diag) if return_diagnostics \
            else {s: float(w[i]) for i, s in enumerate(syms)}
    except Exception as e:  # noqa: BLE001
        log.warning("book_weights_mvo failed: %s", e)
        diag["error"] = str(e)[:200]
        return ({}, diag) if return_diagnostics else {}


def _tc(a: np.ndarray, w: np.ndarray) -> float | None:
    x, y = a - a.mean(), w - w.mean()
    dx, dy = float(np.sqrt(x @ x)), float(np.sqrt(y @ y))
    return round(float(x @ y / (dx * dy)), 4) if dx > 0 and dy > 0 else None
