"""Run the one-shot authenticated T1 label and transition census."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API))

from app.fund_policy.transition_aware_allocation_t1_labels import (
    STATE_ORDER, aggregate_census, classify_origin, month_end,
    resolve_states_for_snapshot, shift_month,
)
from app.fund_policy.transition_aware_allocation_t1_macro import canonical_hash, parse_intervals


ROOT = Path(__file__).resolve().parents[3]
PRIVATE = API / ".fund-account-truth/pilot_project_owner_personal_fund"
SOURCE = PRIVATE / "pmo1-alfred-successor-replay-v2"
PANEL = PRIVATE / "transition-aware-t1/label-free-feature-panel-v2.json"
OUTPUT = PRIVATE / "transition-aware-t1/label-census-v1.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/transition-aware-allocation-t1-label-census-public-receipt-v1-2026-08-16.json"
CONTRACT = ROOT / "docs/fund/transition-aware-allocation-t1-label-census-contract-v1-2026-08-16.md"
T0 = API / "config/fund_research/transition_aware_allocation_t0_v1.json"
MATERIALIZATION = SOURCE / "materialization-manifest.json"
SNAPSHOT_DATE = "2026-08-07"
EXPECTED = {
    "panel_file": "68b8b091226222bacc3e749b705f444c2454f7a02369e246d0d80af467f79d0a",
    "panel_digest": "39f8f4206cc7236be7f828dae1701e8cfd271de40fd056d0007b69d0aa0e2fb8",
    "INDPRO": "3b2f39fc3423c46edb26f1e85dcd931549ac67c0aa12b33a77afe22a094865c3",
    "CPIAUCSL": "253593d8a47c2bce1aa1da98b9703c30a98d494f42952ed3dbf516da10499cd1",
    "materialization": "2eff85634109118fd009246fb1ee6c498279c4cb6e9916826af8b8c355c91447",
    "contract": "1a6740fcddc7cd0db088eb732cb52fb7270321b7c08bf156cea3c959ce404dab",
    "t0": "4c4ab38fd5bae70438b0922fcf500b8e3d991c97376a73a5b1700670b51224f0",
}


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write(path: Path, payload: dict, *, mode: int = 0o600) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
            json.dump(payload, stream, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_intervals(series: str):
    path = SOURCE / f"{series}.jsonl"
    if file_hash(path) != EXPECTED[series]:
        raise ValueError(f"authenticated source changed: {series}")
    rows = [json.loads(line) for line in path.read_text(encoding="ascii").splitlines() if line]
    return parse_intervals(rows, series)


def main() -> None:
    if OUTPUT.exists() or PUBLIC_RECEIPT.exists():
        raise ValueError("one-shot label census output already exists")
    if file_hash(CONTRACT) != EXPECTED["contract"] or file_hash(T0) != EXPECTED["t0"] or file_hash(PANEL) != EXPECTED["panel_file"] or file_hash(MATERIALIZATION) != EXPECTED["materialization"]:
        raise ValueError("census contract, T0, or panel binding changed")
    panel = json.loads(PANEL.read_text(encoding="ascii"))
    embedded = panel.pop("panel_sha256")
    if embedded != EXPECTED["panel_digest"] or canonical_hash(panel) != embedded:
        raise ValueError("label-free panel digest changed")
    if any(panel["authority"].values()) or panel["resolved_origin_gate_status"] != "PENDING_LABEL_CENSUS":
        raise ValueError("panel authority or gate changed")
    indpro = load_intervals("INDPRO")
    cpi = load_intervals("CPIAUCSL")
    feature_months = [row["month"] for row in panel["rows"] if row["complete"]]
    needed_state_months = sorted({shift_month(month, offset) for month in feature_months for offset in range(9)})
    snapshot = __import__("datetime").date.fromisoformat(SNAPSHOT_DATE)
    label_rows = resolve_states_for_snapshot(
        indpro, cpi, state_months=needed_state_months, snapshot=snapshot,
    )
    labels = {row["state_month"]: row["state"] for row in label_rows if row["resolved"]}
    current_state_resolved_count = sum(month in labels for month in feature_months)
    origin_rows = []
    for month in feature_months:
        if month_end(month, 11) > snapshot:
            origin_rows.append({"resolved": False, "reason": "fixed_resolution_cutoff_not_elapsed", "origin_month": month})
        else:
            origin_rows.append(classify_origin(month, labels))
    aggregates = aggregate_census(origin_rows, current_state_resolved_count=current_state_resolved_count)
    label_unresolved = dict(__import__("collections").Counter(row["reason"] for row in label_rows if not row["resolved"]))
    transition_unresolved = dict(__import__("collections").Counter(row["reason"] for row in origin_rows if not row["resolved"]))
    payload = {
        "schema_version": "1.0", "artifact": "transition_aware_t1_label_census_v1",
        "owner_profile_id": "pilot_project_owner_personal_fund", "snapshot_date": SNAPSHOT_DATE,
        "source_hashes": {"INDPRO": EXPECTED["INDPRO"], "CPIAUCSL": EXPECTED["CPIAUCSL"]},
        "panel_sha256": EXPECTED["panel_digest"], "aggregates": aggregates,
        "state_label_counts": {state: sum(row.get("state") == state for row in label_rows) for state in STATE_ORDER},
        "unresolved_label_reasons": label_unresolved,
        "unresolved_transition_origin_reasons": transition_unresolved,
        "label_rows": label_rows, "origin_rows": origin_rows,
        "authority": {
            "label_construction": True, "transition_census": True,
            "model_fit": False, "calibration": False, "forecast_scoring": False,
            "portfolio_outcomes": False, "selection": False, "allocation": False,
            "deployment": False, "orders": False, "trades": False,
        },
    }
    payload["census_sha256"] = canonical_hash(payload)
    receipt = {
        "schema_version": "1.0", "artifact": "transition_aware_t1_label_census_public_receipt_v1",
        "owner_profile_id": "pilot_project_owner_personal_fund", "snapshot_date": SNAPSHOT_DATE,
        "aggregates": aggregates, "state_label_counts": payload["state_label_counts"],
        "unresolved_label_reasons": label_unresolved,
        "unresolved_transition_origin_reasons": transition_unresolved,
        "private_census_sha256": payload["census_sha256"], "authority": payload["authority"],
    }
    receipt["receipt_sha256"] = canonical_hash(receipt)
    atomic_write(OUTPUT, payload)
    atomic_write(PUBLIC_RECEIPT, receipt, mode=0o644)
    print(json.dumps(receipt, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
