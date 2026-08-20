from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sys
from datetime import date, datetime, timedelta, timezone


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d5-factor-satellite-f2a-us-pit-v4"
CLAIM = PRIVATE_ROOT / ".execution-claimed"
PRIVATE_RESULT = PRIVATE_ROOT / "private-result.json"
PRIVATE_SEAL = PRIVATE_ROOT / "private-result.seal.json"
PUBLIC_RESULT = REPO_ROOT / "docs/fund/d5-factor-satellite-f2a-us-pit-result-v4-2026-08-16.json"
AUTHORITY = REPO_ROOT / "docs/fund/d5-factor-satellite-f2a-us-pit-execution-authority-v4-2026-08-16.json"
BOUND_FILES = {
    "preregistration": REPO_ROOT / "docs/fund/d5-factor-satellite-f2a-us-pit-prereg-v3-2026-08-16.md",
    "successor": REPO_ROOT / "docs/fund/d5-factor-satellite-f2a-us-pit-successor-v4-2026-08-16.md",
    "census": REPO_ROOT / "docs/fund/d5-factor-satellite-f2a-owned-data-census-v1-2026-08-16.json",
    "kernel": REPO_ROOT / "services/api/app/fund_policy/d5_factor_satellite_f2a_us_pit.py",
    "data_adapter": REPO_ROOT / "services/api/app/fund_policy/d5_factor_satellite_f2a_us_pit_data.py",
    "database_adapter": REPO_ROOT / "services/api/app/db.py",
    "runner": pathlib.Path(__file__).resolve(),
    "tests": REPO_ROOT / "services/api/tests/test_d5_factor_satellite_f2a_us_pit.py",
}
EXACT_PERMISSION_KEYS = frozenset({
    "allocation", "automatic_portfolio_use", "candidate_admission", "deployment",
    "dose_selection", "orders", "private_outcome_reuse", "trades",
})


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _atomic_write_once(path: pathlib.Path, body: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700 if mode == 0o600 else 0o755)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _validate_authority() -> dict:
    authority = json.loads(AUTHORITY.read_text(encoding="ascii"))
    exact_keys = {"artifact", "authority", "bound_sha256", "execution_limit", "permissions",
                  "publication_only_recovery", "schema_version"}
    if set(authority) != exact_keys:
        raise RuntimeError("unexpected F2A authority schema")
    if authority.get("schema_version") != "4.0" or authority.get("authority") != "ONE_SHOT_US_PIT_RESEARCH_ONLY":
        raise RuntimeError("invalid F2A execution authority")
    if authority.get("execution_limit") != "exactly_one_historical_database_attempt":
        raise RuntimeError("invalid F2A execution limit")
    if authority.get("publication_only_recovery") != "sealed_private_result_only_no_database_access":
        raise RuntimeError("invalid F2A publication policy")
    if authority.get("bound_sha256") != {name: _sha(path) for name, path in BOUND_FILES.items()}:
        raise RuntimeError("F2A reviewed file binding mismatch")
    permissions = authority.get("permissions", {})
    if set(permissions) != EXACT_PERMISSION_KEYS or any(value is not False for value in permissions.values()):
        raise RuntimeError("F2A authority is not research-only")
    return authority


def _public_from_private(private: dict, private_body: bytes) -> dict:
    candidates = {
        factor: {
            **payload["summary"],
            "mean_candidate_one_way_turnover": payload["mean_candidate_one_way_turnover"],
            "mean_comparator_one_way_turnover": payload["mean_comparator_one_way_turnover"],
            "mean_active_share": payload["mean_active_share"],
            "mean_position_count": payload["mean_position_count"],
            "content_sanity": payload["content_sanity"],
        }
        for factor, payload in private["candidates"].items()
    }
    return {
        "schema_version": "4.0",
        "artifact": "d5_factor_satellite_f2a_us_pit_public_result",
        "as_of_date": "2026-08-16",
        "span": private["span"],
        "common_month_count": private["common_month_count"],
        "candidates": candidates,
        "private_result_sha256": hashlib.sha256(private_body).hexdigest(),
        "bound_sha256": private["bound_sha256"],
        "claim_boundary": "US_PIT_SECTOR_UNCONSTRAINED_FALSIFICATION_ONLY_NOT_AVWC_IS3R_OR_GLOBAL_PERFORMANCE",
        "limitations": [
            "US equities only",
            "sector-unconstrained because historical sector classifications are unavailable",
            "factor-class reconstruction, not exact investable-product returns",
            "scaled dose diagnostics are not complete portfolio returns",
        ],
        "authority": private["authority"],
    }


def _publish_only() -> int:
    authority = _validate_authority()
    if PUBLIC_RESULT.exists():
        raise RuntimeError("public result already exists")
    body = PRIVATE_RESULT.read_bytes()
    if body != _canonical(json.loads(body)):
        raise RuntimeError("private result is not canonical")
    expected_seal = {
        "artifact": "d5_factor_satellite_f2a_us_pit_private_seal",
        "authority_sha256": _sha(AUTHORITY),
        "private_result_sha256": hashlib.sha256(body).hexdigest(),
        "schema_version": "4.0",
    }
    if json.loads(PRIVATE_SEAL.read_text(encoding="ascii")) != expected_seal:
        raise RuntimeError("private result seal mismatch")
    private = json.loads(body)
    if private.get("bound_sha256") != authority["bound_sha256"] or private.get("authority") != authority["permissions"]:
        raise RuntimeError("private result authority mismatch")
    _atomic_write_once(PUBLIC_RESULT, json.dumps(_public_from_private(private, body), indent=2,
                                                 sort_keys=True).encode("ascii") + b"\n", 0o644)
    return 0


