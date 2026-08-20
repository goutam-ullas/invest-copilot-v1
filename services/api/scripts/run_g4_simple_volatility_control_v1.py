"""Run the frozen one-shot G4 volatility-control falsification."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.g4_simple_volatility_control import TARGETS, run  # noqa: E402


PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
LEDGER = PRIVATE_ROOT / "v6-modern-seven-point-v2/ledger.jsonl"
CASH = PRIVATE_ROOT / "cash-benchmark/ecb-eonia-estr-85-cash-benchmark.csv"
PRIVATE = PRIVATE_ROOT / "g4-simple-volatility-control-v1/private-result.json"
PUBLIC = ROOT / "docs/fund/g4-simple-volatility-control-result-v1-2026-08-18.json"
PREREG = ROOT / "docs/fund/g4-simple-volatility-control-prereg-v1-2026-08-18.md"
AUTHORITY = {"research_only": True, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False}


def _canonical(payload) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def _cash_monthly(origins: list[str]) -> list[float]:
    with CASH.open(newline="", encoding="utf-8") as handle:
        rows = [(row["date"], float(row["value"])) for row in csv.DictReader(handle)]
    month_ends = {}
    for day, value in rows:
        month_ends[day[:7]] = (day, value)
    months = sorted(month_ends)
    returns = {months[i]: month_ends[months[i]][1] / month_ends[months[i - 1]][1] - 1 for i in range(1, len(months))}
    if any(month not in returns for month in origins):
        raise ValueError("cash benchmark does not cover every G4 origin")
    return [returns[month] for month in origins]


def main() -> int:
    if PUBLIC.exists() or PRIVATE.exists():
        raise RuntimeError("G4 one-shot is already complete")
    with LEDGER.open(encoding="utf-8") as handle:
        header = json.loads(next(handle)); records = {}
        for line in handle:
            row = json.loads(line)
            records.setdefault(row["point_id"], row)
    if set(records) != set(TARGETS):
        raise ValueError("seven distinct frontier points are required")
    origins = header["origins"]; cash = _cash_monthly(origins)
    private_results, public_results = {}, {}
    for point in TARGETS:
        result = run(point, [float(value) for value in records[point]["fund_returns"]], cash)
        private_results[point] = result
        public_results[point] = {key: value for key, value in result.items() if key not in {"controlled_returns", "exposures"}}
    pass_count = sum(bool(item["passed"]) for item in public_results.values())
    disposition = "PRESERVE_G4_FOR_PROSPECTIVE_RESEARCH" if pass_count >= 4 else "REJECT_G4_RULE"
    bindings = {
        "ledger_sha256": hashlib.sha256(LEDGER.read_bytes()).hexdigest(),
        "cash_sha256": hashlib.sha256(CASH.read_bytes()).hexdigest(),
        "prereg_sha256": hashlib.sha256(PREREG.read_bytes()).hexdigest(),
    }
    private_payload = {"results": private_results, "bindings": bindings, "authority": AUTHORITY}
    PRIVATE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    PRIVATE.write_bytes(_canonical(private_payload)); os.chmod(PRIVATE, 0o600)
    public = {
        "schema_version": "1.0", "artifact": "g4_simple_volatility_control_result",
        "span": {"first": origins[0], "last": origins[-1], "monthly_observations": len(origins)},
        "pass_count": pass_count, "required_pass_count": 4, "disposition": disposition,
        "results": public_results,
        "content_sanity": {"first_3_cash_returns": cash[:3], "last_3_cash_returns": cash[-3:],
                           "minimum_cash_return": min(cash), "maximum_cash_return": max(cash),
                           "units": "decimal monthly total return"},
        "bindings": bindings, "private_result_sha256": hashlib.sha256(_canonical(private_payload)).hexdigest(),
        "authority": AUTHORITY,
    }
    public["content_sha256"] = hashlib.sha256(_canonical(public)).hexdigest()
    PUBLIC.write_bytes(_canonical(public))
    print(json.dumps({"output": str(PUBLIC), "disposition": disposition, "pass_count": pass_count, "trades": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
