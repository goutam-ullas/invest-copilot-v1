#!/usr/bin/env python3
"""One-shot exact EUNH/XEON V16A T1 frequency falsification."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

from app.fund_policy import v16a_daily_tactical_overlay as kernel


ROOT = Path(__file__).resolve().parents[3]
PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-measurement"
EUNH = PRIVATE_ROOT / "nominal-government-bonds-ishares-core-eur-policy-eur.csv"
XEON = PRIVATE_ROOT / "cash-xtrackers-eur-overnight-1c-policy-eur.csv"
ADMISSION = ROOT / "docs/fund/v16a-exact-source-admission-v2-2026-08-22.json"
REVIEW = ROOT / "docs/fund/v16a-exact-source-admission-v2-independent-review-2026-08-22.md"
PREREG = ROOT / "docs/fund/v16a-t1-exact-frequency-falsification-prereg-v2-2026-08-22.md"
SCOPE = ROOT / "docs/fund/v16a-t1-v2-execution-scope-note-2026-08-22.md"
OUT = ROOT / "docs/fund/v16a-t1-exact-frequency-falsification-result-v2-2026-08-22.json"
EXPECTED = {
    "eunh": "0203d009db26fb2dc13dd71f5bcb9afa58fa61d8afde56387fa53b5d7a8c7bbc",
    "xeon": "42022240b810c208d7b4ca6b41ad28ab03a921846a82bb735b4d3ccc580bb5d0",
    "review": "0d9e7e3c4fb0533c93bb3899964d4775e5f6eef2095f59256b89c4cbd1cd8eb2",
}
STRESS_WINDOWS = {
    "EURO_SOVEREIGN": (date(2010, 4, 1), date(2012, 7, 31)),
    "COVID": (date(2020, 2, 1), date(2020, 6, 30)),
    "INFLATION_2022": (date(2022, 1, 1), date(2022, 12, 31)),
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_levels(path: Path) -> tuple[list[date], list[float]]:
    with path.open(newline="", encoding="ascii") as handle:
        rows = list(csv.DictReader(handle))
    dates = [date.fromisoformat(row["date"]) for row in rows]
    levels = [float(row["value"]) for row in rows]
    return dates, levels


def sliced_metrics(values: list[float], cash: list[float], lo: int, hi: int) -> dict[str, float]:
    return kernel.metrics(values[lo:hi], cash[lo:hi])


def stress_results(
    dates: list[date], paths: dict[str, list[float] | list[int]], cash: list[float], matched: list[float]
) -> tuple[dict[str, object], int]:
    output: dict[str, object] = {}
    passed_count = 0
    for name, (start, end) in STRESS_WINDOWS.items():
        indices = [index for index, day in enumerate(dates) if index >= kernel.WARMUP and start <= day <= end]
        if len(indices) < 20:
            output[name] = {"status": "INELIGIBLE_FEWER_THAN_20_OBSERVATIONS", "observations": len(indices)}
            continue
        lo, hi = indices[0], indices[-1] + 1
        candidate = kernel.stress_metrics(paths["strategy_returns"][lo:hi], cash[lo:hi])
        buy = kernel.stress_metrics(paths["asset_returns"][lo:hi], cash[lo:hi])
        static = kernel.stress_metrics(matched[lo - kernel.WARMUP : hi - kernel.WARMUP], cash[lo:hi])
        passed, details = kernel.stress_pass(candidate, buy)
        passed_count += int(passed)
        output[name] = {
            "status": "PASS" if passed else "FAIL",
            "observations": len(indices),
            "tactical": candidate,
            "buy_and_hold": buy,
            "matched_volatility_static": static,
            "gate_details": details,
        }
    return output, passed_count


def main() -> int:
    if OUT.exists():
        raise RuntimeError("V16A T1 V2 one-shot result already exists")
    for path in (EUNH, XEON, ADMISSION, REVIEW, PREREG, SCOPE):
        if not path.exists():
            raise RuntimeError(f"required input is absent: {path}")
    if sha(EUNH) != EXPECTED["eunh"] or sha(XEON) != EXPECTED["xeon"] or sha(REVIEW) != EXPECTED["review"]:
        raise RuntimeError("exact accepted source or review hash differs")
    review_text = REVIEW.read_text(encoding="ascii")
    if "EUNH and XEON are individually\n`ACCEPTED_FOR_RESEARCH`" not in review_text:
        raise RuntimeError("independent source acceptance is absent")

    dates, prices = read_levels(EUNH)
    cash_dates, cash_levels = read_levels(XEON)
    cash = kernel.align_cash_returns(dates, cash_dates, cash_levels)
    kernel.validate_panel(dates, prices, cash)

    frequency_results: dict[str, object] = {}
    raw_pvalues = {f"GLOBAL_EQUITY_SPYI_EXACT::{frequency}": 1.0 for frequency in kernel.FREQUENCIES}
    interim: dict[str, dict[str, object]] = {}
    for frequency in kernel.FREQUENCIES:
        primary = kernel.evaluate_frequency(dates, prices, cash, frequency, kernel.PRIMARY_COST_BPS)
        doubled = kernel.evaluate_frequency(dates, prices, cash, frequency, kernel.DOUBLED_COST_BPS)
        paths = kernel.frequency_paths(dates, prices, cash, frequency, kernel.PRIMARY_COST_BPS)
        strategy = paths["strategy_returns"][kernel.WARMUP:]
        asset = paths["asset_returns"][kernel.WARMUP:]
        matched, matched_weight = kernel.matched_volatility_control(
            asset, cash[kernel.WARMUP:], primary["strategy"]["annualized_volatility"]
        )
        blocks = kernel.annual_log_differences(dates[kernel.WARMUP:], strategy, matched)
        key = f"NOMINAL_GOVERNMENT_BONDS_EUNH_EXACT::{frequency}"
        raw_pvalues[key] = kernel.sign_flip_pvalue(
            blocks, kernel.RANDOM_SEED + len("NOMINAL_GOVERNMENT_BONDS_EUNH_EXACT") + len(frequency)
        )
        midpoint = kernel.WARMUP + (len(dates) - kernel.WARMUP) // 2
        halves = []
        halves_pass = True
        for label, lo, hi in (
            ("FIRST", kernel.WARMUP, midpoint), ("SECOND", midpoint, len(dates))
        ):
            tactical_metrics = sliced_metrics(paths["strategy_returns"], cash, lo, hi)
            buy_metrics = sliced_metrics(paths["asset_returns"], cash, lo, hi)
            passed = tactical_metrics["sharpe"] >= buy_metrics["sharpe"]
            halves_pass = halves_pass and passed
            halves.append({"half": label, "start": dates[lo].isoformat(), "end": dates[hi - 1].isoformat(),
                           "tactical": tactical_metrics, "buy_and_hold": buy_metrics, "passed": passed})
        stresses, stress_pass_count = stress_results(dates, paths, cash, matched)
        interim[frequency] = {
            "primary_10bp": primary,
            "doubled_20bp": doubled,
            "paths": paths,
            "matched": matched,
            "matched_weight": matched_weight,
            "annual_blocks": len(blocks),
            "halves": halves,
            "halves_pass": halves_pass,
            "stress_results": stresses,
            "stress_pass_count": stress_pass_count,
        }

    adjusted = kernel.holm_adjust(raw_pvalues)
    passed_frequencies: list[str] = []
    for frequency in kernel.FREQUENCIES:
        row = interim[frequency]
        primary = row["primary_10bp"]
        doubled = row["doubled_20bp"]
        strategy = primary["strategy"]
        buy = primary["buy_and_hold"]
        static = primary["matched_volatility_static"]
        random_null = primary["matched_random"]
        drawdown_improvement = 1 - abs(strategy["maximum_drawdown"]) / abs(buy["maximum_drawdown"])
        es_improvement = 1 - abs(strategy["expected_shortfall_5pct"]) / abs(buy["expected_shortfall_5pct"])
        key = f"NOMINAL_GOVERNMENT_BONDS_EUNH_EXACT::{frequency}"
        power = row["annual_blocks"] >= 12 and sum(
            value["status"] != "INELIGIBLE_FEWER_THAN_20_OBSERVATIONS"
            for value in row["stress_results"].values()
        ) >= 2
        components = {
            "sufficient_power": power,
            "positive_excess_cagr_vs_matched_static": strategy["cagr"] > static["cagr"],
            "sharpe_improvement_and_random_null": strategy["sharpe"] - buy["sharpe"] >= 0.10
            and strategy["sharpe"] > random_null["sharpe"],
            "tail_improvement": (drawdown_improvement >= 0.10 or es_improvement >= 0.10)
            and drawdown_improvement >= -0.05 and es_improvement >= -0.05,
            "doubled_cost_positive_excess": doubled["strategy"]["cagr"]
            > doubled["matched_volatility_static"]["cagr"],
            "both_halves_nonnegative_sharpe_improvement": row["halves_pass"],
            "at_least_two_stress_families_pass": row["stress_pass_count"] >= 2,
            "holm_adjusted_p_at_most_005": adjusted[key] <= 0.05,
        }
        passed = all(components.values())
        if passed:
            passed_frequencies.append(frequency)
        frequency_results[frequency] = {
            "primary_10bp": primary,
            "doubled_20bp": doubled,
            "chronological_halves": row["halves"],
            "stress_results": row["stress_results"],
            "inference": {"complete_annual_blocks": row["annual_blocks"], "raw_p_value": raw_pvalues[key],
                          "holm_adjusted_p_value_six_claim_family": adjusted[key]},
            "gate_components": components,
            "passed": passed,
        }

    winner = None
    if passed_frequencies:
        minimum = min(frequency_results[item]["primary_10bp"]["annual_turnover"] for item in passed_frequencies)
        winners = [item for item in passed_frequencies
                   if frequency_results[item]["primary_10bp"]["annual_turnover"] == minimum]
        winner = winners[0] if len(winners) == 1 else {"tie": winners}

    payload = {
        "artifact": "v16a_t1_exact_frequency_falsification_result_v2",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "authority": {"research_only": True, "leveraged_or_inverse_outcome_access": False,
                      "selection": False, "allocation": False, "deployment": False,
                      "orders": False, "trades": False},
        "bindings": {"eunh_csv_sha256": sha(EUNH), "xeon_csv_sha256": sha(XEON),
                     "admission_sha256": sha(ADMISSION), "independent_source_review_sha256": sha(REVIEW),
                     "preregistration_sha256": sha(PREREG), "scope_note_sha256": sha(SCOPE),
                     "kernel_sha256": sha(Path(kernel.__file__))},
        "global_equity_spyi": {"status": "BLOCKED_SOURCE_FITNESS", "claims": {
            frequency: {"raw_p_value": 1.0, "holm_adjusted_p_value": adjusted[f"GLOBAL_EQUITY_SPYI_EXACT::{frequency}"]}
            for frequency in kernel.FREQUENCIES},
            "reason": "Two substantive source failures: unresolved official NAV/FX timing and defective exchange adjustment history."},
        "nominal_government_bonds_eunh": {
            "status": "HISTORICALLY_SURVIVED_PAPER_ONLY" if passed_frequencies else "RETIRED_T1_FAILED",
            "span": {"first": dates[0].isoformat(), "last": dates[-1].isoformat(), "observations": len(dates)},
            "frequency_results": frequency_results,
            "passed_frequencies": passed_frequencies,
            "lowest_turnover_winner_or_tie": winner,
        },
        "provisional_tax_context": {"amount_eur": 3036.01, "treatment": "COMMON_ACCOUNT_LEVEL_RESEARCH_CONTEXT_NOT_DEDUCTED_OR_RANKING"},
        "terminal_conclusion": "NO_LEVERAGE_GATE_OPENED" if not passed_frequencies else "UNLEVERED_BOND_RULE_PAPER_EVIDENCE_ONLY",
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"output": str(OUT), "eunh_status": payload["nominal_government_bonds_eunh"]["status"],
                      "passed_frequencies": passed_frequencies, "terminal_conclusion": payload["terminal_conclusion"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
