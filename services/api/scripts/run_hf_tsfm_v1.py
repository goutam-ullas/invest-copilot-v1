#!/usr/bin/env python3
"""Create the first prospective HF-TSFM V1 forecast ledger entry."""
from __future__ import annotations

import hashlib
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from chronos import BaseChronosPipeline
from dotenv import dotenv_values
from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import horizon_last_residuals, horizon_origin_slices, mean_absolute_change_scale, residual_quantiles, sha256_bytes  # noqa: E402


MODEL_ID = "amazon/chronos-2"
MODEL_REVISION = "29ec3766d36d6f73f0696f85560a422f50e8498c"
PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v1" / "tsfm"
SERIES = {
    "inflation_yoy": {"fred": "CPIAUCSL", "units": "pc1", "aggregation": "avg"},
    "industrial_production_yoy": {"fred": "INDPRO", "units": "pc1", "aggregation": "avg"},
    "real_yield_10y": {"fred": "DFII10", "units": "lin", "aggregation": "avg"},
    "equity_volatility": {"fred": "VIXCLS", "units": "lin", "aggregation": "avg"},
    "baa_treasury_spread": {"fred": "BAA10YM", "units": "lin", "aggregation": "avg"},
}


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fred_series(api_key: str, series_id: str, units: str, aggregation: str) -> pd.DataFrame:
    response = None
    for attempt in range(3):
        response = httpx.get(
            "https://api.stlouisfed.org/fred/series/observations",
            params={
                "api_key": api_key, "file_type": "json", "series_id": series_id,
                "observation_start": "1990-01-01", "frequency": "m",
                "aggregation_method": aggregation, "units": units,
            }, timeout=60,
        )
        if response.status_code < 500:
            break
        time.sleep(1 + attempt)
    if response is None or response.status_code != 200:
        status = response.status_code if response is not None else "NO_RESPONSE"
        raise RuntimeError(f"FRED acquisition failed for {series_id}: HTTP {status}")
    values = []
    for row in response.json().get("observations", []):
        try:
            value = float(row["value"])
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            values.append({"timestamp": pd.Timestamp(row["date"]), "target": value})
    frame = pd.DataFrame(values).drop_duplicates("timestamp", keep="last").sort_values("timestamp")
    if len(frame) < 60:
        raise RuntimeError(f"{series_id} has only {len(frame)} finite monthly observations")
    return frame


def _ar1(values: np.ndarray, horizon: int) -> list[float]:
    x, y = values[:-1], values[1:]
    design = np.column_stack([np.ones(len(x)), x])
    intercept, slope = np.linalg.lstsq(design, y, rcond=None)[0]
    out, current = [], float(values[-1])
    for _ in range(horizon):
        current = float(intercept + slope * current)
        out.append(current)
    return out