def _claim_execution() -> None:
    PRIVATE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(PRIVATE_ROOT, 0o700)
    os.mkdir(CLAIM, mode=0o700)


def _monthly_anchors(lo: str, maturity_date: date) -> list[str]:
    out = []
    y, m = int(lo[:4]), int(lo[5:7])
    while True:
        anchor = date(y, m, 2)
        if anchor + timedelta(days=37) > maturity_date:
            return out
        out.append(anchor.isoformat())
        m += 1
        if m > 12:
            m, y = 1, y + 1


def _sanity(values: list[float]) -> dict:
    return {
        "first_3": values[:3], "last_3": values[-3:],
        "minimum": min(values), "maximum": max(values),
        "negative_count": sum(value < 0 for value in values),
        "zero_count": sum(value == 0 for value in values),
        "positive_count": sum(value > 0 for value in values),
        "units": "decimal monthly active return after modelled cost and fee differential",
    }


def main() -> int:
    if "--publish-only" in sys.argv:
        return _publish_only()
    authority = _validate_authority()
    if PRIVATE_RESULT.exists() or PUBLIC_RESULT.exists():
        raise RuntimeError("F2A one-shot output already exists")
    _claim_execution()

    sys.path.insert(0, str(REPO_ROOT / "services/api"))
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / "services/.env", override=False)
    from app.db import get_engine
    from app.fund_policy.d5_factor_satellite_f2a_us_pit import (
        FACTOR_FIELDS, attach_outcomes, construct_weights, dose_diagnostics,
        one_way_turnover, score_common_universe, summarize_series,
    )
    from app.fund_policy.d5_factor_satellite_f2a_us_pit_data import build_chunk

    anchors = _monthly_anchors("2005-01", date.today())
    detail = {factor: {} for factor in FACTOR_FIELDS}
    for offset in range(0, len(anchors), 12):
        chunk = anchors[offset:offset + 12]
        with get_engine().connect() as connection:
            cells = build_chunk(connection, chunk)
        for anchor in chunk:
            raw = cells[anchor]
            scored = score_common_universe(raw)
            outcomes = {str(row["ticker"]): row.get("realized") for row in raw}
            fills = {str(row["ticker"]) for row in raw if row.get("execution_eligible") is True}
            for factor in FACTOR_FIELDS:
                weights = construct_weights(scored, factor)
                resolved = attach_outcomes(weights, outcomes, fills) if weights else None
                if resolved is not None:
                    detail[factor][anchor] = resolved
        print(f"completed through {chunk[-1]}", flush=True)

    common = sorted(set.intersection(*(set(value) for value in detail.values())))
    if len(common) < 24:
        raise RuntimeError("insufficient common PIT anchors")
    private_candidates = {}
    for factor, rows in detail.items():
        previous_candidate = previous_benchmark = None
        gross, cost_differentials = [], []
        candidate_turnover, benchmark_turnover, active_share, positions = [], [], [], []
        for anchor in common:
            item = rows[anchor]
            candidate, benchmark = item["candidate_weights"], item["benchmark_weights"]
            c_turn = one_way_turnover(previous_candidate, candidate)
            b_turn = one_way_turnover(previous_benchmark, benchmark)
            gross.append(item["gross_active_return"])
            cost_differentials.append((c_turn - b_turn) * 15.0 / 10_000)
            candidate_turnover.append(c_turn)
            benchmark_turnover.append(b_turn)
            active_share.append(item["active_share"])
            positions.append(item["position_count"])
            previous_candidate, previous_benchmark = candidate, benchmark
        summary = summarize_series(gross, cost_differentials, factor_class=factor)
        private_candidates[factor] = {
            "summary": {key: value for key, value in summary.items() if key != "net_active_series"},
            "months": common,
            "gross_active_returns": gross,
            "cost_differentials": cost_differentials,
            "net_active_returns": summary["net_active_series"],
            "dose_diagnostics": dose_diagnostics(summary["net_active_series"]),
            "mean_candidate_one_way_turnover": sum(candidate_turnover[1:]) / len(candidate_turnover[1:]),
            "mean_comparator_one_way_turnover": sum(benchmark_turnover[1:]) / len(benchmark_turnover[1:]),
            "mean_active_share": sum(active_share) / len(active_share),
            "mean_position_count": sum(positions) / len(positions),
            "content_sanity": _sanity(summary["net_active_series"]),
        }
    private = {
        "schema_version": "4.0",
        "artifact": "d5_factor_satellite_f2a_us_pit_private_result",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "span": f"{common[0]}..{common[-1]}",
        "common_month_count": len(common),
        "candidates": private_candidates,
        "bound_sha256": authority["bound_sha256"],
        "authority": authority["permissions"],
    }
    private_body = _canonical(private)
    _atomic_write_once(PRIVATE_RESULT, private_body, 0o600)
    seal = {
        "artifact": "d5_factor_satellite_f2a_us_pit_private_seal",
        "authority_sha256": _sha(AUTHORITY),
        "private_result_sha256": hashlib.sha256(private_body).hexdigest(),
        "schema_version": "4.0",
    }
    _atomic_write_once(PRIVATE_SEAL, _canonical(seal), 0o600)
    public = _public_from_private(private, private_body)
    _atomic_write_once(PUBLIC_RESULT, json.dumps(public, indent=2, sort_keys=True).encode("ascii") + b"\n", 0o644)
    print(json.dumps(public, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
