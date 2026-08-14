from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


TARGET_ORDER = (
    "cash_EUR_overnight", "global_equity", "nominal_EUR_government_bonds",
    "EUR_inflation_linked_bonds", "physical_gold", "broad_commodities",
)
HOSTS = ("etf.dws.com", "www.ssga.com", "www.ishares.com")
LIMITS = {
    "maximum_targets": 6,
    "maximum_URLs_per_target": 1,
    "maximum_redirects": 5,
    "maximum_response_bytes_per_URL": 25_000_000,
    "timeout_seconds_per_URL": 60,
}
PROHIBITED = (
    "market_price_NAV_return_index_level_yield_distribution_or_FX_series_endpoint",
    "sample_or_trial_series_request",
    "bulk_index_constituent_or_history_download",
    "provider_sales_or_support_contact",
    "price_quote_or_license_negotiation",
    "subscription_purchase_or_plan_upgrade",
    "proxy_splice_or_admission",
    "SP2b_power_equivalence_or_empirical_test",
    "historical_PIT_feature_calibration_ranking_selection_or_owner_option",
    "allocation_deployment_order_or_trade",
)
AUTHORITY_KEYS = (
    "implementation", "run_execution", "public_document_GET_or_download",
    "existing_entitlement_metadata_read", "provider_contact_or_RFI",
    "economic_value_access", "sample_trial_or_subscription", "proxy_or_splice_admission",
    "SP2b_design_or_testing", "historical_PIT_feature_calibration_or_selection",
    "owner_option_policy_or_mandate_conclusion", "allocation_deployment_orders_or_trades",
)
SECTION_SHA256 = {
    "bindings": "b31d4322d7e1c926b3bd9daabeb48bf901037750eaa36359daa84dfc0371049d",
    "sequence": "1258f33f37cd400c62a40960e8184de6d6644b89e4b342cc10209eee881d363d",
    "targets": "5f45cd9f5d632a47a3404052c4f483e016d9a71e6ec96b624a58b2e55fc1e0fe",
    "existing_entitlement_reconciliation": "dae638e4a66ec0ee0b8e1388472151b6e8a05f756c15e6b3ba998e3e0407ebb7",
    "network_and_storage_controls": "82481f14a7f30d71a5b250f29af76a051b7cdcf90888744e86e519adf428aecc",
    "incidental_value_policy": "63377c84074b26020374101ba9cda7652eb05f633ace739c8f8ebf29c65a8483",
    "prohibited_operations": "9e4c2f9a8a39f7407c7a8c05cbd9c2a71d842aacf6c19ba4262558e489de25e1",
    "success_and_stop_rules": "98c88817422825e0db4951ebd635d2995616e027f13af3fd0c42afb631b428a6",
    "requested_future_owner_authority": "68f47469a7956daa7b8d2a130d62b7d3e7d8154f5dfd27a0b54dcc2677e3b2e3",
    "authority": "f1ce9453c0104a06589e9a8a3f87d4b610316e78f771c401db7ab74eb207ff7d",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def validate_design(payload: Mapping[str, Any], repo_root: Path) -> None:
    if payload.get("artifact") != "strategic_policy_metadata_acquisition_design_v1":
        raise ValueError("unexpected artifact")
    if _canonical_sha256(payload["bindings"]) != SECTION_SHA256["bindings"]:
        raise ValueError("exact bindings contract changed")
    for binding in payload["bindings"].values():
        if _sha256(repo_root / binding["path"]) != binding["sha256"]:
            raise ValueError("binding mismatch")
    targets = payload["targets"]
    if tuple(target["target_id"] for target in targets) != TARGET_ORDER:
        raise ValueError("target universe changed")
    if len(targets) != LIMITS["maximum_targets"]:
        raise ValueError("target count changed")
    for target in targets:
        if len(target["urls"]) != LIMITS["maximum_URLs_per_target"]:
            raise ValueError("URL count changed")
        if len(target["allowed_fields"]) != len(set(target["allowed_fields"])):
            raise ValueError("duplicate allowed field")
        for url in target["urls"]:
            parsed = urlparse(url)
            if parsed.scheme != "https" or parsed.hostname not in HOSTS:
                raise ValueError("URL outside allowlist")
    controls = payload["network_and_storage_controls"]
    if tuple(controls["allowed_hosts"]) != HOSTS:
        raise ValueError("host allowlist changed")
    for key, expected in LIMITS.items():
        if controls[key] != expected:
            raise ValueError("network limit changed")
    if tuple(payload["prohibited_operations"]) != PROHIBITED:
        raise ValueError("prohibited operation semantics changed")
    if tuple(payload["authority"]) != AUTHORITY_KEYS or any(payload["authority"].values()):
        raise ValueError("authority schema changed or opened")
    requested = payload["requested_future_owner_authority"]
    allowed_true = {
        "one_exact_run_after_clean_implementation_review",
        "read_existing_non_value_entitlement_metadata",
        "GET_six_exact_public_URLs_and_archive_raw_bytes",
        "extract_only_allowlisted_metadata",
        "emit_private_registry_and_hash_only_public_receipt",
    }
    if {key for key, value in requested.items() if value is True} != allowed_true:
        raise ValueError("requested authority broadened or narrowed")
    if any(value is not False for key, value in requested.items() if key not in allowed_true):
        raise ValueError("prohibited requested authority opened")
    for section, expected_sha256 in SECTION_SHA256.items():
        if _canonical_sha256(payload[section]) != expected_sha256:
            raise ValueError(f"exact {section} contract changed")
