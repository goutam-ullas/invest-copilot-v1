"""Build a private owner-scoped performance ledger from signed broker evidence."""

from __future__ import annotations

import bisect
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping
from xml.etree import ElementTree


METHODOLOGY_VERSION = "broker_daily_nav_beginning_of_day_flow_xirr_v2"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _date(value: Any) -> date:
    raw = str(value).strip().split(",", 1)[0].split(" ", 1)[0]
    if len(raw) == 8 and raw.isdigit():
        return datetime.strptime(raw, "%Y%m%d").date()
    return date.fromisoformat(raw[:10])


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _verified_file(lineage: Mapping[str, Any], section: str, root: Path) -> Path:
    matches = [item for item in lineage.get("files", []) if item.get("section") == section]
    if len(matches) != 1:
        raise ValueError(f"exactly one normalized {section} file required")
    path = root / str(matches[0]["path"])
    if not path.is_file() or _sha(path) != matches[0].get("sha256"):
        raise ValueError(f"normalized {section} hash mismatch")
    return path


def xirr(cashflows: Iterable[tuple[date, float]]) -> float:
    """Annualized return for dated investor-perspective cash flows."""
    combined: defaultdict[date, float] = defaultdict(float)
    for when, amount in cashflows:
        if not math.isfinite(float(amount)):
            raise ValueError("XIRR cash flows must be finite")
        combined[when] += float(amount)
    flows = sorted((when, amount) for when, amount in combined.items() if abs(amount) > 1e-12)
    if len(flows) < 2 or not any(amount < 0 for _, amount in flows) or not any(
        amount > 0 for _, amount in flows
    ):
        raise ValueError("XIRR requires positive and negative dated cash flows")
    origin = flows[0][0]

    def npv(log_growth: float) -> float:
        exponents = [
            -log_growth * (when - origin).days / 365.0 for when, _ in flows
        ]
        scale = max(exponents)
        value = sum(
            amount * math.exp(exponent - scale)
            for exponent, (_, amount) in zip(exponents, flows)
        )
        if not math.isfinite(value):
            raise ValueError("XIRR numerical failure")
        return value

    upper = math.log(1_000_001.0)
    scan_points = [-700.0, -100.0, -50.0] + [
        -20.0 + (upper + 20.0) * index / 512 for index in range(513)
    ]
    brackets: list[tuple[float, float, float]] = []
    prior_point, prior_value = scan_points[0], npv(scan_points[0])
    for point in scan_points[1:]:
        value = npv(point)
        if value == 0:
            brackets.append((point, point, value))
        elif prior_value == 0:
            pass
        elif (prior_value > 0) != (value > 0):
            brackets.append((prior_point, point, prior_value))
        prior_point, prior_value = point, value
    if not brackets:
        raise ValueError("XIRR root is not bracketed")
    if len(brackets) > 1:
        raise ValueError("XIRR has multiple economic roots")
    low, high, low_value = brackets[0]
    if low == high:
        return math.exp(low) - 1.0
    for _ in range(200):
        middle = (low + high) / 2.0
        value = npv(middle)
        if abs(value) < 1e-10:
            return math.exp(middle) - 1.0
        if low_value * value <= 0:
            high = middle
        else:
            low, low_value = middle, value
    return math.exp((low + high) / 2.0) - 1.0


def _align_date(when: date, nav_dates: list[date]) -> date:
    index = bisect.bisect_left(nav_dates, when)
    if index >= len(nav_dates):
        raise ValueError("ledger event occurs after final NAV")
    return nav_dates[index]


def _reconcile_flow_timing_to_broker_twr(
    normalized_root: Path, normalized_lineage: Mapping[str, Any],
    performance_rows: list[Mapping[str, Any]],
) -> dict[str, Any]:
    raw_root = normalized_root.parent / "ibkr-flex"
    raw_by_hash = {
        _sha(path): path for path in raw_root.glob("*.xml") if path.is_file()
    }
    comparisons = []
    for source in normalized_lineage.get("sources", []):
        source_hash = str(source.get("sha256") or "")
        path = raw_by_hash.get(source_hash)
        if path is None:
            raise ValueError("broker TWR source is not bound to normalization lineage")
        root = ElementTree.fromstring(path.read_bytes())
        elements = [
            element for element in root.iter()
            if element.tag.rsplit("}", 1)[-1] == "ChangeInNAV"
            and element.attrib.get("currency") == "EUR"
        ]
        if len(elements) != 1:
            raise ValueError("exactly one EUR broker TWR period required per source")
        element = elements[0]
        start = datetime.strptime(element.attrib["fromDate"], "%Y%m%d").date()
        end = datetime.strptime(element.attrib["toDate"], "%Y%m%d").date()
        reported = float(element.attrib["twr"]) / 100.0
        compounded = 1.0
        count = 0
        for row in performance_rows:
            when = date.fromisoformat(str(row["date"]))
            if start <= when <= end:
                compounded *= 1.0 + float(row["twr"])
                count += 1
        calculated = compounded - 1.0
        difference = calculated - reported
        if count == 0 or abs(difference) > 1e-9:
            raise ValueError("beginning-of-day flow convention does not reconcile to broker TWR")
        comparisons.append({
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "observation_count": count,
            "source_sha256": source_hash,
            "absolute_difference": abs(difference),
        })
    if not comparisons:
        raise ValueError("broker TWR reconciliation evidence is missing")
    return {
        "method": "daily_beginning_of_day_external_flow",
        "broker_measure": "IBKR_ChangeInNAV_twr",
        "period_count": len(comparisons),
        "max_absolute_difference": max(row["absolute_difference"] for row in comparisons),
        "comparisons": comparisons,
    }


