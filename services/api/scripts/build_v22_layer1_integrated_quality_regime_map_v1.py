"""Build V22 Layer 1 integrated data-quality and regime map.

The output is current-vintage, descriptive research evidence. It measures data
fitness and regime coverage for candidate origination, but it does not run a
candidate backtest or authorize capital.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_integrated_quality_regime_map as policy  # noqa: E402


AS_OF_DATE = "2026-08-19"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
OWNER_TRUTH_ROOT = SERVICE_ROOT / ".fund-account-truth" / OWNER_PROFILE_ID
DOCS_ROOT = REPO_ROOT / "docs/fund"
ATLAS_ROOT = DOCS_ROOT / "mechanism-atlas"

DATA_BED_MANIFEST_PATH = (
    ATLAS_ROOT / "v22-layer1-global-data-bed-manifest-2026-08-19.json"
)
WDI_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-wdi-panel-public-receipt-2026-08-19.json"
IMF_WEO_RECEIPT_PATH = (
    DOCS_ROOT / "v22-layer1-imf-weo-panel-public-receipt-2026-08-19.json"
)
BIS_RECEIPT_PATH = (
    DOCS_ROOT / "v22-layer1-bis-selected-panel-public-receipt-2026-08-19.json"
)

OUTPUT_DIR = (
    OWNER_TRUTH_ROOT / "v22-layer1-integrated-quality-regime-map-v1/normalized"
)
OUTPUT_PANEL = OUTPUT_DIR / "layer1-country-year-quality-regime-map-v1.csv"
OUTPUT_JSON = policy.DEFAULT_ARTIFACT_PATH
OUTPUT_MD = (
    ATLAS_ROOT / "v22-layer1-integrated-quality-regime-map-v1-2026-08-19.md"
)

WDI_FIELDS = {
    "NY.GDP.MKTP.KD.ZG": "wdi_gdp_growth",
    "NY.GDP.PCAP.KD.ZG": "wdi_gdp_per_capita_growth",
    "SL.UEM.TOTL.ZS": "wdi_unemployment_rate",
    "FP.CPI.TOTL.ZG": "wdi_inflation",
    "FR.INR.RINR": "wdi_real_interest_rate",
    "FR.INR.LEND": "wdi_lending_rate",
    "FS.AST.PRVT.GD.ZS": "wdi_private_credit_gdp",
    "GC.DOD.TOTL.GD.ZS": "wdi_central_govt_debt_gdp",
    "GC.NLD.TOTL.GD.ZS": "wdi_net_lending_gdp",
    "BN.CAB.XOKA.GD.ZS": "wdi_current_account_gdp",
    "PA.NUS.FCRF": "wdi_fx_lcu_per_usd",
    "FI.RES.TOTL.CD": "wdi_reserves_usd",
    "SP.POP.GROW": "wdi_population_growth",
    "SP.POP.DPND": "wdi_dependency_ratio",
    "SL.TLF.TOTL.IN": "wdi_labor_force",
    "CM.MKT.LCAP.GD.ZS": "wdi_market_cap_gdp",
    "CM.MKT.TRAD.GD.ZS": "wdi_stocks_traded_gdp",
}

IMF_WEO_FIELDS = {
    "NGDP_RPCH": "imf_gdp_growth",
    "NGAP_NPGDP": "imf_output_gap",
    "LUR": "imf_unemployment_rate",
    "PCPIPCH": "imf_inflation",
    "GGXWDG_NGDP": "imf_govt_debt_gdp",
    "GGXCNL_NGDP": "imf_net_lending_gdp",
    "GGXONLB_NGDP": "imf_primary_net_lending_gdp",
    "BCA_NGDPD": "imf_current_account_gdp",
    "TM_RPCH": "imf_import_volume_growth",
    "TX_RPCH": "imf_export_volume_growth",
    "LP": "imf_population",
    "NGDPRPPPPC": "imf_real_gdp_per_capita_ppp",
}

REGIME_LABELS = [
    "inflation_shock",
    "disinflation",
    "recession_or_growth_shock",
    "credit_boom",
    "credit_bust",
    "rate_shock",
    "currency_stress",
    "fiscal_stress",
    "liquidity_crisis",
    "war_or_disaster",
    "valuation_bubble",
    "commodity_scarcity_shock",
]

REGIME_DEFINITIONS = {
    "inflation_shock": "WDI or IMF annual CPI inflation is at least 10 percent.",
    "disinflation": "Annual CPI inflation falls by at least 5 percentage points from the prior year.",
    "recession_or_growth_shock": "WDI or IMF real GDP growth is at most -2 percent, or IMF output gap is at most -2 percent.",
    "credit_boom": "WDI private credit/GDP rises at least 10 percentage points year over year, supplemented by positive BIS credit-gap observations.",
    "credit_bust": "WDI private credit/GDP falls at least 10 percentage points year over year, supplemented by negative BIS credit-gap observations.",
    "rate_shock": "WDI real or lending interest rate rises at least 5 percentage points year over year.",
    "currency_stress": "WDI LCU/USD exchange rate rises at least 20 percent year over year, supplemented by BIS real effective exchange-rate drawdowns.",
    "fiscal_stress": "WDI or IMF public debt/GDP is at least 90 percent, or fiscal balance is at most -5 percent of GDP.",
    "liquidity_crisis": "Thin proxy: WDI traded-value/GDP or market-cap/GDP falls sharply year over year, supplemented by high BIS debt-service stress.",
    "war_or_disaster": "No direct installed country-period war/disaster panel yet.",
    "valuation_bubble": "Thin proxy: WDI market capitalization/GDP is at least 150 percent or rises at least 50 percent year over year, supplemented by rapid BIS real house-price growth.",
    "commodity_scarcity_shock": "No installed global country-period commodity-scarcity panel yet.",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_relative(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path.relative_to(SERVICE_ROOT))


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {"path": _repo_relative(path), "sha256": _sha256(path), "role": role}


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _float_or_none(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    parsed = float(value)
    if math.isnan(parsed) or math.isinf(parsed):
        return None
    return parsed


def _ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 6)


def _pct_change(current: float | None, prior: float | None) -> float | None:
    if current is None or prior is None or prior == 0:
        return None
    return current / prior - 1.0


def _load_receipt_panel_path(receipt_path: Path) -> Path:
    receipt = _load_json(receipt_path)
    panel = receipt.get("normalized_panel")
    if not isinstance(panel, dict) or not isinstance(panel.get("path"), str):
        raise ValueError(f"normalized panel path missing: {receipt_path}")
    return REPO_ROOT / panel["path"]


def _observed(row: dict[str, str]) -> bool:
    return row.get("value_status") == "observed" and row.get("value") not in ("", None)


class AnnualAccumulator:
    def __init__(self) -> None:
        self.rows_by_country_year: dict[tuple[str, int], dict[str, Any]] = defaultdict(dict)
        self.country_names: dict[str, str] = {}
        self.possible_by_country: Counter[str] = Counter()
        self.observed_by_country: Counter[str] = Counter()
        self.possible_by_country_family: Counter[tuple[str, str]] = Counter()
        self.observed_by_country_family: Counter[tuple[str, str]] = Counter()
        self.possible_by_country_year: Counter[tuple[str, int]] = Counter()
        self.observed_by_country_year: Counter[tuple[str, int]] = Counter()
        self.possible_by_country_decade_family: Counter[tuple[str, int, str]] = Counter()
        self.observed_by_country_decade_family: Counter[tuple[str, int, str]] = Counter()
        self.family_stats: dict[tuple[str, str], dict[str, Any]] = defaultdict(
            lambda: {
                "row_count": 0,
                "non_null_value_count": 0,
                "entities": set(),
                "entities_with_any": set(),
                "periods_with_any": set(),
            }
        )
        self.source_stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "row_count": 0,
                "non_null_value_count": 0,
                "entities": set(),
                "periods": set(),
            }
        )

    def ingest(
        self,
        *,
        source_id: str,
        path: Path,
        field_map: dict[str, str],
    ) -> None:
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                country = str(row["country_iso3"])
                country_name = str(row["country_name"])
                year = int(row["year"])
                indicator = str(row["indicator_id"])
                family = str(row["data_family"])
                key = (country, year)
                decade = year - year % 10

                self.country_names.setdefault(country, country_name)
                self.rows_by_country_year[key].setdefault("country_iso3", country)
                self.rows_by_country_year[key].setdefault("country_name", country_name)
                self.rows_by_country_year[key].setdefault("year", year)

                self.possible_by_country[country] += 1
                self.possible_by_country_family[(country, family)] += 1
                self.possible_by_country_year[key] += 1
                self.possible_by_country_decade_family[(country, decade, family)] += 1

                family_key = (source_id, family)
                self.family_stats[family_key]["row_count"] += 1
                self.family_stats[family_key]["entities"].add(country)
                self.source_stats[source_id]["row_count"] += 1
                self.source_stats[source_id]["entities"].add(country)
                self.source_stats[source_id]["periods"].add(year)

                if not _observed(row):
                    continue
                value = _float_or_none(row.get("value"))
                if value is None:
                    continue
                self.observed_by_country[country] += 1
                self.observed_by_country_family[(country, family)] += 1
                self.observed_by_country_year[key] += 1
                self.observed_by_country_decade_family[(country, decade, family)] += 1
                self.family_stats[family_key]["non_null_value_count"] += 1
                self.family_stats[family_key]["entities_with_any"].add(country)
                self.family_stats[family_key]["periods_with_any"].add(year)
                self.source_stats[source_id]["non_null_value_count"] += 1

                target_field = field_map.get(indicator)
                if target_field:
                    self.rows_by_country_year[key][target_field] = value


def _country_quality(acc: AnnualAccumulator) -> dict[str, dict[str, Any]]:
    qualities: dict[str, dict[str, Any]] = {}
    family_ids = {
        family for _, family in acc.possible_by_country_family.keys()
    }
    core_families = {"macro_growth", "inflation"}
    for country in sorted(acc.country_names):
        possible = acc.possible_by_country[country]
        observed = acc.observed_by_country[country]
        coverage = _ratio(observed, possible)
        covered_family_count = 0
        for family in family_ids:
            fam_possible = acc.possible_by_country_family[(country, family)]
            fam_observed = acc.observed_by_country_family[(country, family)]
            if fam_possible and fam_observed / fam_possible >= 0.35:
                covered_family_count += 1

        core_decades: set[int] = set()
        country_years = [
            year for iso, year in acc.possible_by_country_year if iso == country
        ]
        for year in country_years:
            decade = year - year % 10
            has_core = all(
                acc.observed_by_country_decade_family[(country, decade, family)] > 0
                for family in core_families
            )
            if has_core:
                core_decades.add(decade)

        score = (
            coverage * 0.60
            + min(covered_family_count / 8, 1.0) * 0.25
            + min(len(core_decades) / 6, 1.0) * 0.15
        )
        if score >= 0.70 and covered_family_count >= 6 and len(core_decades) >= 5:
            tier = "high"
        elif score >= 0.50 and covered_family_count >= 5:
            tier = "medium"
        elif score >= 0.25 and covered_family_count >= 3:
            tier = "low"
        else:
            tier = "sparse"

        qualities[country] = {
            "country_iso3": country,
            "country_name": acc.country_names[country],
            "quality_tier": tier,
            "coverage_ratio": coverage,
            "covered_family_count": covered_family_count,
            "core_decade_count": len(core_decades),
        }
    return qualities


def _choose(*values: float | None) -> float | None:
    for value in values:
        if value is not None:
            return value
    return None


def _derive_annual_regimes(
    rows_by_country_year: dict[tuple[str, int], dict[str, Any]],
) -> dict[tuple[str, int], dict[str, bool]]:
    labels_by_key: dict[tuple[str, int], dict[str, bool]] = {}
    countries = sorted({country for country, _ in rows_by_country_year})

    for country in countries:
        country_years = sorted(
            year for iso, year in rows_by_country_year if iso == country
        )
        for year in country_years:
            row = rows_by_country_year[(country, year)]
            prior = rows_by_country_year.get((country, year - 1), {})
            inflation = _choose(row.get("wdi_inflation"), row.get("imf_inflation"))
            prior_inflation = _choose(
                prior.get("wdi_inflation"), prior.get("imf_inflation")
            )
            gdp_growth = _choose(row.get("wdi_gdp_growth"), row.get("imf_gdp_growth"))
            private_credit = row.get("wdi_private_credit_gdp")
            prior_private_credit = prior.get("wdi_private_credit_gdp")
            real_rate = row.get("wdi_real_interest_rate")
            prior_real_rate = prior.get("wdi_real_interest_rate")
            lending_rate = row.get("wdi_lending_rate")
            prior_lending_rate = prior.get("wdi_lending_rate")
            fx_rate = row.get("wdi_fx_lcu_per_usd")
            prior_fx_rate = prior.get("wdi_fx_lcu_per_usd")
            debt = _choose(
                row.get("imf_govt_debt_gdp"), row.get("wdi_central_govt_debt_gdp")
            )
            net_lending = _choose(
                row.get("imf_net_lending_gdp"), row.get("wdi_net_lending_gdp")
            )
            market_cap = row.get("wdi_market_cap_gdp")
            prior_market_cap = prior.get("wdi_market_cap_gdp")
            traded = row.get("wdi_stocks_traded_gdp")
            prior_traded = prior.get("wdi_stocks_traded_gdp")

            private_credit_change = (
                private_credit - prior_private_credit
                if private_credit is not None and prior_private_credit is not None
                else None
            )
            real_rate_change = (
                real_rate - prior_real_rate
                if real_rate is not None and prior_real_rate is not None
                else None
            )
            lending_rate_change = (
                lending_rate - prior_lending_rate
                if lending_rate is not None and prior_lending_rate is not None
                else None
            )
            market_cap_change = _pct_change(market_cap, prior_market_cap)
            traded_change = _pct_change(traded, prior_traded)
            fx_change = _pct_change(fx_rate, prior_fx_rate)

            labels_by_key[(country, year)] = {
                "inflation_shock": inflation is not None and inflation >= 10.0,
                "disinflation": (
                    inflation is not None
                    and prior_inflation is not None
                    and prior_inflation - inflation >= 5.0
                ),
                "recession_or_growth_shock": (
                    (gdp_growth is not None and gdp_growth <= -2.0)
                    or (
                        row.get("imf_output_gap") is not None
                        and row["imf_output_gap"] <= -2.0
                    )
                ),
                "credit_boom": (
                    private_credit_change is not None and private_credit_change >= 10.0
                ),
                "credit_bust": (
                    private_credit_change is not None and private_credit_change <= -10.0
                ),
                "rate_shock": (
                    (real_rate_change is not None and real_rate_change >= 5.0)
                    or (lending_rate_change is not None and lending_rate_change >= 5.0)
                ),
                "currency_stress": fx_change is not None and fx_change >= 0.20,
                "fiscal_stress": (
                    (debt is not None and debt >= 90.0)
                    or (net_lending is not None and net_lending <= -5.0)
                ),
                "liquidity_crisis": (
                    (traded_change is not None and traded_change <= -0.50)
                    or (market_cap_change is not None and market_cap_change <= -0.40)
                ),
                "war_or_disaster": False,
                "valuation_bubble": (
                    (market_cap is not None and market_cap >= 150.0)
                    or (market_cap_change is not None and market_cap_change >= 0.50)
                ),
                "commodity_scarcity_shock": False,
            }
    return labels_by_key


def _bis_supplemental_regimes(path: Path) -> dict[str, dict[str, Any]]:
    values: dict[tuple[str, str], list[tuple[str, float]]] = defaultdict(list)
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if not _observed(row):
                continue
            value = _float_or_none(row.get("value"))
            if value is None:
                continue
            values[(row["selected_series_id"], row["reference_area_code"])].append(
                (row["period"], value)
            )

    supplemental = {
        label: {
            "event_count": 0,
            "entity_codes": set(),
            "first_period": None,
            "last_period": None,
        }
        for label in REGIME_LABELS
    }

    def add(label: str, area: str, period: str) -> None:
        bucket = supplemental[label]
        bucket["event_count"] += 1
        bucket["entity_codes"].add(area)
        if bucket["first_period"] is None or period < bucket["first_period"]:
            bucket["first_period"] = period
        if bucket["last_period"] is None or period > bucket["last_period"]:
            bucket["last_period"] = period

    for (series_id, area), series_values in values.items():
        ordered = sorted(series_values, key=lambda item: item[0])
        by_period = {period: value for period, value in ordered}
        for period, value in ordered:
            if series_id == "bis_credit_gap_private":
                if value >= 2.0:
                    add("credit_boom", area, period)
                if value <= -2.0:
                    add("credit_bust", area, period)
            elif series_id == "bis_debt_service_private" and value >= 15.0:
                add("liquidity_crisis", area, period)
            elif series_id == "bis_house_price_real_index":
                year = int(period[:4])
                quarter = period[-2:]
                prior_period = f"{year - 1}-{quarter}"
                change = _pct_change(value, by_period.get(prior_period))
                if change is not None and change >= 0.10:
                    add("valuation_bubble", area, period)
            elif series_id == "bis_eer_real_broad":
                year = int(period[:4])
                month = period[-2:]
                prior_period = f"{year - 1}-{month}"
                change = _pct_change(value, by_period.get(prior_period))
                if change is not None and change <= -0.10:
                    add("currency_stress", area, period)

    return {
        label: {
            "event_count": bucket["event_count"],
            "entity_count": len(bucket["entity_codes"]),
            "first_period": bucket["first_period"],
            "last_period": bucket["last_period"],
        }
        for label, bucket in supplemental.items()
    }


def _family_coverage(acc: AnnualAccumulator, bis_path: Path) -> list[dict[str, Any]]:
    coverage: list[dict[str, Any]] = []
    for (source_id, family), stats in sorted(acc.family_stats.items()):
        periods = sorted(stats["periods_with_any"])
        coverage.append(
            {
                "source_id": source_id,
                "data_family": family,
                "row_count": stats["row_count"],
                "non_null_value_count": stats["non_null_value_count"],
                "coverage_ratio": _ratio(
                    stats["non_null_value_count"], stats["row_count"]
                ),
                "entity_count": len(stats["entities"]),
                "entities_with_any_value": len(stats["entities_with_any"]),
                "first_period_with_value": str(periods[0]) if periods else None,
                "last_period_with_value": str(periods[-1]) if periods else None,
            }
        )

    bis_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "row_count": 0,
            "non_null_value_count": 0,
            "entities": set(),
            "entities_with_any": set(),
            "periods_with_any": set(),
        }
    )
    with bis_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            family = row["data_family"]
            bucket = bis_stats[family]
            bucket["row_count"] += 1
            bucket["entities"].add(row["reference_area_code"])
            if _observed(row):
                bucket["non_null_value_count"] += 1
                bucket["entities_with_any"].add(row["reference_area_code"])
                bucket["periods_with_any"].add(row["period"])
    for family, stats in sorted(bis_stats.items()):
        periods = sorted(stats["periods_with_any"])
        coverage.append(
            {
                "source_id": "bis_data_portal",
                "data_family": family,
                "row_count": stats["row_count"],
                "non_null_value_count": stats["non_null_value_count"],
                "coverage_ratio": _ratio(
                    stats["non_null_value_count"], stats["row_count"]
                ),
                "entity_count": len(stats["entities"]),
                "entities_with_any_value": len(stats["entities_with_any"]),
                "first_period_with_value": periods[0] if periods else None,
                "last_period_with_value": periods[-1] if periods else None,
            }
        )
    return coverage


def _source_summaries(acc: AnnualAccumulator, bis_receipt: dict[str, Any]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for source_id, stats in sorted(acc.source_stats.items()):
        summaries.append(
            {
                "source_id": source_id,
                "grain": "country_year",
                "row_count": stats["row_count"],
                "non_null_value_count": stats["non_null_value_count"],
                "coverage_ratio": _ratio(
                    stats["non_null_value_count"], stats["row_count"]
                ),
                "entity_count": len(stats["entities"]),
                "period_count": len(stats["periods"]),
            }
        )
    panel = bis_receipt["normalized_panel"]
    summaries.append(
        {
            "source_id": "bis_data_portal",
            "grain": "reference_area_month_or_quarter",
            "row_count": panel["row_count"],
            "non_null_value_count": panel["non_null_value_count"],
            "coverage_ratio": _ratio(panel["non_null_value_count"], panel["row_count"]),
            "entity_count": panel["distinct_reference_area_count"],
            "period_count": sum(panel["frequency_counts"].values()),
        }
    )
    return summaries


def _regime_results(
    labels_by_key: dict[tuple[str, int], dict[str, bool]],
    supplemental: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for label in REGIME_LABELS:
        events = [
            (country, year)
            for (country, year), labels in labels_by_key.items()
            if labels[label]
        ]
        country_count = len({country for country, _ in events})
        years = [year for _, year in events]
        supplement = supplemental[label]
        source_ids = []
        if label in {
            "inflation_shock",
            "disinflation",
            "recession_or_growth_shock",
            "fiscal_stress",
        }:
            source_ids.extend(["world_bank_wdi", "imf_weo_sdmx"])
        if label in {
            "credit_boom",
            "credit_bust",
            "rate_shock",
            "currency_stress",
            "liquidity_crisis",
            "valuation_bubble",
        }:
            source_ids.append("world_bank_wdi")
        if supplement["event_count"]:
            source_ids.append("bis_data_portal")

        if label in {"war_or_disaster", "commodity_scarcity_shock"}:
            status = "UNRESOLVED_UNSUPPORTED_IN_INSTALLED_PANEL"
        elif label in {"liquidity_crisis", "valuation_bubble"}:
            status = "MEASURED_THIN_CURRENT_VINTAGE_PROXY"
        else:
            status = "MEASURED_CURRENT_VINTAGE"

        results.append(
            {
                "regime_label": label,
                "support_status": status,
                "definition": REGIME_DEFINITIONS[label],
                "source_ids": sorted(set(source_ids)),
                "annual_country_year_event_count": len(events),
                "annual_country_count": country_count,
                "first_annual_year": min(years) if years else None,
                "last_annual_year": max(years) if years else None,
                "supplemental_event_count": supplement["event_count"],
                "supplemental_entity_count": supplement["entity_count"],
                "limitations": _regime_limitations(label, status),
            }
        )
    return results


def _regime_limitations(label: str, status: str) -> list[str]:
    base = [
        "current-vintage labels are descriptive and cannot prove real-time forecast skill",
        "thresholds are simple first-pass gates, not final econometric regime models",
    ]
    if status == "UNRESOLVED_UNSUPPORTED_IN_INSTALLED_PANEL":
        return [
            "installed WDI, IMF WEO and BIS panels do not directly identify this regime",
            "requires a separate source-role review before use in mechanism tests",
        ]
    if label in {"liquidity_crisis", "valuation_bubble"}:
        return base + [
            "current label is a macro-market proxy and does not directly measure fund-level liquidity or security valuation",
        ]
    return base


def _write_integrated_panel(
    acc: AnnualAccumulator,
    qualities: dict[str, dict[str, Any]],
    labels_by_key: dict[tuple[str, int], dict[str, bool]],
) -> dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "country_iso3",
        "country_name",
        "year",
        "quality_tier",
        "annual_observed_count",
        "annual_possible_count",
        "annual_coverage_ratio",
        "wdi_gdp_growth",
        "imf_gdp_growth",
        "wdi_inflation",
        "imf_inflation",
        "imf_output_gap",
        "wdi_real_interest_rate",
        "wdi_lending_rate",
        "wdi_private_credit_gdp",
        "wdi_central_govt_debt_gdp",
        "imf_govt_debt_gdp",
        "wdi_net_lending_gdp",
        "imf_net_lending_gdp",
        "wdi_current_account_gdp",
        "imf_current_account_gdp",
        "wdi_fx_lcu_per_usd",
        "wdi_market_cap_gdp",
        "wdi_stocks_traded_gdp",
        *REGIME_LABELS,
    ]
    with OUTPUT_PANEL.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for key in sorted(acc.rows_by_country_year):
            country, year = key
            source_row = acc.rows_by_country_year[key]
            labels = labels_by_key[key]
            output_row: dict[str, Any] = {
                "country_iso3": country,
                "country_name": source_row["country_name"],
                "year": year,
                "quality_tier": qualities[country]["quality_tier"],
                "annual_observed_count": acc.observed_by_country_year[key],
                "annual_possible_count": acc.possible_by_country_year[key],
                "annual_coverage_ratio": _ratio(
                    acc.observed_by_country_year[key],
                    acc.possible_by_country_year[key],
                ),
            }
            for field in fieldnames[7 : 7 + 17]:
                output_row[field] = source_row.get(field, "")
            for label in REGIME_LABELS:
                output_row[label] = "true" if labels[label] else "false"
            writer.writerow(output_row)

    tier_counts = Counter(row["quality_tier"] for row in qualities.values())
    years = [year for _, year in acc.rows_by_country_year]
    return {
        "path": _repo_relative(OUTPUT_PANEL),
        "bytes": OUTPUT_PANEL.stat().st_size,
        "sha256": _sha256(OUTPUT_PANEL),
        "row_count": len(acc.rows_by_country_year),
        "country_count": len(qualities),
        "year_count": len(set(years)),
        "minimum_year": min(years),
        "maximum_year": max(years),
        "label_columns": REGIME_LABELS,
        "quality_tier_counts": {tier: tier_counts.get(tier, 0) for tier in sorted(policy.QUALITY_TIERS)},
    }


def _country_quality_summary(
    qualities: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    tier_counts = Counter(row["quality_tier"] for row in qualities.values())
    sorted_countries = sorted(
        qualities.values(),
        key=lambda row: (
            row["quality_tier"] != "high",
            -row["coverage_ratio"],
            -row["covered_family_count"],
            row["country_iso3"],
        ),
    )
    thin = sorted(
        qualities.values(),
        key=lambda row: (
            row["quality_tier"] != "sparse",
            row["coverage_ratio"],
            row["country_iso3"],
        ),
    )
    return {
        "country_count": len(qualities),
        "tier_counts": {tier: tier_counts.get(tier, 0) for tier in sorted(policy.QUALITY_TIERS)},
        "quality_score_basis": "0.60 annual observation coverage, 0.25 covered family breadth, 0.15 macro-plus-inflation decade depth",
        "top_ready_countries": sorted_countries[:20],
        "thin_country_sample": thin[:20],
    }


def build_artifact() -> dict[str, Any]:
    wdi_panel = _load_receipt_panel_path(WDI_RECEIPT_PATH)
    imf_panel = _load_receipt_panel_path(IMF_WEO_RECEIPT_PATH)
    bis_panel = _load_receipt_panel_path(BIS_RECEIPT_PATH)
    bis_receipt = _load_json(BIS_RECEIPT_PATH)

    acc = AnnualAccumulator()
    acc.ingest(source_id="world_bank_wdi", path=wdi_panel, field_map=WDI_FIELDS)
    acc.ingest(source_id="imf_weo_sdmx", path=imf_panel, field_map=IMF_WEO_FIELDS)

    qualities = _country_quality(acc)
    annual_labels = _derive_annual_regimes(acc.rows_by_country_year)
    supplemental = _bis_supplemental_regimes(bis_panel)
    integrated_panel = _write_integrated_panel(acc, qualities, annual_labels)

    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "data_bed_manifest": _file_reference(
                DATA_BED_MANIFEST_PATH,
                "source-role and mechanism-test design control",
            ),
            "wdi_public_receipt": _file_reference(
                WDI_RECEIPT_PATH,
                "World Bank WDI public acquisition receipt",
            ),
            "wdi_normalized_panel": _file_reference(
                wdi_panel,
                "World Bank WDI normalized long panel",
            ),
            "imf_weo_public_receipt": _file_reference(
                IMF_WEO_RECEIPT_PATH,
                "IMF WEO public acquisition receipt",
            ),
            "imf_weo_normalized_panel": _file_reference(
                imf_panel,
                "IMF WEO normalized long panel",
            ),
            "bis_public_receipt": _file_reference(
                BIS_RECEIPT_PATH,
                "BIS selected-series public acquisition receipt",
            ),
            "bis_normalized_panel": _file_reference(
                bis_panel,
                "BIS selected-series normalized long panel",
            ),
        },
        "source_panel_summaries": _source_summaries(acc, bis_receipt),
        "family_coverage": _family_coverage(acc, bis_panel),
        "country_quality_summary": _country_quality_summary(qualities),
        "integrated_country_year_panel": integrated_panel,
        "regime_label_results": _regime_results(annual_labels, supplemental),
        "quality_controls": {
            "input_hashes_recorded": True,
            "derived_panel_hash_recorded": True,
            "country_year_grid_preserved": True,
            "missing_values_not_imputed": True,
            "regime_thresholds_predeclared_in_builder": True,
            "unsupported_regime_labels_explicitly_unresolved": True,
            "no_candidate_backtest_or_allocation_computed": True,
            "capital_authority_absent": True,
        },
        "open_blockers": [
            "current-vintage labels cannot be used as point-in-time forecast evidence",
            "war/disaster and commodity-scarcity regime labels lack direct installed country-period sources",
            "country equity, bond, FX-hedged, valuation and security-level factor histories remain outside the open public panel",
            "BIS country codes are preserved as reference areas and are not force-mapped into ISO3 without a separate source-role review",
        ],
    }
    issues = policy.validate_integrated_quality_regime_map(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_markdown(path: Path, payload: dict[str, Any]) -> None:
    country_summary = payload["country_quality_summary"]
    regime_rows = payload["regime_label_results"]
    lines = [
        "# V22 Layer 1 Integrated Quality And Regime Map V1",
        "",
        f"**As of:** {payload['as_of_date']}",
        "",
        "**Status:** Current-vintage data-quality and descriptive-regime map installed. No forecast-skill claim, candidate admission, allocation or trading authority.",
        "",
        "## Source Panels",
        "",
        "| Source | Grain | Rows | Non-null | Coverage | Entities | Periods |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for source in payload["source_panel_summaries"]:
        lines.append(
            "| {source_id} | {grain} | {rows} | {non_null} | {coverage:.1%} | {entities} | {periods} |".format(
                source_id=source["source_id"],
                grain=source["grain"],
                rows=source["row_count"],
                non_null=source["non_null_value_count"],
                coverage=source["coverage_ratio"],
                entities=source["entity_count"],
                periods=source["period_count"],
            )
        )

    lines.extend(
        [
            "",
            "## Country Quality",
            "",
            f"- Countries scored: {country_summary['country_count']}",
            f"- Quality tiers: {country_summary['tier_counts']}",
            f"- Basis: {country_summary['quality_score_basis']}",
            "",
            "## Regime Coverage",
            "",
            "| Regime | Status | Annual country-years | Annual countries | Supplemental events |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for regime in regime_rows:
        lines.append(
            "| {label} | {status} | {annual} | {countries} | {supplemental} |".format(
                label=regime["regime_label"],
                status=regime["support_status"],
                annual=regime["annual_country_year_event_count"],
                countries=regime["annual_country_count"],
                supplemental=regime["supplemental_event_count"],
            )
        )

    lines.extend(
        [
            "",
            "## Open Blockers",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in payload["open_blockers"])
    lines.extend(
        [
            "",
            "This artifact can feed mechanism-prior research and candidate origination. It cannot admit a candidate, authorize a learning pilot, allocate, order or trade.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(
        json.dumps(
            policy.summarize_integrated_quality_regime_map(OUTPUT_JSON),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
