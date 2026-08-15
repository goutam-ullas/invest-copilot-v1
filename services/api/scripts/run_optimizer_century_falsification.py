#!/usr/bin/env python3
"""Execute the single authorized optimizer century falsification attempt."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import d4g_global_composite as d4g  # noqa: E402
from app.fund_policy import optimizer_century_falsification as optimizer  # noqa: E402
from app.fund_policy.d4_v6_deep_history import POINTS  # noqa: E402
from app.fund_policy.d4g_global_feasibility import REQUIRED_FIELDS  # noqa: E402


SOURCE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/JSTdatasetR6.dta"
SOURCE_SHA256 = "b0ebb74a8d1b5b1bc9033fc46a6dcc578736afff8ce1e1086b7840f2649e79b3"
PREREG = ROOT / "docs/fund/optimizer-century-falsification-preregistration-v1-2026-08-15.md"
OUTPUT = ROOT / "docs/fund/optimizer-century-falsification-result-v1-2026-08-15.json"
STATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/optimizer-century-falsification-v1-attempt.json"
BOUND_FILES = (
    "docs/fund/optimizer-century-falsification-preregistration-v1-2026-08-15.md",
    "services/api/app/fund_policy/optimizer_century_falsification.py",
    "services/api/scripts/run_optimizer_century_falsification.py",
    "services/api/tests/test_optimizer_century_falsification.py",
    "services/api/app/fund_policy/d4g_global_composite.py",
    "services/api/app/fund_policy/d4_v6_deep_history.py",
    "services/api/app/fund_policy/d4g_global_feasibility.py",
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_bound_hashes() -> dict[str, str]:
    status = subprocess.run(["git", "status", "--porcelain", "--", *BOUND_FILES], cwd=ROOT, capture_output=True, text=True, check=True)
    if status.stdout.strip():
        raise RuntimeError("optimizer research bundle is not committed")
    hashes = {}
    for reference in BOUND_FILES:
        committed = subprocess.run(["git", "show", f"HEAD:{reference}"], cwd=ROOT, capture_output=True, check=True).stdout
        current = (ROOT / reference).read_bytes()
        if committed != current:
            raise RuntimeError("optimizer research bundle differs from Git")
        hashes[reference] = hashlib.sha256(current).hexdigest()
    return hashes


def _publish_once(path: Path, payload: dict) -> None:
    raw = (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def main() -> None:
    bound_hashes = _git_bound_hashes()
    if OUTPUT.exists() or STATE.exists():
        raise RuntimeError("optimizer century falsification attempt is already consumed")
    _publish_once(STATE, {"artifact": "optimizer_century_falsification_attempt", "status": "STARTED_ATTEMPT_CONSUMED", "bound_files": bound_hashes})
    try:
        if _sha(SOURCE) != SOURCE_SHA256:
            raise RuntimeError("optimizer source binding differs")
        frame = pd.read_stata(SOURCE, columns=list(REQUIRED_FIELDS), convert_categoricals=False)
        frame = frame.where(pd.notna(frame), None)
        records = [{field: row[field] for field in REQUIRED_FIELDS} for row in frame.to_dict("records")]
        lookup, countries, _years = d4g._load(records)
        panel = d4g._panel_series(lookup, countries, POINTS, "LAGGED_ADVERSE", (1881, 2020))
        rows = []
        for row in panel:
            inflation = float(row["nld_inflation"])
            real_assets = tuple((1.0 + float(row["components"][field])) / (1.0 + inflation) - 1.0 for field in ("eq_tr", "bond_tr", "bill_rate"))
            rows.append({"year": row["year"], "real_assets": real_assets})
        result = optimizer.run_falsification(rows)
        result["bindings"] = {"jst_source_sha256": SOURCE_SHA256, "bound_files": bound_hashes, "d4g_panel": "LAGGED_ADVERSE_1881_2020"}
    except Exception as exc:
        result = {
            "schema_version": "1.0", "artifact": "optimizer_century_falsification_result",
            "status": "TERMINAL_FAILED_QUESTION_RETIRED", "conclusion": "INCONCLUSIVE_UNDERPOWERED",
            "reason_code": type(exc).__name__, "bindings": {"bound_files": bound_hashes},
            "authority": {"candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
        }
    _publish_once(OUTPUT, result)
    raw = OUTPUT.read_bytes()
    print(json.dumps({"result_sha256": hashlib.sha256(raw).hexdigest(), "conclusion": result["conclusion"]}, sort_keys=True))


if __name__ == "__main__":
    main()
