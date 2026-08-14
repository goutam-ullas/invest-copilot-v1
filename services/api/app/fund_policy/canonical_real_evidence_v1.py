"""Deterministic construction of canonical Stage 4 outcome and prior inputs."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import io
import json
from pathlib import Path
from typing import Any, Iterable, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CONTRACT_PATH = REPO_ROOT / "docs/fund/stage4-canonical-real-evidence-contract-v1-2026-08-08.json"
CONTRACT_SHA256 = "f942966c2db2e5a2b68a7efd39006ea3c446bd257685bc68c0ddad54ec023ac1"
SLEEVE_ORDER = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
USD_SLEEVES = {"global_public_equity", "gold"}
MIN_PRIOR_MONTHS = 60


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in items:
            if key in value:
                raise ValueError(f"duplicate JSON key: {key}")
            value[key] = item
        return value

    value = json.loads(
        raw.decode("ascii"),
        object_pairs_hook=pairs,
        parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)),
    )
    if not isinstance(value, dict):
        raise ValueError("JSON object required")
    return value


def load_and_validate_contract(
    path: Path = DEFAULT_CONTRACT_PATH, *, repo_root: Path = REPO_ROOT
) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if _sha256(raw) != CONTRACT_SHA256:
        raise ValueError("canonical evidence contract exact bytes differ")
    payload = _strict_json(raw)
    if (
        payload.get("schema_version"),
        payload.get("artifact"),
        payload.get("owner_profile_id"),
    ) != (
        "1.0",
        "stage4_canonical_real_evidence_contract_v1",
        "pilot_project_owner_personal_fund",
    ):
        raise ValueError("canonical evidence contract identity differs")
    if tuple(payload["joint_panel_rules"]["sleeve_order"]) != SLEEVE_ORDER:
        raise ValueError("canonical sleeve order differs")
    if payload["forward_prior_input_rules"]["minimum_history_months"] != MIN_PRIOR_MONTHS:
        raise ValueError("forward prior minimum history differs")
    for binding in payload["bindings"].values():
        bound = repo_root / binding["path"]
        if _sha256(bound.read_bytes()) != binding["sha256"]:
            raise ValueError("canonical evidence binding differs")
    if set(payload["source_payloads"]) != set(SLEEVE_ORDER):
        raise ValueError("canonical source inventory differs")
    for source in payload["source_payloads"].values():
        bound = repo_root / source["path"]
        if _sha256(bound.read_bytes()) != source["sha256"]:
            raise ValueError("canonical source payload differs")
    authority = payload["authority"]
    if not all(
        authority[key] is True
        for key in (
            "canonical_private_input_construction_authorized",
            "canonical_private_return_recomputation_authorized",
            "forward_prior_information_set_construction_authorized",
        )
    ):
        raise ValueError("canonical construction authority missing")
    if any(
        authority[key] is not False
        for key in (
            "real_evidence_consumption_for_inference_authorized",
            "expected_return_or_covariance_estimation_authorized",
            "optimizer_execution_authorized",
            "active_inference_authorized",
            "empirical_candidate_selection_authorized",
            "policy_weights_approved",
            "allocation_authorized",
            "capital_deployment_authorized",
            "orders_authorized",
            "trades_authorized",
        )
    ):
        raise ValueError("downstream authority opened")
    return payload


def _decimal(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("non-decimal source value") from exc
    if not value.is_finite() or value <= 0:
        raise ValueError("source values must be finite and positive")
    return value


def parse_level_csv(raw: bytes) -> dict[date, Decimal]:
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError("level CSV must be ASCII") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames != ["date", "value"]:
        raise ValueError("level CSV schema differs")
    rows: dict[date, Decimal] = {}
    for row in reader:
        observed = date.fromisoformat(row["date"])
        if observed in rows:
            raise ValueError("duplicate source date")
        rows[observed] = _decimal(row["value"])
    if not rows:
        raise ValueError("empty source history")
    return rows


def _month_end(observed: date) -> date:
    next_month = date(observed.year + (observed.month == 12), 1 if observed.month == 12 else observed.month + 1, 1)
    return next_month - timedelta(days=1)


def _consecutive(left: date, right: date) -> bool:
    return (right.year * 12 + right.month) - (left.year * 12 + left.month) == 1


def _text(value: Decimal) -> str:
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def build_joint_evidence(
    source_levels: Mapping[str, Mapping[date, Decimal]],
    fx_levels: Mapping[date, Decimal],
) -> Mapping[str, Any]:
    if tuple(source_levels) != SLEEVE_ORDER:
        raise ValueError("source level order differs")
    if not fx_levels:
        raise ValueError("empty FX snapshot")
    common_dates = set(fx_levels)
    for sleeve in SLEEVE_ORDER:
        common_dates.intersection_update(source_levels[sleeve])
    monthly: dict[tuple[int, int], list[date]] = {}
    for observed in sorted(common_dates):
        end = _month_end(observed)
        if end <= date(2026, 7, 31) and 0 <= (end - observed).days <= 7:
            monthly.setdefault((observed.year, observed.month), []).append(observed)
    anchors = [dates[-1] for _, dates in sorted(monthly.items())]
    level_rows: list[dict[str, str]] = []
    with localcontext() as context:
        context.prec = 50
        for observed in anchors:
            row = {"month_end": _month_end(observed).isoformat(), "anchor_date": observed.isoformat()}
            for sleeve in SLEEVE_ORDER:
                level = source_levels[sleeve][observed]
                translated = level / fx_levels[observed] if sleeve in USD_SLEEVES else level
                row[sleeve] = _text(translated)
            level_rows.append(row)

        return_rows: list[dict[str, str]] = []
        abstentions: list[dict[str, str]] = []
        for prior, current in zip(level_rows, level_rows[1:]):
            prior_month = date.fromisoformat(prior["month_end"])
            current_month = date.fromisoformat(current["month_end"])
            if not _consecutive(prior_month, current_month):
                abstentions.append(
                    {
                        "prior_month": prior["month_end"],
                        "current_month": current["month_end"],
                        "reason": "nonconsecutive_joint_anchor_months",
                    }
                )
                continue
            row = {
                "month_end": current["month_end"],
                "prior_anchor_date": prior["anchor_date"],
                "current_anchor_date": current["anchor_date"],
            }
            for sleeve in SLEEVE_ORDER:
                row[sleeve] = _text(Decimal(current[sleeve]) / Decimal(prior[sleeve]) - Decimal(1))
            return_rows.append(row)

    prior_ledger: list[dict[str, Any]] = []
    for index in range(MIN_PRIOR_MONTHS, len(return_rows)):
        prior_rows = return_rows[:index]
        prior_ledger.append(
            {
                "origin_month": return_rows[index]["month_end"],
                "prior_start_month": prior_rows[0]["month_end"],
                "prior_end_month": prior_rows[-1]["month_end"],
                "prior_row_count": len(prior_rows),
                "prior_rows_sha256": _sha256(_canonical(prior_rows)),
            }
        )
    replay = {
        "anchor_dates": [row["anchor_date"] for row in level_rows],
        "level_rows_sha256": _sha256(_canonical(level_rows)),
        "return_rows_sha256": _sha256(_canonical(return_rows)),
        "prior_ledger_sha256": _sha256(_canonical(prior_ledger)),
        "abstention_ledger_sha256": _sha256(_canonical(abstentions)),
    }
    return {
        "level_rows": level_rows,
        "return_rows": return_rows,
        "forward_prior_ledger": prior_ledger,
        "abstentions": abstentions,
        "replay": replay,
    }


def csv_bytes(rows: Iterable[Mapping[str, Any]], fieldnames: tuple[str, ...]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("ascii")