def _baseline_residuals(values: np.ndarray, horizon: int) -> dict[str, list[float]]:
    return {
        "last": horizon_last_residuals(values, horizon),
        "expanding_median": [float(values[target] - np.median(values[:history_end])) for target, history_end in horizon_origin_slices(len(values), horizon, 24)],
        "ar1": [float(values[target] - _ar1(values[:history_end], horizon)[-1]) for target, history_end in horizon_origin_slices(len(values), horizon, 60)],
    }


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dotenv_values(API_ROOT.parent / ".env")
    api_key = str(env.get("FRED_API_KEY") or "")
    if not api_key:
        raise RuntimeError("FRED_API_KEY unavailable")
    frames, source_sanity = [], {}
    for label, spec in SERIES.items():
        frame = _fred_series(api_key, spec["fred"], spec["units"], spec["aggregation"])
        frame["item_id"] = label
        frames.append(frame[["item_id", "timestamp", "target"]])
        source_sanity[label] = {
            "fred_series": spec["fred"], "count": len(frame),
            "first_date": str(frame.iloc[0]["timestamp"].date()),
            "last_date": str(frame.iloc[-1]["timestamp"].date()),
            "min": float(frame["target"].min()), "max": float(frame["target"].max()),
            "last_value": float(frame.iloc[-1]["target"]),
        }
    panel = pd.concat(frames, ignore_index=True)

    model_path = Path(hf_hub_download(MODEL_ID, "model.safetensors", revision=MODEL_REVISION, local_dir=PRIVATE / "model"))
    model_hash = _hash_file(model_path)
    pipeline = BaseChronosPipeline.from_pretrained(MODEL_ID, revision=MODEL_REVISION, device_map="cpu")
    forecast = pipeline.predict_df(
        panel, id_column="item_id", timestamp_column="timestamp", target="target",
        prediction_length=6, quantile_levels=[0.1, 0.5, 0.9], batch_size=16, freq="MS",
    )

    created_at = datetime.now(timezone.utc).isoformat()
    entries = []
    for label in SERIES:
        history = panel.loc[panel["item_id"] == label].sort_values("timestamp")
        predicted = forecast.loc[forecast["item_id"] == label].sort_values("timestamp")
        values = history["target"].to_numpy(dtype=float)
        ar = _ar1(values, 6)
        score_scale = mean_absolute_change_scale(values)
        for idx, row in enumerate(predicted.to_dict("records")):
            target_date = str(pd.Timestamp(row["timestamp"]).date())
            horizon = idx + 1
            residual_bands = {name: residual_quantiles(items) for name, items in _baseline_residuals(values, horizon).items()}
            points = {"last": float(values[-1]), "expanding_median": float(np.median(values)), "ar1": ar[idx]}
            entries.append({
                "series": label, "target_date": target_date,
                "score_eligible": target_date >= "2026-09-01",
                "forecast_horizon_months": horizon,
                "interval_score_normalization_scale": score_scale,
                "chronos_q10": float(row["0.1"]), "chronos_q50": float(row["0.5"]), "chronos_q90": float(row["0.9"]),
                **{
                    f"null_{name}": {"point": point, "q10": point + residual_bands[name][0], "q90": point + residual_bands[name][1]}
                    for name, point in points.items()
                },
            })
    private = {
        "artifact": "hf_tsfm_v2_private_forecast", "created_at": created_at,
        "predecessor_disposition": "V1_NOT_SCOREABLE_INTERVAL_NULLS_AND_TARGET_CHRONOLOGY_REMEDIATED_BEFORE_OUTCOME_ACCESS",
        "model": {"repo": MODEL_ID, "revision": MODEL_REVISION, "model_safetensors_sha256": model_hash},
        "source_sanity": source_sanity, "entries": entries,
    }
    private_bytes = json.dumps(private, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    private_path = PRIVATE / "hf-tsfm-v2-forecast.json"
    private_path.write_bytes(private_bytes)
    public = {
        "artifact": "hf_tsfm_v2_public_receipt", "created_at": private["created_at"],
        "predecessor_disposition": private["predecessor_disposition"],
        "status": "PROSPECTIVE_OUTCOMES_PENDING", "forecast_count": len(entries), "score_eligible_forecast_count": sum(x["score_eligible"] for x in entries),
        "series_count": len(SERIES), "horizon_months": 6, "quantiles": [0.1, 0.5, 0.9],
        "target_dates": sorted({x["target_date"] for x in entries}),
        "score_eligible_target_dates": sorted({x["target_date"] for x in entries if x["score_eligible"]}),
        "excluded_target_dates": {
            target_date: "PRE_OR_PARTLY_ELAPSED_MONTH_DIAGNOSTIC_ONLY"
            for target_date in sorted({x["target_date"] for x in entries if not x["score_eligible"]})
        },
        "null_interval_method": "PRE_ORIGIN_HORIZON_SPECIFIC_RESIDUAL_EMPIRICAL_Q10_Q90_ADDED_TO_EACH_NULL_POINT_FORECAST",
        "aggregate_score_normalization": "DIVIDE_EACH_RAW_INTERVAL_SCORE_BY_SERIES_PRE_ORIGIN_MEAN_ABSOLUTE_ONE_MONTH_CHANGE_THEN_AVERAGE_ALL_ELIGIBLE_SERIES_MONTHS",
        "outcome_vintage_rule": "FIRST_FRED_VALUE_RETRIEVED_AT_TARGET_MONTH_END_PLUS_45_CALENDAR_DAYS; LATER_REVISIONS_SENSITIVITY_ONLY",
        "last_primary_outcome_eligibility_date": "2027-03-17",
        "model": private["model"], "source_sanity": source_sanity,
        "private_forecast_sha256": sha256_bytes(private_bytes),
        "training_contamination_disposition": "NO_HISTORICAL_EVIDENCE_PROSPECTIVE_ONLY",
        "held_models": {"google/timesfm-2.0-500m-pytorch": "COST_AND_MULTIPLICITY", "Salesforce/moirai-1.0-R-base": "NONCOMMERCIAL_AND_MULTIPLICITY"},
        "authority": {"d6_input_research": False, "prospective_model_evaluation": True, "scenario_probability_admission": False, "tactical_tilt": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-tsfm-v2-public-receipt-2026-08-17.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "status": public["status"], "forecast_count": len(entries)}, sort_keys=True))


if __name__ == "__main__":
    main()
