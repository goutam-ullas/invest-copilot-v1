"""Run the single preregistered D4 deep-history research attempt."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import openpyxl


REPO_ROOT = Path(__file__).resolve().parents[3]
ATTEMPT_ID = "d4-deep-history-20260815-v4"
SOURCE_ADMISSION = REPO_ROOT / "docs/fund/d4-final-source-admission-disposition-2026-08-15.md"
SOURCE_ADMISSION_SHA = "2814afa4f4a910ac50e1dc552e9a95b4a46fd5ea7c29a4d7b737ff7fcb90298f"
PREREGISTRATION = REPO_ROOT / "docs/fund/d4-deep-history-outcome-preregistration-2026-08-15.md"
PREREGISTRATION_SHA = "663f1ad2cf980d0d192a54ca9c2d2eace04e6749b044a1fdf7b0805c214add80"
ECONOMIC_CONTRACT = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v3-successor-owner-decision-request-2026-08-15.md"
ECONOMIC_CONTRACT_SHA = "1efcdd877592a490bcd038621d844ffa0e6b6e190b792f05d07979fe95afb58a"
REQUEST = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v4-successor-owner-decision-request-2026-08-15.md"
REQUEST_SHA = "1e70f856f6a8c8d0410a5c6d3f204a4e791e4f727a4552ba2a6360d4d225304c"
REQUEST_REVIEW = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v4-successor-owner-decision-request-independent-review-2026-08-15.md"
REQUEST_REVIEW_SHA = "eabfd02a0c1648666acc26af74ab55eab41eedb9bb59846e9d7288c150faebe1"
ACCEPTANCE = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v4-owner-acceptance-2026-08-15.json"
ACCEPTANCE_SHA = "3cb1965d2b0703cba158ad6d877036334626de39004b8fdb4bd06749de7c6a8f"
V3_PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v3-public-receipt-2026-08-15.json"
V3_PUBLIC_RECEIPT_SHA = "d7bea1af9fdeb4e7eb0f57a32ba88fb37cae29a49d0a0b53976ec76522010333"
V3_TERMINAL_RESULT = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v3-terminal-result-2026-08-15.md"
V3_TERMINAL_RESULT_SHA = "a09b18cfa05acea93c5870106cfa2232c91ac32f4696e46aed3535b622079101"
V3_TERMINAL_REVIEW = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v3-terminal-independent-review-2026-08-15.md"
V3_TERMINAL_REVIEW_SHA = "51c3cdbc00c60ea15aa28c5374ee2aa35095fad1c01abac9df8d2ef420d132ec"
V1_RECEIPT = REPO_ROOT / "docs/fund/d4-deep-history-outcome-public-receipt-2026-08-15.json"
V1_RECEIPT_SHA = "836b8ddd0a094f476a9d2790d64e00deb41d646579666ce9dd386379138d4b52"
V2_DISPOSITION = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v2-preexecution-disposition-2026-08-15.md"
V2_DISPOSITION_SHA = "caf11e27214d1f7bfb2413e5077ae78bdbb2d2eb43f9bd93e845a7e6bf2756ca"
CONTENT_SANITY = REPO_ROOT / "docs/fund/d4-source-content-sanity-v1-2026-08-15.md"
CONTENT_SANITY_SHA = "e5a98ed0d19e036cd5f1dba75c748d2932fe552acf3b5758aef68cb7677ccc7e"
CONTENT_SANITY_REVIEW = REPO_ROOT / "docs/fund/d4-source-content-sanity-v1-independent-review-2026-08-15.md"
CONTENT_SANITY_REVIEW_SHA = "646b1460cfc5a1076bd356544bfe28fc72aaca76ac4bfff9d2be6b275c5b5ba1"
CONVENTION_GATE = REPO_ROOT / "docs/fund/d4-return-convention-reconciliation-gate-2026-08-15.md"
CONVENTION_GATE_SHA = "9900bba934ae4355afcc5120605adf1c0495618e6528c7eca9ae2c2f952bd0dd"
CONVENTION_GATE_REVIEW = REPO_ROOT / "docs/fund/d4-return-convention-reconciliation-gate-independent-review-2026-08-15.md"
CONVENTION_GATE_REVIEW_SHA = "d1e36f22baff923a1e2cc7e632ab495ea5996a41a9054536feef50a648ec5c9b"
PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-deep-history-outcome-v4"
MARKER = PRIVATE_ROOT / "attempt-consumed.json"
PRIVATE_RESULT = PRIVATE_ROOT / "result.json"
PRIVATE_RECEIPT = PRIVATE_ROOT / "terminal-receipt.json"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v4-public-receipt-2026-08-15.json"
PUBLIC_MEMO = REPO_ROOT / "docs/fund/d4-deep-history-outcome-v4-result-2026-08-15.md"

SOURCE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
SOURCES = {
    "jst": (SOURCE_ROOT / "d4-source-data/jst-d4-normalized.csv", "8de594b800238c293d3fb3b0d60f70d811e1181e68d1bd2f00ceb1fb842c79fc"),
    "ken_french": (SOURCE_ROOT / "d4-source-data/ken-french-d4-normalized.csv", "08804b144f9dc8a063534dfb5f46f1de284a524b91e1bc2451bc3b23fffbb544"),
    "aqr": (SOURCE_ROOT / "d4-extended-sources-v1/aqr_commodities/commodities-long-run-monthly.xlsx", "eeb89c65fa7dca2bfbbebb7af2cbecade7b470d6a4da52883e9413a162b5fe75"),
    "world_bank_gold": (SOURCE_ROOT / "d4-extended-sources-v1/world_bank_gold/CMO-Historical-Data-Monthly.xlsx", "bd89b83eeceadaecb803018c104f76b316d2df3fae28ef7afde48021100c7e11"),
    "eonia": (SOURCE_ROOT / "d4-extended-sources-v1/ecb_cash/eonia.csv", "d62ee2b5c3e349d69bbc2eb9237651d31c7fdfd6ccc12694085231348ded384f"),
    "estr": (SOURCE_ROOT / "d4-source-continuation-v1/ecb_cash/estr.csv", "c60b74e9013aa2d409d75360cfb2668b4a5d8508e42763b61999f074d7fcafde"),
    "estr_index": (SOURCE_ROOT / "d4-source-continuation-v1/ecb_cash/estr-index.csv", "9e7684cc3cc7b314fc1eadea8e469e3db1bc9038604afb822876cf86c4cce512"),
    "jst_documentation": (SOURCE_ROOT / "d4-source-data/RORE_documentation.pdf", "4305c9f4b7d35c1477ab2ece483654043fb29189233b3e8581842af5c6e19ac8"),
}
COMPARATORS = {
    "A0_bill_rate_proxy": (0.0, 0.0, 1.0),
    "A1_defensive": (0.25, 0.50, 0.25),
    "A2_balanced": (0.50, 0.40, 0.10),
    "A3_growth": (0.75, 0.20, 0.05),
    "A4_equity": (1.0, 0.0, 0.0),
}
EPISODES = {
    "BOND_SHOCK_1994": tuple(range(1994, 1995)),
    "DEFLATION_1931": tuple(range(1930, 1933)),
    "POSTWAR_INFLATION_1946_48": tuple(range(1946, 1949)),
    "STAGFLATION_1973_74": tuple(range(1973, 1975)),
}
DISCLAIMERS = [
    "NON_PIT_DISCOVERY_STRESS_ONLY",
    "NO_EXACT_SIX_SLEEVE_BACKTEST",
    "NO_ALLOCATION_OR_TRADING_AUTHORITY",
]


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sha256_path(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_json(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def atomic_write(path: Path, body: bytes, mode: int = 0o600) -> None:
    if path.exists():
        raise FileExistsError(f"governed output exists: {path.name}")
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb", closefd=False) as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.close(descriptor)
    try:
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _finite(value: str | float | int | None) -> float | None:
    if value is None or value == "":
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite economic value")
    return number


def _validate_contract() -> str:
    for path, expected in (
        (SOURCE_ADMISSION, SOURCE_ADMISSION_SHA),
        (PREREGISTRATION, PREREGISTRATION_SHA),
        (ECONOMIC_CONTRACT, ECONOMIC_CONTRACT_SHA),
        (REQUEST, REQUEST_SHA),
        (REQUEST_REVIEW, REQUEST_REVIEW_SHA),
        (ACCEPTANCE, ACCEPTANCE_SHA),
        (V3_PUBLIC_RECEIPT, V3_PUBLIC_RECEIPT_SHA),
        (V3_TERMINAL_RESULT, V3_TERMINAL_RESULT_SHA),
        (V3_TERMINAL_REVIEW, V3_TERMINAL_REVIEW_SHA),
        (V1_RECEIPT, V1_RECEIPT_SHA),
        (V2_DISPOSITION, V2_DISPOSITION_SHA),
        (CONTENT_SANITY, CONTENT_SANITY_SHA),
        (CONTENT_SANITY_REVIEW, CONTENT_SANITY_REVIEW_SHA),
        (CONVENTION_GATE, CONVENTION_GATE_SHA),
        (CONVENTION_GATE_REVIEW, CONVENTION_GATE_REVIEW_SHA),
    ):
        if sha256_path(path) != expected:
            raise ValueError(f"contract hash differs: {path.name}")
    acceptance = json.loads(ACCEPTANCE.read_text())
    if (
        acceptance.get("accepted_request", {}).get("sha256") != REQUEST_SHA
        or acceptance.get("accepted_independent_review", {}).get("sha256") != REQUEST_REVIEW_SHA
        or acceptance.get("owner_statement") != "accepted"
    ):
        raise ValueError("exact owner acceptance required")
    authority = acceptance.get("authorization")
    expected_true = {
        "v4_runner_and_test_implementation", "synthetic_adversarial_testing",
        "independent_exact_hash_implementation_review",
        "one_v4_historical_research_attempt_after_clean_review",
    }
    if not isinstance(authority, dict) or any(authority.get(key) is not True for key in expected_true):
        raise ValueError("required research authority is absent")
    if any(value is not False for key, value in authority.items() if key not in expected_true):
        raise ValueError("owner acceptance grants unexpected authority")
    return sha256_path(Path(__file__).resolve())


def _create_marker(runner_sha: str) -> None:
    if PRIVATE_ROOT.exists() or PUBLIC_RECEIPT.exists() or PUBLIC_MEMO.exists():
        raise FileExistsError("D4 governed output already exists; retry prohibited")
    os.mkdir(PRIVATE_ROOT, 0o700)
    os.chmod(PRIVATE_ROOT, 0o700)
    if (PRIVATE_ROOT.stat().st_mode & 0o777) != 0o700:
        raise PermissionError("private output root mode differs")
    marker = {
        "schema_version": "1.0",
        "artifact": "d4_deep_history_attempt_marker",
        "attempt_id": ATTEMPT_ID,
        "status": "consumed_before_input_open",
        "consumed_at": datetime.now(timezone.utc).isoformat(),
        "runner_sha256": runner_sha,
        "source_admission_sha256": SOURCE_ADMISSION_SHA,
        "preregistration_sha256": PREREGISTRATION_SHA,
        "owner_acceptance_sha256": ACCEPTANCE_SHA,
        "request_review_sha256": REQUEST_REVIEW_SHA,
        "economic_contract_sha256": ECONOMIC_CONTRACT_SHA,
        "v3_terminal_public_receipt_sha256": V3_PUBLIC_RECEIPT_SHA,
        "v3_terminal_result_sha256": V3_TERMINAL_RESULT_SHA,
        "v3_terminal_review_sha256": V3_TERMINAL_REVIEW_SHA,
        "v1_terminal_public_receipt_sha256": V1_RECEIPT_SHA,
        "v2_preexecution_disposition_sha256": V2_DISPOSITION_SHA,
        "content_sanity_sha256": CONTENT_SANITY_SHA,
        "content_sanity_review_sha256": CONTENT_SANITY_REVIEW_SHA,
        "return_convention_gate_sha256": CONVENTION_GATE_SHA,
        "return_convention_gate_review_sha256": CONVENTION_GATE_REVIEW_SHA,
    }
    descriptor = os.open(MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        body = canonical_json(marker)
        os.write(descriptor, body)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if (MARKER.stat().st_mode & 0o777) != 0o600:
        raise PermissionError("attempt marker mode differs")
    directory = os.open(PRIVATE_ROOT, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _bound_body(source_id: str) -> bytes:
    path, expected = SOURCES[source_id]
    body = path.read_bytes()
    if sha256_bytes(body) != expected:
        raise ValueError(f"{source_id} source hash differs")
    return body


def load_jst(body: bytes) -> dict[str, dict[int, dict[str, float | None]]]:
    reader = csv.DictReader(io.StringIO(body.decode("ascii")))
    if reader.fieldnames != ["iso", "year", "eq_tr", "bond_tr", "bill_rate", "cpi"]:
        raise ValueError("JST normalized schema differs")
    countries: dict[str, dict[int, dict[str, float | None]]] = defaultdict(dict)
    for row in reader:
        iso, year = row["iso"], int(row["year"])
        if not iso or year in countries[iso]:
            raise ValueError("JST duplicate or empty country-year")
        values = {key: _finite(row[key]) for key in ("eq_tr", "bond_tr", "bill_rate", "cpi")}
        if values["cpi"] is not None and values["cpi"] <= 0:
            raise ValueError("JST CPI is nonpositive")
        for key in ("eq_tr", "bond_tr"):
            if values[key] is not None and values[key] <= -1:
                raise ValueError("JST return is at or below -100 percent")
        if values["bill_rate"] is not None and values["bill_rate"] <= -1:
            raise ValueError("JST bill-rate proxy is at or below -100 percent")
        countries[iso][year] = values
    if len(countries) != 18 or sum(len(rows) for rows in countries.values()) != 2718:
        raise ValueError("JST normalized coverage differs")
    return dict(sorted(countries.items()))


def build_panel_a(countries: dict[str, dict[int, dict[str, float | None]]]) -> tuple[dict[str, dict[int, dict[str, float]]], dict[str, dict[int, dict[str, float]]]]:
    common: dict[str, dict[int, dict[str, float]]] = {}
    assets: dict[str, dict[int, dict[str, float]]] = {}
    for iso, raw in countries.items():
        common_rows: dict[int, dict[str, float]] = {}
        asset_rows: dict[int, dict[str, float]] = {}
        for year in sorted(raw):
            previous = raw.get(year - 1)
            current = raw[year]
            if not previous or previous["cpi"] is None or current["cpi"] is None:
                continue
            inflation = float(current["cpi"]) / float(previous["cpi"]) - 1.0
            if inflation <= -1 or not math.isfinite(inflation):
                raise ValueError("JST inflation is invalid")
            row: dict[str, float] = {"inflation": inflation}
            if current["eq_tr"] is not None:
                row["equity"] = float(current["eq_tr"])
            if current["bond_tr"] is not None:
                row["bond"] = float(current["bond_tr"])
            if current["bill_rate"] is not None:
                row["bill_rate_proxy"] = float(current["bill_rate"])
            asset_rows[year] = row
            if {"equity", "bond", "bill_rate_proxy"}.issubset(row):
                full = dict(row)
                for name, weights in COMPARATORS.items():
                    full[name] = weights[0] * row["equity"] + weights[1] * row["bond"] + weights[2] * row["bill_rate_proxy"]
                common_rows[year] = full
        common[iso] = common_rows
        assets[iso] = asset_rows
    return common, assets


def compound(values: Iterable[float]) -> float:
    wealth = 1.0
    for value in values:
        if not math.isfinite(value) or value <= -1:
            raise ValueError("invalid return in compound calculation")
        wealth *= 1.0 + value
    return wealth - 1.0


def maximum_drawdown(values: Iterable[float]) -> float:
    wealth = peak = 1.0
    deepest = 0.0
    for value in values:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        deepest = min(deepest, wealth / peak - 1.0)
    return deepest


def numeric_summary(values: list[float]) -> dict[str, float | int | None]:
    clean = np.asarray([value for value in values if math.isfinite(value)], dtype=float)
    if not len(clean):
        return {"count": 0, "minimum": None, "p25": None, "median": None, "p75": None, "maximum": None}
    return {
        "count": int(len(clean)),
        "minimum": float(np.min(clean)),
        "p25": float(np.quantile(clean, 0.25, method="linear")),
        "median": float(np.quantile(clean, 0.50, method="linear")),
        "p75": float(np.quantile(clean, 0.75, method="linear")),
        "maximum": float(np.max(clean)),
    }


def seven_year_windows(common: dict[str, dict[int, dict[str, float]]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for iso, rows in sorted(common.items()):
        years = sorted(rows)
        for index in range(len(years) - 6):
            window = years[index:index + 7]
            if window != list(range(window[0], window[0] + 7)):
                continue
            inflation_wealth = math.prod(1.0 + rows[year]["inflation"] for year in window)
            bill_wealth = math.prod(1.0 + rows[year]["bill_rate_proxy"] for year in window)
            for comparator in sorted(COMPARATORS):
                portfolio_wealth = math.prod(1.0 + rows[year][comparator] for year in window)
                output.append({
                    "country": iso,
                    "start_year": window[0],
                    "end_year": window[-1],
                    "comparator": comparator,
                    "portfolio_wealth": portfolio_wealth,
                    "inflation_wealth": inflation_wealth,
                    "bill_rate_proxy_wealth": bill_wealth,
                    "INFLATION_PLUS_3_SUCCESS": portfolio_wealth >= inflation_wealth * (1.03 ** 7),
                    "BILL_RATE_PROXY_PLUS_2_5_SUCCESS": portfolio_wealth >= bill_wealth * (1.025 ** 7),
                })
    return output


def _pair_seed(comparator: str, hurdle: str) -> int:
    body = f"20260815|{comparator}|{hurdle}".encode("ascii")
    return int.from_bytes(hashlib.sha256(body).digest()[:8], "big")


def bootstrap_interval(entries: list[dict[str, Any]], comparator: str, hurdle: str, replicates: int = 10_000) -> dict[str, Any]:
    by_country: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        if entry["comparator"] == comparator:
            by_country[entry["country"]].append(entry)
    countries = sorted(country for country, rows in by_country.items() if len(rows) >= 30)
    if len(countries) < 5:
        return {"status": "INSUFFICIENT_HISTORY", "eligible_countries": countries, "finite_replicates": 0, "interval": None}
    lookup = {country: {row["end_year"]: bool(row[hurdle]) for row in by_country[country]} for country in countries}
    endings = sorted({year for country in countries for year in lookup[country]})
    if len(endings) < 20:
        return {"status": "INSUFFICIENT_HISTORY", "eligible_countries": countries, "finite_replicates": 0, "interval": None}
    minimum, maximum = min(endings), max(endings)
    span = maximum - minimum + 1
    block_starts = list(range(minimum, maximum - 8))
    if len(block_starts) < 2:
        return {"status": "INSUFFICIENT_HISTORY", "eligible_countries": countries, "finite_replicates": 0, "interval": None}
    rng = np.random.Generator(np.random.PCG64(_pair_seed(comparator, hurdle)))
    results: list[float] = []
    block_count = math.ceil(span / 10)
    for _ in range(replicates):
        country_indices = rng.integers(0, len(countries), size=len(countries))
        block_indices = rng.integers(0, len(block_starts), size=block_count)
        year_tokens: list[int] = []
        for block_index in block_indices:
            start = block_starts[int(block_index)]
            year_tokens.extend(range(start, start + 10))
        multiplicity = Counter(year_tokens[:span])
        slot_rates: list[float] = []
        for country_index in country_indices:
            country_lookup = lookup[countries[int(country_index)]]
            numerator = denominator = 0
            for year, count in multiplicity.items():
                if year in country_lookup:
                    denominator += count
                    numerator += count * int(country_lookup[year])
            if denominator:
                slot_rates.append(numerator / denominator)
        if len(slot_rates) >= 5:
            results.append(float(np.mean(slot_rates)))
    interval = None
    status = "INSUFFICIENT_FINITE_REPLICATES"
    if len(results) >= 9500:
        interval = [float(np.quantile(results, 0.025, method="linear")), float(np.quantile(results, 0.975, method="linear"))]
        status = "AVAILABLE"
    return {"status": status, "eligible_countries": countries, "finite_replicates": len(results), "interval": interval}


def base_rates(entries: list[dict[str, Any]], bootstrap_replicates: int = 10_000) -> dict[str, Any]:
    output: dict[str, Any] = {}
    grouped: dict[tuple[str, int, int], list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        grouped[(entry["country"], entry["start_year"], entry["end_year"])].append(entry)
    any_entries = []
    for (country, start_year, end_year), rows in sorted(grouped.items()):
        if len(rows) != len(COMPARATORS):
            raise ValueError("frozen comparator window is incomplete")
        any_entries.append({
            "country": country,
            "start_year": start_year,
            "end_year": end_year,
            "comparator": "ANY_FROZEN_COMPARATOR",
            "INFLATION_PLUS_3_SUCCESS": any(row["INFLATION_PLUS_3_SUCCESS"] for row in rows),
            "BILL_RATE_PROXY_PLUS_2_5_SUCCESS": any(row["BILL_RATE_PROXY_PLUS_2_5_SUCCESS"] for row in rows),
        })
    all_entries = [*entries, *any_entries]
    for comparator in [*sorted(COMPARATORS), "ANY_FROZEN_COMPARATOR"]:
        output[comparator] = {}
        comparator_entries = [entry for entry in all_entries if entry["comparator"] == comparator]
        by_country: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for entry in comparator_entries:
            by_country[entry["country"]].append(entry)
        for hurdle in ("BILL_RATE_PROXY_PLUS_2_5_SUCCESS", "INFLATION_PLUS_3_SUCCESS"):
            eligible = sorted(country for country, rows in by_country.items() if len(rows) >= 30)
            primary_country_rates = {country: sum(bool(row[hurdle]) for row in by_country[country]) / len(by_country[country]) for country in eligible}
            all_rates = {country: sum(bool(row[hurdle]) for row in rows) / len(rows) for country, rows in sorted(by_country.items()) if rows}
            primary = float(np.mean(list(primary_country_rates.values()))) if len(eligible) >= 5 else None
            primary_rows = [row for country in eligible for row in by_country[country]]
            bootstrap = bootstrap_interval(all_entries, comparator, hurdle, bootstrap_replicates)
            output[comparator][hurdle] = {
                "status": "AVAILABLE" if primary is not None else "INSUFFICIENT_HISTORY",
                "primary_equal_country_rate": primary,
                "primary_country_rates": primary_country_rates,
                "primary_window_count": sum(len(by_country[country]) for country in eligible),
                "primary_pooled_window_rate": (sum(bool(row[hurdle]) for row in primary_rows) / len(primary_rows)) if primary_rows else None,
                "all_contributors_sensitivity_equal_country_rate": float(np.mean(list(all_rates.values()))) if all_rates else None,
                "all_contributors_country_rates": all_rates,
                "bootstrap": bootstrap,
            }
    return output


def _contiguous_segments(rows: dict[int, float]) -> list[list[tuple[int, float]]]:
    segments: list[list[tuple[int, float]]] = []
    current: list[tuple[int, float]] = []
    for year, value in sorted(rows.items()):
        if current and year != current[-1][0] + 1:
            segments.append(current)
            current = []
        current.append((year, value))
    if current:
        segments.append(current)
    return segments


def exhaustive_metrics(rows: dict[int, float]) -> dict[str, Any]:
    worst: dict[int, tuple[float, int] | None] = {1: None, 2: None, 3: None}
    deepest = (0.0, None, None)
    longest_completed = (0, None, None)
    longest_including_censored = (0, None, None, False)
    for segment in _contiguous_segments(rows):
        for horizon in (1, 2, 3):
            for index in range(len(segment) - horizon + 1):
                value = compound(item[1] for item in segment[index:index + horizon])
                end = segment[index + horizon - 1][0]
                if worst[horizon] is None or value < worst[horizon][0] or (value == worst[horizon][0] and end < worst[horizon][1]):
                    worst[horizon] = (value, end)
        wealth = peak = 1.0
        peak_year = segment[0][0] - 1
        underwater_start: int | None = None
        underwater_peak_year: int | None = None
        for year, value in segment:
            wealth *= 1.0 + value
            drawdown = wealth / peak - 1.0
            if drawdown < deepest[0]:
                deepest = (drawdown, peak_year, year)
            if wealth < peak and underwater_start is None:
                underwater_start = year
                underwater_peak_year = peak_year
            if wealth >= peak:
                if underwater_start is not None:
                    duration = year - underwater_start
                    candidate = (duration, underwater_peak_year, year)
                    if duration > longest_completed[0] or (duration == longest_completed[0] and (underwater_peak_year or 0) < (longest_completed[1] or 10**9)):
                        longest_completed = candidate
                    if duration > longest_including_censored[0]:
                        longest_including_censored = (duration, underwater_peak_year, year, False)
                peak, peak_year = wealth, year
                underwater_start = underwater_peak_year = None
        if underwater_start is not None:
            duration = segment[-1][0] - underwater_start + 1
            if duration > longest_including_censored[0]:
                longest_including_censored = (duration, underwater_peak_year, None, True)
    return {
        "worst_1y": None if worst[1] is None else {"return": worst[1][0], "end_year": worst[1][1]},
        "worst_2y": None if worst[2] is None else {"return": worst[2][0], "end_year": worst[2][1]},
        "worst_3y": None if worst[3] is None else {"return": worst[3][0], "end_year": worst[3][1]},
        "deepest_drawdown": {"drawdown": deepest[0], "peak_year": deepest[1], "trough_year": deepest[2]},
        "longest_completed_recovery": {"duration_years": longest_completed[0], "peak_year": longest_completed[1], "recovery_year": longest_completed[2]},
        "longest_including_censored": {"duration_years": longest_including_censored[0], "peak_year": longest_including_censored[1], "recovery_year": longest_including_censored[2], "terminal_censored": longest_including_censored[3]},
    }


def episode_metrics(rows: dict[int, float], years: tuple[int, ...]) -> dict[str, Any] | None:
    if any(year not in rows for year in years):
        return None
    values = [rows[year] for year in years]
    return {
        "cumulative_return": compound(values),
        "worst_calendar_year_return": min(values),
        "maximum_drawdown": maximum_drawdown(values),
    }


def episode_recovery(rows: dict[int, float], years: tuple[int, ...]) -> dict[str, Any]:
    if any(year not in rows for year in years) or years[0] - 1 not in rows:
        return {"status": "INCOMPLETE_EPISODE_OR_PRIOR_YEAR"}
    segment = next((segment for segment in _contiguous_segments(rows) if years[0] - 1 in {item[0] for item in segment}), None)
    if segment is None or any(year not in {item[0] for item in segment} for year in years):
        return {"status": "INCOMPLETE_EPISODE_OR_PRIOR_YEAR"}
    wealth = peak = 1.0
    at_prior = False
    prior_wealth = None
    future: list[tuple[int, float]] = []
    for year, value in segment:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        if year == years[0] - 1:
            prior_wealth = wealth
            at_prior = math.isclose(wealth, peak, rel_tol=1e-12, abs_tol=1e-12)
        elif year >= years[0]:
            future.append((year, wealth))
    if not at_prior or prior_wealth is None:
        return {"status": "PREEXISTING_UNDERWATER"}
    episode_years = set(years)
    first_underwater = next((year for year, value in future if year in episode_years and value < prior_wealth), None)
    if first_underwater is None:
        return {"status": "NO_UNDERWATER_EPISODE", "duration_years": 0, "recovery_year": years[0]}
    recovery_year = next((year for year, value in future if year > first_underwater and value >= prior_wealth), None)
    if recovery_year is None:
        terminal_year = future[-1][0]
        return {"status": "TERMINAL_CENSORED", "duration_years": terminal_year - first_underwater + 1, "recovery_year": None}
    return {"status": "RECOVERED", "duration_years": recovery_year - first_underwater, "recovery_year": recovery_year}


def panel_a_stress(common: dict[str, dict[int, dict[str, float]]], assets: dict[str, dict[int, dict[str, float]]]) -> dict[str, Any]:
    private: dict[str, Any] = {"named_episodes": {}, "exhaustive": {}, "common_episode_country_sensitivity": {}}
    specifications = [
        ("equity__ASSET_SPECIFIC", "equity", assets),
        ("equity__COMMON_COMPARATOR", "equity", common),
        ("bond__ASSET_SPECIFIC", "bond", assets),
        ("bond__COMMON_COMPARATOR", "bond", common),
        ("bill_rate_proxy__COMMON_COMPARATOR", "bill_rate_proxy", common),
        *[(f"{name}__COMMON_COMPARATOR", name, common) for name in sorted(COMPARATORS)],
    ]
    for output_id, series_id, source in specifications:
        by_country = {iso: {year: row[series_id] for year, row in rows.items() if series_id in row} for iso, rows in source.items()}
        real_by_country = {
            iso: {year: (1.0 + value) / (1.0 + source[iso][year]["inflation"]) - 1.0 for year, value in values.items()}
            for iso, values in by_country.items()
        }
        private["exhaustive"][output_id] = {iso: exhaustive_metrics(values) for iso, values in sorted(by_country.items()) if values}
        private["named_episodes"][output_id] = {}
        for episode, years in sorted(EPISODES.items()):
            results = {}
            for iso, values in sorted(by_country.items()):
                metric = episode_metrics(values, years)
                real_metric = episode_metrics(real_by_country[iso], years)
                if metric is not None and real_metric is not None:
                    results[iso] = {**metric, "cumulative_real_return": real_metric["cumulative_return"], "recovery": episode_recovery(values, years)}
            excluded = sorted(set(by_country) - set(results))
            exclusion_reasons = {
                iso: [f"{year}:{series_id}_or_inflation_absent" for year in years if year not in by_country[iso] or year not in real_by_country[iso]]
                for iso in excluded
            }
            private["named_episodes"][output_id][episode] = {
                "country_results": results,
                "excluded_countries": excluded,
                "exclusion_reasons": exclusion_reasons,
            }
        episode_sets = [set(private["named_episodes"][output_id][episode]["country_results"]) for episode in sorted(EPISODES)]
        common_countries = sorted(set.intersection(*episode_sets)) if episode_sets else []
        private["common_episode_country_sensitivity"][output_id] = {
            "status": "AVAILABLE" if len(common_countries) >= 5 else "INSUFFICIENT_COMMON_EPISODE_SAMPLE",
            "countries": common_countries,
            "episode_statistics": {
                episode: {
                    "country_count": len(common_countries),
                    "cumulative_nominal_return": numeric_summary([
                        private["named_episodes"][output_id][episode]["country_results"][iso]["cumulative_return"] for iso in common_countries
                    ]),
                    "cumulative_real_return": numeric_summary([
                        private["named_episodes"][output_id][episode]["country_results"][iso]["cumulative_real_return"] for iso in common_countries
                    ]),
                    "maximum_drawdown": numeric_summary([
                        private["named_episodes"][output_id][episode]["country_results"][iso]["maximum_drawdown"] for iso in common_countries
                    ]),
                }
                for episode in sorted(EPISODES)
            } if len(common_countries) >= 5 else None,
        }
    return private


def _annualize_monthly(monthly: dict[tuple[int, int], float]) -> dict[int, float]:
    output: dict[int, float] = {}
    years = sorted({year for year, _ in monthly})
    for year in years:
        keys = [(year, month) for month in range(1, 13)]
        if all(key in monthly for key in keys):
            output[year] = compound(monthly[key] for key in keys)
    return output


def load_ken_french(body: bytes) -> dict[int, float]:
    reader = csv.DictReader(io.StringIO(body.decode("ascii")))
    if reader.fieldnames != ["month", "mkt_rf", "rf", "market_total_return"]:
        raise ValueError("Ken French normalized schema differs")
    monthly: dict[tuple[int, int], float] = {}
    for row in reader:
        year, month = (int(part) for part in row["month"].split("-"))
        market_excess = float(row["mkt_rf"])
        risk_free = float(row["rf"])
        value = float(row["market_total_return"])
        if not math.isclose(value, market_excess + risk_free, rel_tol=0.0, abs_tol=1e-12):
            raise ValueError("Ken French total return arithmetic differs")
        if (year, month) in monthly or not all(math.isfinite(item) for item in (market_excess, risk_free, value)) or value <= -1:
            raise ValueError("Ken French monthly value is invalid")
        monthly[(year, month)] = value
    if len(monthly) != 1200:
        raise ValueError("Ken French coverage differs")
    return _annualize_monthly(monthly)


def _parse_aqr_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("AQR month identity differs")


def load_aqr(path: Path) -> dict[int, float]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        sheet = workbook["Commodities for the Long Run"]
        if sheet.cell(11, 2).value != "Excess return of equal-weight commodities portfolio":
            raise ValueError("AQR selected series differs")
        monthly: dict[tuple[int, int], float] = {}
        for raw_date, raw_value in sheet.iter_rows(min_row=12, min_col=1, max_col=2, values_only=True):
            if raw_date is None and raw_value is None:
                continue
            parsed = _parse_aqr_date(raw_date)
            value = float(raw_value)
            key = (parsed.year, parsed.month)
            if key in monthly or not math.isfinite(value) or value <= -1:
                raise ValueError("AQR monthly excess return is invalid")
            monthly[key] = value
    finally:
        workbook.close()
    ordered = sorted(monthly)
    if len(ordered) != 1780 or ordered[0] != (1877, 2) or ordered[-1] != (2025, 5):
        raise ValueError("AQR coverage differs")
    for previous, current in zip(ordered, ordered[1:]):
        expected = (previous[0] + 1, 1) if previous[1] == 12 else (previous[0], previous[1] + 1)
        if current != expected:
            raise ValueError("AQR months are not consecutive")
    return _annualize_monthly(monthly)


def load_world_bank_gold(path: Path) -> dict[int, float]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        sheet = workbook["Monthly Prices"]
        columns = [cell.column for cell in sheet[5] if cell.value == "Gold"]
        if len(columns) != 1 or sheet.cell(6, columns[0]).value != "($/troy oz)":
            raise ValueError("World Bank gold identity differs")
        column = columns[0]
        levels: dict[tuple[int, int], float] = {}
        for row in sheet.iter_rows(min_row=7, min_col=1, max_col=column, values_only=True):
            if row[0] is None and row[column - 1] is None:
                continue
            token = row[0]
            if not isinstance(token, str) or len(token) != 7 or token[4] != "M":
                raise ValueError("World Bank month identity differs")
            key = (int(token[:4]), int(token[5:]))
            value = float(row[column - 1])
            if key in levels or not math.isfinite(value) or value <= 0:
                raise ValueError("World Bank gold value is invalid")
            levels[key] = value
    finally:
        workbook.close()
    if len(levels) != 780 or min(levels) != (1960, 1) or max(levels) != (2024, 12):
        raise ValueError("World Bank gold coverage differs")
    return annual_level_changes(levels)


def annual_level_changes(levels: dict[tuple[int, int], float]) -> dict[int, float]:
    output: dict[int, float] = {}
    for year in sorted({key[0] for key in levels}):
        required = [(year - 1, 12), *[(year, month) for month in range(1, 13)]]
        if all(key in levels for key in required):
            monthly = [levels[required[index]] / levels[required[index - 1]] - 1.0 for index in range(1, 13)]
            output[year] = compound(monthly)
    return output


def validate_ecb(eonia_body: bytes, estr_body: bytes, index_body: bytes) -> dict[str, Any]:
    def parse(body: bytes, key: str, unit_field: str, unit: str) -> list[tuple[date, float]]:
        rows = list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
        if not rows or {row["KEY"] for row in rows} != {key} or {row[unit_field] for row in rows} != {unit}:
            raise ValueError("ECB series identity differs")
        values = [(date.fromisoformat(row["TIME_PERIOD"]), float(row["OBS_VALUE"])) for row in rows]
        if [item[0] for item in values] != sorted({item[0] for item in values}) or any(not math.isfinite(item[1]) for item in values):
            raise ValueError("ECB observations are invalid")
        return values

    eonia = parse(eonia_body, "EON.D.EONIA_TO.RATE", "UNIT", "PC")
    estr = parse(estr_body, "EST.B.EU000A2X2A25.WT", "UNIT_MEASURE", "PC")
    index = parse(index_body, "EST.B.EU000A2QQF08.CI", "UNIT_MEASURE", "IX")
    if len(eonia) != 5311 or len(estr) != 1751 or len(index) != 1751:
        raise ValueError("ECB coverage differs")
    compounding = validate_estr_compounding(estr, index)
    return {
        "eonia": {"first_date": eonia[0][0].isoformat(), "last_date": eonia[-1][0].isoformat(), "observations": len(eonia)},
        "estr": {"first_date": estr[0][0].isoformat(), "last_date": estr[-1][0].isoformat(), "observations": len(estr)},
        "estr_index": {"first_date": index[0][0].isoformat(), "last_date": index[-1][0].isoformat(), "observations": len(index), **compounding},
    }


def validate_estr_compounding(estr: list[tuple[date, float]], index: list[tuple[date, float]]) -> dict[str, Any]:
    if [item[0] for item in estr] != [item[0] for item in index]:
        raise ValueError("ECB rate and compounded-index dates differ")
    maximum_error = 0.0
    for position in range(1, len(index)):
        previous_date, previous_index = index[position - 1]
        current_date, current_index = index[position]
        rate = estr[position - 1][1] / 100.0
        day_count = (current_date - previous_date).days
        if day_count < 1 or day_count > 5:
            raise ValueError("ECB compounded-index day count differs")
        expected = previous_index * (1.0 + rate * day_count / 360.0)
        error = abs(current_index - expected)
        maximum_error = max(maximum_error, error)
        tolerance = max(5e-8, abs(current_index) * 5e-10)
        if error > tolerance:
            raise ValueError("ECB compounded index does not reproduce ESTR compounding")
    return {"validated_compounding_steps": len(index) - 1, "maximum_absolute_reconstruction_error": maximum_error, "day_count": "ACT/360_previous_business_day_rate"}


def panel_b_stress(annual: dict[str, dict[int, float]]) -> dict[str, Any]:
    labels = {
        "aqr_commodity_excess_return": {"unit": "decimal_compounded_excess_return", "construction": "AQR long-only equal-weight commodity-futures monthly excess returns compounded by calendar year; no collateral return"},
        "ken_french_us_equity_total_return": {"unit": "decimal_total_return", "construction": "Ken French U.S. market Mkt-RF plus RF"},
        "world_bank_usd_gold_price_change": {"unit": "decimal_USD_spot_price_change", "construction": "World Bank Gold USD per troy ounce; no ETC fees or income"},
    }
    output: dict[str, Any] = {"named_episodes": {}, "exhaustive": {}, "series_metadata": labels}
    for source_id, rows in sorted(annual.items()):
        output["exhaustive"][source_id] = exhaustive_metrics(rows)
        output["named_episodes"][source_id] = {}
        for episode, years in sorted(EPISODES.items()):
            metric = episode_metrics(rows, years)
            output["named_episodes"][source_id][episode] = {
                "status": "COMPLETE" if metric is not None else "INCOMPLETE",
                "required_years": list(years),
                "metric": metric,
                **labels[source_id],
            }
    return output


def correlation_regimes(common: dict[str, dict[int, dict[str, float]]], assets: dict[str, dict[int, dict[str, float]]], windows: list[dict[str, Any]]) -> dict[str, Any]:
    states: dict[str, dict[int, dict[str, Any]]] = defaultdict(dict)
    correlations: list[float] = []
    annual_by_state: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    runs: list[dict[str, Any]] = []
    for iso, rows in sorted(assets.items()):
        all_years = sorted(rows)
        if not all_years:
            continue
        for year in range(min(all_years) + 10, max(all_years) + 1):
            lookback = list(range(year - 10, year))
            if any(item not in rows or "equity" not in rows[item] or "bond" not in rows[item] for item in lookback):
                states[iso][year] = {"state": "UNCLASSIFIED_MISSING", "correlation": None}
                continue
            equity = np.asarray([rows[item]["equity"] for item in lookback])
            bonds = np.asarray([rows[item]["bond"] for item in lookback])
            if float(np.std(equity)) == 0.0 or float(np.std(bonds)) == 0.0:
                states[iso][year] = {"state": "UNCLASSIFIED_ZERO_VARIANCE", "correlation": None}
                continue
            correlation = float(np.corrcoef(equity, bonds)[0, 1])
            state = "POSITIVE_CORRELATION" if correlation > 0 else "NON_POSITIVE_CORRELATION"
            states[iso][year] = {"state": state, "correlation": correlation}
            correlations.append(correlation)
            if year in rows:
                for asset in ("equity", "bond"):
                    if asset in rows[year]:
                        annual_by_state[state][asset].append(rows[year][asset])
                        annual_by_state[state][f"{asset}_real"].append((1.0 + rows[year][asset]) / (1.0 + rows[year]["inflation"]) - 1.0)
            if year in common.get(iso, {}):
                annual_by_state[state]["A2_balanced"].append(common[iso][year]["A2_balanced"])
                annual_by_state[state]["A2_balanced_real"].append((1.0 + common[iso][year]["A2_balanced"]) / (1.0 + common[iso][year]["inflation"]) - 1.0)
        run: list[tuple[int, float]] = []
        current_state: str | None = None
        for year in sorted(common.get(iso, {})):
            state = states[iso].get(year, {}).get("state")
            if state not in {"POSITIVE_CORRELATION", "NON_POSITIVE_CORRELATION"} or (run and (year != run[-1][0] + 1 or state != current_state)):
                if len(run) >= 3:
                    runs.append({"country": iso, "state": current_state, "start_year": run[0][0], "end_year": run[-1][0], "maximum_drawdown": maximum_drawdown(item[1] for item in run)})
                run = []
            if state in {"POSITIVE_CORRELATION", "NON_POSITIVE_CORRELATION"}:
                if not run:
                    current_state = state
                run.append((year, common[iso][year]["A2_balanced"]))
            else:
                current_state = None
        if len(run) >= 3:
            runs.append({"country": iso, "state": current_state, "start_year": run[0][0], "end_year": run[-1][0], "maximum_drawdown": maximum_drawdown(item[1] for item in run)})
    window_rates: dict[str, dict[str, Any]] = {}
    for state in ("NON_POSITIVE_CORRELATION", "POSITIVE_CORRELATION"):
        window_rates[state] = {}
        for comparator in sorted(COMPARATORS):
            selected = [entry for entry in windows if entry["comparator"] == comparator and states[entry["country"]].get(entry["start_year"], {}).get("state") == state]
            window_rates[state][comparator] = {
                hurdle: (sum(bool(entry[hurdle]) for entry in selected) / len(selected) if selected else None)
                for hurdle in ("BILL_RATE_PROXY_PLUS_2_5_SUCCESS", "INFLATION_PLUS_3_SUCCESS")
            }
            window_rates[state][comparator]["window_count"] = len(selected)
    state_counts = Counter(item["state"] for country in states.values() for item in country.values())
    return {
        "state_counts": dict(sorted(state_counts.items())),
        "correlation_summary": numeric_summary(correlations),
        "annual_return_summaries": {state: {asset: numeric_summary(values) for asset, values in sorted(series.items())} for state, series in sorted(annual_by_state.items())},
        "window_hurdle_rates": window_rates,
        "a2_state_runs": runs,
    }


def public_summary(private: dict[str, Any]) -> dict[str, Any]:
    stress = private["panel_a_stress"]
    exhaustive: dict[str, Any] = {}
    for series_id, countries in sorted(stress["exhaustive"].items()):
        exhaustive[series_id] = {
            "deepest_drawdown": numeric_summary([item["deepest_drawdown"]["drawdown"] for item in countries.values()]),
            "longest_including_censored_years": numeric_summary([float(item["longest_including_censored"]["duration_years"]) for item in countries.values()]),
            "worst_1y": numeric_summary([item["worst_1y"]["return"] for item in countries.values() if item["worst_1y"]]),
            "worst_3y": numeric_summary([item["worst_3y"]["return"] for item in countries.values() if item["worst_3y"]]),
        }
    episodes: dict[str, Any] = {}
    for series_id, episode_set in sorted(stress["named_episodes"].items()):
        episodes[series_id] = {}
        for episode, item in sorted(episode_set.items()):
            results = item["country_results"]
            episodes[series_id][episode] = {
                "country_count": len(results),
                "excluded_country_count": len(item["excluded_countries"]),
                "exclusion_reason_count": sum(len(reasons) for reasons in item["exclusion_reasons"].values()),
                "cumulative_return": numeric_summary([value["cumulative_return"] for value in results.values()]),
                "cumulative_real_return": numeric_summary([value["cumulative_real_return"] for value in results.values()]),
                "maximum_drawdown": numeric_summary([value["maximum_drawdown"] for value in results.values()]),
                "recovery_status_counts": dict(sorted(Counter(value["recovery"]["status"] for value in results.values()).items())),
            }
    common_sensitivity = {
        series_id: {
            "status": item["status"],
            "country_count": len(item["countries"]),
            "episode_statistics": item["episode_statistics"],
        }
        for series_id, item in sorted(stress["common_episode_country_sensitivity"].items())
    }
    public_base_rates: dict[str, Any] = {}
    for comparator, hurdles in sorted(private["base_rates"].items()):
        public_base_rates[comparator] = {}
        for hurdle, item in sorted(hurdles.items()):
            bootstrap = item["bootstrap"]
            public_base_rates[comparator][hurdle] = {
                "status": item["status"],
                "primary_equal_country_rate": item["primary_equal_country_rate"],
                "primary_pooled_window_rate": item["primary_pooled_window_rate"],
                "primary_country_count": len(item["primary_country_rates"]),
                "primary_window_count": item["primary_window_count"],
                "all_contributors_sensitivity_equal_country_rate": item["all_contributors_sensitivity_equal_country_rate"],
                "all_contributors_country_count": len(item["all_contributors_country_rates"]),
                "bootstrap": {
                    "status": bootstrap["status"],
                    "eligible_country_count": len(bootstrap["eligible_countries"]),
                    "finite_replicates": bootstrap["finite_replicates"],
                    "interval": bootstrap["interval"],
                },
            }
    correlation = private["correlation_regimes"]
    run_summaries: dict[str, Any] = {}
    for state in ("NON_POSITIVE_CORRELATION", "POSITIVE_CORRELATION"):
        values = [item["maximum_drawdown"] for item in correlation["a2_state_runs"] if item["state"] == state]
        run_summaries[state] = numeric_summary(values)
    return {
        "disclaimers": DISCLAIMERS,
        "base_rates": public_base_rates,
        "panel_a_exhaustive": exhaustive,
        "panel_a_named_episodes": episodes,
        "panel_a_common_episode_sensitivity": common_sensitivity,
        "panel_b": private["panel_b_stress"],
        "correlation_regimes": {
            "state_counts": correlation["state_counts"],
            "correlation_summary": correlation["correlation_summary"],
            "annual_return_summaries": correlation["annual_return_summaries"],
            "window_hurdle_rates": correlation["window_hurdle_rates"],
            "a2_state_run_drawdown_summaries": run_summaries,
        },
        "deep_vs_modern_comparison": {
            "status": "DEFERRED_TO_CONVERGENCE_PACKAGE",
            "reason": "The exact D4 input contract prohibits D1 modern candidate outcomes. This runner publishes frequency-labelled annual D4 stress and recovery evidence only; the later owner package must place it beside independently reviewed monthly D1 evidence without treating the estimators as identical.",
            "d4_frequency": "annual",
            "d1_frequency": "monthly",
            "d1_value_consumed": False,
        },
        "source_semantics": private["source_semantics"],
        "return_convention_gate": {
            "status": "ACTIVE_SEPARATE_PANELS_ONLY",
            "cross_source_comparison_published": False,
            "gate_sha256": CONVENTION_GATE_SHA,
            "review_sha256": CONVENTION_GATE_REVIEW_SHA,
        },
    }


def render_memo(summary: dict[str, Any]) -> str:
    lines = [
        "# D4 Deep-History Research Result",
        "",
        "**Evidence:** non-PIT discovery and stress only  ",
        "**Authority:** no allocation, deployment, orders, or trades",
        "",
        "## Seven-Year Base Rates",
        "",
        "| Comparator | Inflation + 3% | Bill-rate proxy + 2.5% |",
        "|---|---:|---:|",
    ]
    for comparator, values in sorted(summary["base_rates"].items()):
        inflation = values["INFLATION_PLUS_3_SUCCESS"]["primary_equal_country_rate"]
        bills = values["BILL_RATE_PROXY_PLUS_2_5_SUCCESS"]["primary_equal_country_rate"]
        format_rate = lambda value: "unavailable" if value is None else f"{100 * value:.1f}%"
        lines.append(f"| `{comparator}` | {format_rate(inflation)} | {format_rate(bills)} |")
    lines.extend([
        "",
        "These are historical base rates across fixed generic comparators, not forecasts or a strategy-selection result. The bill field is a heterogeneous historical rate proxy, not realized cash wealth.",
        "",
        "## Boundaries",
        "",
        "No exact pre-2005 six-sleeve portfolio was constructed. JST country-local assets, Ken French U.S. equity, AQR commodity excess returns, World Bank USD gold prices, and ECB EUR cash context remain separate evidence panels.",
        "",
        "The exact input contract excludes D1 modern candidate outcomes, so the annual D4 evidence is placed beside monthly D1 evidence only in the later convergence package. No hidden D1 value was consumed here.",
        "",
        *[f"- `{item}`" for item in DISCLAIMERS],
        "",
        "AQR excess-return, JST nominal total-return, and JST real-return evidence remain in separate labelled panels. No cross-source comparison is published because the return-convention reconciliation gate remains active.",
        "",
        "Detailed stress, recovery, correlation-regime, exclusions, and uncertainty results are in the public aggregate receipt and the governed private result.",
    ])
    return "\n".join(lines) + "\n"


def calculate(bootstrap_replicates: int = 10_000) -> tuple[dict[str, Any], dict[str, Any]]:
    jst = load_jst(_bound_body("jst"))
    common, assets = build_panel_a(jst)
    windows = seven_year_windows(common)
    private = {
        "schema_version": "1.0",
        "artifact": "d4_deep_history_private_result",
        "attempt_id": ATTEMPT_ID,
        "disclaimers": DISCLAIMERS,
        "input_sha256": {source_id: expected for source_id, (_, expected) in sorted(SOURCES.items())},
        "panel_a_coverage": {
            iso: {"common_first": min(rows) if rows else None, "common_last": max(rows) if rows else None, "common_years": len(rows)}
            for iso, rows in sorted(common.items())
        },
        "seven_year_windows": windows,
        "base_rates": base_rates(windows, bootstrap_replicates),
        "panel_a_stress": panel_a_stress(common, assets),
    }
    ken_french = load_ken_french(_bound_body("ken_french"))
    _bound_body("aqr")
    aqr = load_aqr(SOURCES["aqr"][0])
    _bound_body("world_bank_gold")
    gold = load_world_bank_gold(SOURCES["world_bank_gold"][0])
    private["panel_b_stress"] = panel_b_stress({"aqr_commodity_excess_return": aqr, "ken_french_us_equity_total_return": ken_french, "world_bank_usd_gold_price_change": gold})
    private["correlation_regimes"] = correlation_regimes(common, assets, windows)
    private["source_semantics"] = validate_ecb(_bound_body("eonia"), _bound_body("estr"), _bound_body("estr_index"))
    documentation = _bound_body("jst_documentation")
    if not documentation.startswith(b"%PDF"):
        raise ValueError("JST documentation is not a PDF")
    public = public_summary(private)
    return private, public


def _terminal_receipt(status: str, runner_sha: str, failure: str | None, private_result_sha: str | None = None) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "d4_deep_history_terminal_receipt",
        "attempt_id": ATTEMPT_ID,
        "terminal_status": status,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "failure_reason": failure,
        "runner_sha256": runner_sha,
        "source_admission_sha256": SOURCE_ADMISSION_SHA,
        "preregistration_sha256": PREREGISTRATION_SHA,
        "owner_acceptance_sha256": ACCEPTANCE_SHA,
        "private_result_sha256": private_result_sha,
        "authority": {"allocation": False, "deployment": False, "orders": False, "trades": False, "automatic_portfolio_use": False},
    }


def main() -> int:
    runner_sha = _validate_contract()
    try:
        _create_marker(runner_sha)
        private, public = calculate()
        private_body = canonical_json(private)
        atomic_write(PRIVATE_RESULT, private_body)
        atomic_write(PUBLIC_MEMO, render_memo(public).encode("utf-8"), 0o644)
        receipt = _terminal_receipt("completed", runner_sha, None, sha256_bytes(private_body))
        private_receipt_body = canonical_json(receipt)
        atomic_write(PRIVATE_RECEIPT, private_receipt_body)
        public_receipt = {
            **receipt,
            "artifact": "d4_deep_history_public_receipt",
            "private_terminal_receipt_sha256": sha256_bytes(private_receipt_body),
            "publication_recovered_without_economic_rerun": False,
            "public_result": public,
        }
        atomic_write(PUBLIC_RECEIPT, json.dumps(public_receipt, indent=2, sort_keys=True, allow_nan=False).encode("utf-8") + b"\n", 0o644)
        return 0
    except Exception as exc:  # terminal failure must be durable after marker visibility
        if not MARKER.is_file():
            raise
        if PRIVATE_RECEIPT.is_file():
            existing_body = PRIVATE_RECEIPT.read_bytes()
            existing = json.loads(existing_body)
            if (
                existing.get("terminal_status") == "completed"
                and PRIVATE_RESULT.is_file()
                and PUBLIC_MEMO.is_file()
                and "public" in locals()
            ):
                recovered_public = {
                    **existing,
                    "artifact": "d4_deep_history_public_receipt",
                    "private_terminal_receipt_sha256": sha256_bytes(existing_body),
                    "publication_recovered_without_economic_rerun": True,
                    "public_result": public,
                }
                recovered_body = json.dumps(recovered_public, indent=2, sort_keys=True, allow_nan=False).encode("utf-8") + b"\n"
                if PUBLIC_RECEIPT.exists():
                    if PUBLIC_RECEIPT.read_bytes() != recovered_body:
                        raise RuntimeError("existing public receipt contradicts completed private receipt") from exc
                else:
                    atomic_write(PUBLIC_RECEIPT, recovered_body, 0o644)
                return 0
        failure = f"{type(exc).__name__}: {exc}"
        receipt = _terminal_receipt("terminal_failure", runner_sha, failure)
        private_receipt_body = canonical_json(receipt)
        if not PRIVATE_RECEIPT.exists():
            atomic_write(PRIVATE_RECEIPT, private_receipt_body)
        public_receipt = {**receipt, "artifact": "d4_deep_history_public_receipt", "private_terminal_receipt_sha256": sha256_bytes(private_receipt_body), "publication_recovered_without_economic_rerun": False, "public_result": None}
        if not PUBLIC_RECEIPT.exists():
            atomic_write(PUBLIC_RECEIPT, json.dumps(public_receipt, indent=2, sort_keys=True).encode("utf-8") + b"\n", 0o644)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

