"""Pure effective-return-stream breadth diagnostics."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def breadth_metrics(frame: pd.DataFrame) -> dict[str, object]:
    clean = frame.astype(float).dropna()
    if len(clean) < 3 or clean.shape[1] < 2:
        raise ValueError("breadth panel requires at least three rows and two streams")
    if not np.isfinite(clean.to_numpy()).all():
        raise ValueError("breadth panel contains non-finite values")
    standard_deviations = clean.std(ddof=1)
    if (standard_deviations <= 1e-12).any():
        raise ValueError("breadth panel contains a zero-volatility stream")
    correlation = clean.corr()
    n_streams = correlation.shape[0]
    off_diagonal = correlation.to_numpy()[~np.eye(n_streams, dtype=bool)]
    average = float(off_diagonal.mean())
    denominator = 1.0 + (n_streams - 1) * average
    equal_risk_count = float(n_streams / denominator) if denominator > 1e-12 else None
    eigenvalues = np.linalg.eigvalsh(correlation.to_numpy())
    eigenvalues = np.clip(eigenvalues, 0.0, None)
    effective_rank = float(eigenvalues.sum() ** 2 / np.square(eigenvalues).sum())
    return {
        "observations": len(clean),
        "nominal_streams": n_streams,
        "average_off_diagonal_correlation": average,
        "equal_risk_effective_count": equal_risk_count,
        "eigenvalue_effective_rank": effective_rank,
        "first_principal_component_variance_share": float(eigenvalues.max() / eigenvalues.sum()),
        "correlation_matrix": {
            row: {column: float(value) for column, value in values.items()}
            for row, values in correlation.to_dict(orient="index").items()
        },
    }


def rolling_effective_rank(frame: pd.DataFrame, *, window: int) -> dict[str, float | int]:
    if window < 3 or len(frame) < window:
        raise ValueError("rolling window is invalid")
    values = []
    for end in range(window, len(frame) + 1):
        values.append(float(breadth_metrics(frame.iloc[end - window:end])["eigenvalue_effective_rank"]))
    return {
        "window_observations": window,
        "rolling_windows": len(values),
        "minimum": min(values),
        "median": float(np.median(values)),
        "maximum": max(values),
    }


def downside_panel(frame: pd.DataFrame, *, reference: str, quantile: float = 0.20) -> pd.DataFrame:
    if reference not in frame or not 0 < quantile < 1:
        raise ValueError("downside definition is invalid")
    clean = frame.dropna()
    cutoff = float(clean[reference].quantile(quantile))
    return clean.loc[clean[reference] <= cutoff]


def candidate_extension(base: pd.DataFrame, candidate: pd.Series) -> dict[str, object]:
    aligned = pd.concat([base, candidate.rename(candidate.name or "candidate")], axis=1).dropna()
    base_aligned = aligned.loc[:, list(base.columns)]
    before = breadth_metrics(base_aligned)
    after = breadth_metrics(aligned)
    return {
        "before": before,
        "after": after,
        "delta_eigenvalue_effective_rank": float(after["eigenvalue_effective_rank"]) - float(before["eigenvalue_effective_rank"]),
        "delta_equal_risk_effective_count": (
            float(after["equal_risk_effective_count"]) - float(before["equal_risk_effective_count"])
            if after["equal_risk_effective_count"] is not None and before["equal_risk_effective_count"] is not None
            else None
        ),
    }
