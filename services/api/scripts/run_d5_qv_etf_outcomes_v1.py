"""Measure the two frozen exact-product QV baskets against SPYI."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.d5_qv_etf_outcomes import (  # noqa: E402
    eur_levels, frontier_doses, measure_pair, monthly_returns,
)


PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
ISSUER = PRIVATE_ROOT / "issuer-market-data"
FX = PRIVATE_ROOT / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
PRIVATE = PRIVATE_ROOT / "d5-qv-etf-outcomes-v1/private-result.json"
PUBLIC = ROOT / "docs/fund/d5-qv-etf-outcomes-result-v1-2026-08-18.json"
FREEZE = ROOT / "docs/fund/d5-qv-equity-tournament-candidate-freeze-v1-2026-08-18.md"
FILES = {
    "SPYI": ISSUER / "global-equity-spdr-acwi-imi-acc-history.csv",
    "WORLD_QUALITY": ISSUER / "equity-factor-ishares-world-quality-history.csv",
    "WORLD_VALUE": ISSUER / "equity-factor-ishares-world-value-history.csv",
    "US_QUALITY": ISSUER / "equity-factor-ishares-usa-quality-history.csv",
    "US_VALUE": ISSUER / "equity-factor-ishares-usa-value-history.csv",
}
AUTHORITY = {"research_only": True, "allocation": False, "deployment": False, "orders": False, "trades": False}


def _canonical(payload) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def _read(path: pathlib.Path, date_field: str = "date", value_field: str = "value") -> dict[str, float]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row[date_field]: float(row[value_field]) for row in csv.DictReader(handle) if row[value_field] not in {"", "."}}


def main() -> int:
    fx = _read(FX, "date", "value")
    usd = {name: _read(path) for name, path in FILES.items()}
    levels = {name: eur_levels(values, fx) for name, values in usd.items()}
    definitions = {
        "E2_WORLD_QV_EQUAL": ("WORLD_QUALITY", "WORLD_VALUE"),
        "E3_US_QV_EQUAL": ("US_QUALITY", "US_VALUE"),
    }
    private_results, public_results = {}, {}
    for candidate, (left, right) in definitions.items():
        panel = monthly_returns({"left": levels[left], "right": levels[right], "SPYI": levels["SPYI"]})
        measured = measure_pair(panel["dates"], panel["left"], panel["right"], panel["SPYI"])
        active = measured.pop("active_series")
        private_results[candidate] = {**measured, "active_series": active, "month_ends": panel["dates"]}
        public_results[candidate] = {**measured, "frontier_doses": frontier_doses(active)}
    bindings = {
        name: {"path": str(path.relative_to(ROOT)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for name, path in {**FILES, "DEXUSEU": FX, "FREEZE": FREEZE}.items()
    }
    private_payload = {"results": private_results, "source_bindings": bindings, "authority": AUTHORITY}
    PRIVATE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    PRIVATE.write_bytes(_canonical(private_payload)); os.chmod(PRIVATE, 0o600)
    public = {
        "schema_version": "1.0", "artifact": "d5_qv_exact_etf_outcomes",
        "currency": "EUR", "return_convention": "official after-fund-fee total-return NAV converted at same-day DEXUSEU",
        "basket_rebalance": "monthly 50/50", "results": public_results,
        "source_content_sanity": {
            name: {"first_3": list(values.items())[:3], "last_3": list(values.items())[-3:],
                   "minimum": min(values.values()), "maximum": max(values.values()), "observations": len(values),
                   "units": "USD official NAV or hypothetical-growth level before EUR conversion"}
            for name, values in usd.items()
        },
        "source_bindings": bindings, "private_result_sha256": hashlib.sha256(_canonical(private_payload)).hexdigest(),
        "claim_boundary": "RECENT_EXACT_PRODUCT_EVIDENCE_NOT_LONG_HORIZON_ALPHA_PROOF_OR_CAPITAL_ADMISSION",
        "authority": AUTHORITY,
    }
    public["content_sha256"] = hashlib.sha256(_canonical(public)).hexdigest()
    PUBLIC.write_bytes(_canonical(public))
    print(json.dumps({"output": str(PUBLIC), "content_sha256": public["content_sha256"], "trades": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