def build_performance_ledgers(
    *, normalized_root: Path, normalized_lineage_path: Path,
    activity_ledger_path: Path, activity_lineage_path: Path,
    benchmark_path: Path, benchmark_lineage_path: Path,
    signed_account_truth_path: Path,
    signed_stage1_completion_path: Path,
    source_binding_path: Path,
    source_binding_acceptance_path: Path,
    owner_profile_id: str,
) -> dict[str, Any]:
    normalized_lineage = json.loads(normalized_lineage_path.read_text(encoding="utf-8"))
    activity_lineage = json.loads(activity_lineage_path.read_text(encoding="utf-8"))
    benchmark_lineage = json.loads(benchmark_lineage_path.read_text(encoding="utf-8"))
    signed_account_truth = json.loads(signed_account_truth_path.read_text(encoding="utf-8"))
    signed_completion = json.loads(signed_stage1_completion_path.read_text(encoding="utf-8"))
    source_binding = json.loads(source_binding_path.read_text(encoding="utf-8"))
    source_binding_acceptance = json.loads(
        source_binding_acceptance_path.read_text(encoding="utf-8")
    )
    signed_assessment = signed_account_truth.get("stage_assessment") or {}
    signed_artifact = signed_account_truth.get("artifact") or {}
    signed_nav = (
        signed_account_truth.get("broker_evidence", {}).get("summary", {}).get("sections", {})
        .get("nav_summary", {})
    )
    signed_fx = (
        signed_account_truth.get("broker_evidence", {}).get("summary", {}).get("sections", {})
        .get("fx_rates", {})
    )
    signed_ledger_hash = (
        signed_account_truth.get("activity_position_roll", {}).get("dependencies", {})
        .get("canonical_ledger_sha256")
    )
    bound_truth = signed_completion.get("bound_artifacts", {}).get("signed_account_truth", {})
    accepted_binding = source_binding_acceptance.get("accepted_source_binding", {})
    normalized_sources = [
        {
            "requested_start": str(item.get("requested_start")),
            "requested_end": str(item.get("requested_end")),
            "sha256": str(item.get("sha256")),
        }
        for item in normalized_lineage.get("sources", [])
    ]
    if (
        normalized_lineage.get("owner_profile_id") != owner_profile_id
        or activity_lineage.get("owner_profile_id") != owner_profile_id
        or activity_lineage.get("ledger_sha256") != _sha(activity_ledger_path)
        or benchmark_lineage.get("normalized_sha256") != _sha(benchmark_path)
        or benchmark_lineage.get("instrument_id") != "global-equity-spdr-acwi-imi-acc"
        or benchmark_lineage.get("controls", {}).get("candidate_admitted") is not False
        or signed_artifact.get("owner_profile_id") != owner_profile_id
        or signed_assessment.get("complete") is not True
        or signed_assessment.get("signed_reconciliation") is not True
        or signed_ledger_hash != _sha(activity_ledger_path)
        or signed_completion.get("owner_profile_id") != owner_profile_id
        or signed_completion.get("status") != "passed_owner_signed"
        or bound_truth.get("sha256") != _sha(signed_account_truth_path)
        or source_binding.get("owner_profile_id") != owner_profile_id
        or source_binding.get("status") != "bound_to_owner_signed_stage1_completion"
        or source_binding.get("normalization_lineage_sha256") != _sha(normalized_lineage_path)
        or source_binding.get("source_manifest_sha256") != normalized_lineage.get("source_manifest_sha256")
        or source_binding.get("raw_sources") != normalized_sources
        or source_binding.get("stage1_signed_completion_sha256") != _sha(signed_stage1_completion_path)
        or source_binding.get("signed_account_truth_sha256") != _sha(signed_account_truth_path)
        or source_binding_acceptance.get("artifact")
        != "stage2_performance_source_binding_owner_acceptance"
        or source_binding_acceptance.get("owner_profile_id") != owner_profile_id
        or source_binding_acceptance.get("decision")
        != "accepted_for_stage2_research_measurement"
        or Path(str(accepted_binding.get("reference") or "")).name
        != source_binding_path.name
        or accepted_binding.get("sha256") != _sha(source_binding_path)
        or source_binding_acceptance.get("controls", {}).get(
            "research_measurement_authorized"
        ) is not True
        or source_binding_acceptance.get("controls", {}).get(
            "canonical_database_publication_authorized"
        ) is not False
        or source_binding_acceptance.get("controls", {}).get(
            "capital_deployment_authorized"
        ) is not False
        or source_binding_acceptance.get("controls", {}).get("orders_authorized") is not False
        or source_binding_acceptance.get("controls", {}).get("trades_authorized") is not False
    ):
        raise ValueError("performance-ledger source lineage is invalid or unbound")

    nav_path = _verified_file(normalized_lineage, "nav_summary", normalized_root)
    fx_path = _verified_file(normalized_lineage, "fx_rates", normalized_root)
    if signed_nav.get("sha256") != _sha(nav_path):
        raise ValueError("signed account truth does not bind the NAV source")
    if signed_fx.get("sha256") != _sha(fx_path):
        raise ValueError("signed account truth does not bind the FX source")
    nav_source = _read_csv(nav_path)
    nav_by_date: dict[date, float] = {}
    for row in nav_source:
        when, value = _date(row["reportdate"]), float(row["total"])
        if when in nav_by_date or not math.isfinite(value) or value <= 0:
            raise ValueError("NAV history requires unique positive finite daily values")
        nav_by_date[when] = value
    nav_dates = sorted(nav_by_date)
    if len(nav_dates) < 366 or any(
        (current - previous).days > 4 for previous, current in zip(nav_dates, nav_dates[1:])
    ):
        raise ValueError("NAV history is too short or not defensibly daily")

    fx: dict[tuple[date, str], float] = {}
    for row in _read_csv(fx_path):
        if str(row.get("tocurrency", "")).upper() == "EUR":
            fx[(_date(row["datetime"]), str(row["fromcurrency"]).upper())] = float(row["rate"])

    def eur_value(when: date, currency: str, amount: float) -> float:
        if currency.upper() == "EUR":
            return amount
        rate = fx.get((when, currency.upper()))
        if rate is None or not math.isfinite(rate) or rate <= 0:
            raise ValueError(f"missing exact-date EUR FX rate for {currency} on {when}")
        return amount * rate

    flows: defaultdict[date, float] = defaultdict(float)
    costs: defaultdict[date, float] = defaultdict(float)
    taxes: defaultdict[date, float] = defaultdict(float)
    activity_rows = _read_csv(activity_ledger_path)
    for row in activity_rows:
        when = _date(row["event_date"])
        if when < nav_dates[0] or when > nav_dates[-1]:
            continue
        effective_date = _align_date(when, nav_dates)
        currency = str(row.get("currency") or "EUR")
        if row.get("event_category") == "capital_flow" and row.get("cash_amount"):
            flows[effective_date] += eur_value(when, currency, float(row["cash_amount"]))
        if row.get("commission"):
            costs[effective_date] += max(0.0, -eur_value(when, currency, float(row["commission"])))
        if row.get("event_category") == "fee" and row.get("cash_amount"):
            costs[effective_date] += max(0.0, -eur_value(when, currency, float(row["cash_amount"])))
        if row.get("event_category") == "tax" and row.get("cash_amount"):
            taxes[effective_date] += max(0.0, -eur_value(when, currency, float(row["cash_amount"])))

    benchmark_values = {
        _date(row["date"]): float(row["value"]) for row in _read_csv(benchmark_path)
    }
    benchmark_dates = sorted(benchmark_values)
    if not benchmark_dates or benchmark_dates[0] > nav_dates[0]:
        raise ValueError("benchmark does not cover first NAV date")

    def benchmark_asof(when: date) -> tuple[date, float]:
        index = bisect.bisect_right(benchmark_dates, when) - 1
        if index < 0 or (when - benchmark_dates[index]).days > 4:
            raise ValueError("benchmark cannot be aligned to NAV date")
        observation_date = benchmark_dates[index]
        return observation_date, benchmark_values[observation_date]

    nav_rows = []
    flow_rows = []
    performance_rows = []
    cumulative_twr = 1.0
    prior_nav = None
    prior_benchmark = None
    prior_benchmark_date = None
    prior_nav_date = None
    investor_flows: list[tuple[date, float]] = [(nav_dates[0], -nav_by_date[nav_dates[0]])]
    source_version = "performance-source:" + hashlib.sha256(
        (normalized_lineage_path.read_text() + activity_lineage_path.read_text()
         + benchmark_lineage_path.read_text()).encode()
    ).hexdigest()
    for when in nav_dates:
        nav = nav_by_date[when]
        external_flow = flows[when]
        benchmark_date, benchmark = benchmark_asof(when)
        if prior_nav is None:
            daily_twr = 0.0
            benchmark_return = None
            cumulative_mwr = 0.0
            mwr_status = "opening_observation"
            benchmark_interval_return = None
        else:
            daily_twr = nav / (prior_nav + external_flow) - 1.0
            if not math.isfinite(daily_twr) or daily_twr <= -1.0:
                raise ValueError("daily TWR is invalid")
            cumulative_twr *= 1.0 + daily_twr
            benchmark_return = (
                benchmark / prior_benchmark - 1.0
                if benchmark_date == when and prior_benchmark_date == prior_nav_date
                else None
            )
            benchmark_interval_return = (
                benchmark / prior_benchmark - 1.0
                if benchmark_date != prior_benchmark_date else None
            )
            if external_flow:
                investor_flows.append((when, -external_flow))
            try:
                cumulative_mwr = xirr([*investor_flows, (when, nav)])
                mwr_status = "unique_root"
            except ValueError as exc:
                if "multiple economic roots" not in str(exc) and "not bracketed" not in str(exc):
                    raise
                cumulative_mwr = None
                mwr_status = "not_reported_ambiguous_or_unbracketed"
        nav_rows.append({
            "owner_profile_id": owner_profile_id, "date": when.isoformat(),
            "nav": nav, "currency": "EUR", "source_version": source_version,
        })
        flow_rows.append({
            "owner_profile_id": owner_profile_id, "date": when.isoformat(),
            "amount": external_flow, "currency": "EUR",
            "flow_type": "owner_external_flow", "source_version": source_version,
            "mwr_investor_cash_flow": -nav if prior_nav is None else -external_flow,
        })
        performance_rows.append({
            "owner_profile_id": owner_profile_id, "date": when.isoformat(), "nav": nav,
            "twr": daily_twr, "cumulative_twr": cumulative_twr - 1.0,
            "mwr": cumulative_mwr, "mwr_status": mwr_status,
            "benchmark_return": benchmark_return,
            "benchmark_interval_return": benchmark_interval_return,
            "cumulative_benchmark_return_asof": benchmark / benchmark_asof(nav_dates[0])[1] - 1.0,
            "benchmark_observation_date": benchmark_date.isoformat(),
            "benchmark_stale": benchmark_date != when,
            "benchmark_return_period_start": (
                prior_benchmark_date.isoformat()
                if benchmark_interval_return is not None else None
            ),
            "benchmark_return_period_end": (
                benchmark_date.isoformat()
                if benchmark_interval_return is not None else None
            ),
            "costs": costs[when], "taxes": taxes[when],
            "methodology_version": METHODOLOGY_VERSION,
        })
        prior_nav, prior_benchmark = nav, benchmark
        prior_nav_date, prior_benchmark_date = when, benchmark_date
    flow_timing_reconciliation = _reconcile_flow_timing_to_broker_twr(
        normalized_root, normalized_lineage, performance_rows
    )
    return {
        "nav_rows": nav_rows,
        "flow_rows": flow_rows,
        "performance_rows": performance_rows,
        "source_lineage": {
            "normalized_lineage_sha256": _sha(normalized_lineage_path),
            "activity_lineage_sha256": _sha(activity_lineage_path),
            "benchmark_lineage_sha256": _sha(benchmark_lineage_path),
            "signed_account_truth_sha256": _sha(signed_account_truth_path),
            "signed_stage1_completion_sha256": _sha(signed_stage1_completion_path),
            "source_binding_sha256": _sha(source_binding_path),
            "source_binding_owner_acceptance_sha256": _sha(
                source_binding_acceptance_path
            ),
            "nav_source_sha256": _sha(nav_path),
            "activity_source_sha256": _sha(activity_ledger_path),
            "benchmark_source_sha256": _sha(benchmark_path),
        },
        "measurement_scope": {
            "track_record_type": "subperiod",
            "opening_date": nav_dates[0].isoformat(),
            "since_inception_complete": False,
            "pre_opening_nav_reconstruction_required": True,
            "flow_timing": "beginning_of_day_per_ibkr_statement_reconciliation",
            "costs_semantics": "attribution_only_already_net_in_nav",
            "taxes_semantics": "broker_withholding_attribution_already_net_in_nav_excludes_dutch_personal_tax",
            "comparator_role": "research_only_not_policy_benchmark_not_cost_or_tax_symmetric",
        },
        "flow_timing_reconciliation": flow_timing_reconciliation,
    }
