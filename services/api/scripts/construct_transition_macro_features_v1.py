"""Construct the authenticated, label-free T1 macro and joined feature panel."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))

from app.fund_policy.transition_aware_allocation_t1_macro import (
    ADMITTED_FEATURES, SERIES, canonical_hash, construct_macro_features, parse_intervals,
    validate_label_free_panel,
)


ROOT = Path(__file__).resolve().parents[3]
API = API_DIR
PRIVATE = API / ".fund-account-truth/pilot_project_owner_personal_fund"
SOURCE = PRIVATE / "pmo1-alfred-successor-replay-v2"
MARKET = PRIVATE / "transition-aware-t1/market-feature-panel-v1.json"
OUTPUT = PRIVATE / "transition-aware-t1/label-free-feature-panel-v2.json"
FREEZE = ROOT / "docs/fund/transition-aware-allocation-t1-final-feature-freeze-v2-2026-08-16.md"
MATERIALIZATION = SOURCE / "materialization-manifest.json"
SOURCE_REVIEW = ROOT / "docs/fund/transition-aware-allocation-t1-source-admission-independent-review-2026-08-16.md"
EXPECTED = {
    "freeze": "c5d5561abcfad6a9a869f6277d597adc0b8602e91f7b4698c01f64478b1fe509",
    "market_file": "afff9fd8405f3c396478a4829af804c42050790b4bf393951ecda58cbc8592b7",
    "market_panel": "5bf7685d9af2968261fb3110d767c8fad7d734673cc1f72a2bd9b7f2f27bbda1",
    "materialization": "2eff85634109118fd009246fb1ee6c498279c4cb6e9916826af8b8c355c91447",
    "source_review": "d1be0a9abd573017fd3d85c5bbb7d8157d6c47ff7cb19192b3a151e9d8626ae6",
    "INDPRO": "3b2f39fc3423c46edb26f1e85dcd931549ac67c0aa12b33a77afe22a094865c3",
    "CPIAUCSL": "253593d8a47c2bce1aa1da98b9703c30a98d494f42952ed3dbf516da10499cd1",
    "DGS10": "7c30c7bd32db4d4b7a83f7f288aa09937d072a151322fc4314574f038e960f3c",
    "T10YIE": "2da7da6a5c25475d79362b5ea3f41d63a53f28c9476e53312322829cc1c8dfab",
}


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def authenticate_files(bindings: dict[str, Path], expected: dict[str, str]) -> None:
    if set(bindings) - set(expected):
        raise ValueError("authenticated binding registry changed")
    for name, path in bindings.items():
        if file_hash(path) != expected[name]:
            raise ValueError(f"authenticated input changed: {name}")


def validate_materialization_manifest(manifest: dict, expected: dict[str, str]) -> None:
    hashes = {item["series_id"]: item["materialization_sha256"] for item in manifest["series"]}
    if any(hashes.get(series) != expected[series] for series in SERIES):
        raise ValueError("materialization manifest series binding changed")


def validate_market_panel(market: dict) -> None:
    expected = market.get("panel_sha256")
    payload = {key: value for key, value in market.items() if key != "panel_sha256"}
    if expected != EXPECTED["market_panel"] or canonical_hash(payload) != expected:
        raise ValueError("market panel self-hash mismatch")
    authority = {"labels", "outcomes", "model_fit", "selection", "allocation", "deployment", "orders", "trades"}
    if market.get("artifact") != "transition_aware_t1_label_free_market_feature_panel_v1" or set(market.get("authority", {})) != authority or any(market["authority"].values()):
        raise ValueError("market panel identity or authority changed")
    months = [row.get("month") for row in market.get("rows", [])]
    if months != sorted(set(months)):
        raise ValueError("market months must be ordered and unique")
    fields = {"month", "global_equity_momentum", "gold_relative_momentum", "commodity_momentum", "ex_us_equity_momentum_diagnostic", "source_dates"}
    if any(set(row) != fields or not isinstance(row["source_dates"], dict) or set(row["source_dates"]) != {"SPY", "GLD", "DBC", "EFA"} for row in market["rows"]):
        raise ValueError("market row schema changed")


def load_jsonl(path: Path, series: str):
    rows = [json.loads(line) for line in path.read_text(encoding="ascii").splitlines() if line]
    return parse_intervals(rows, series)


def atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
            json.dump(payload, stream, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> None:
    bindings = {
        "freeze": FREEZE, "market_file": MARKET,
        "materialization": MATERIALIZATION, "source_review": SOURCE_REVIEW,
        **{series: SOURCE / f"{series}.jsonl" for series in SERIES},
    }
    authenticate_files(bindings, EXPECTED)
    manifest = json.loads(MATERIALIZATION.read_text(encoding="ascii"))
    validate_materialization_manifest(manifest, EXPECTED)
    market = json.loads(MARKET.read_text(encoding="ascii"))
    validate_market_panel(market)
    expected = market["panel_sha256"]
    intervals = {series: load_jsonl(SOURCE / f"{series}.jsonl", series) for series in SERIES}
    joined = []
    for market_row in market["rows"]:
        macro = construct_macro_features(intervals, origin_month=market_row["month"])
        row = {
            "month": market_row["month"],
            "information_cutoff": macro["information_cutoff"],
            **{name: macro["features"][name] for name in ADMITTED_FEATURES},
            "global_equity_momentum": market_row["global_equity_momentum"],
            "gold_relative_momentum": market_row["gold_relative_momentum"],
            "commodity_momentum": market_row["commodity_momentum"],
            "source_periods": macro["source_periods"],
            "complete": macro["complete"],
            "diagnostics": {
                "real_yield_available": macro["real_yield_diagnostic_available"],
                "real_yield_source_date": macro["source_periods"]["real_yield"],
            },
        }
        joined.append(row)
    complete = [row for row in joined if row["complete"]]
    feature_names = list(ADMITTED_FEATURES) + ["global_equity_momentum", "gold_relative_momentum", "commodity_momentum"]
    sanity = {}
    for feature in feature_names:
        values = [float(row[feature]) for row in complete]
        sanity[feature] = {
            "minimum": min(values), "maximum": max(values),
            "negative": sum(value < 0 for value in values),
            "zero": sum(value == 0 for value in values),
            "positive": sum(value > 0 for value in values),
        }
    payload = {
        "schema_version": "1.0",
        "artifact": "transition_aware_t1_label_free_feature_panel_v2",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "feature_freeze_sha256": file_hash(FREEZE),
        "market_panel_sha256": expected,
        "source_hashes": {series: file_hash(SOURCE / f"{series}.jsonl") for series in SERIES},
        "row_count": len(joined),
        "complete_row_count": len(complete),
        "first_complete_month": complete[0]["month"] if complete else None,
        "last_complete_month": complete[-1]["month"] if complete else None,
        "label_free_feature_coverage_floor": 120,
        "label_free_feature_coverage_floor_met": len(complete) >= 120,
        "resolved_origin_gate_status": "PENDING_LABEL_CENSUS",
        "content_sanity": sanity,
        "rows": joined,
        "authority": {
            "labels": False, "outcomes": False, "model_fit": False,
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    validate_label_free_panel(payload)
    payload["panel_sha256"] = canonical_hash(payload)
    atomic_write(OUTPUT, payload)
    print(json.dumps({key: payload[key] for key in (
        "artifact", "row_count", "complete_row_count", "first_complete_month",
        "last_complete_month", "label_free_feature_coverage_floor_met",
        "resolved_origin_gate_status", "content_sanity", "authority", "panel_sha256",
    )}, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
