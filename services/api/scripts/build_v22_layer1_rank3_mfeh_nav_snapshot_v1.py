"""Build the V22 Rank 3 MFEH official NAV snapshot from bound issuer bytes."""

from __future__ import annotations

import hashlib
import html
import json
import pathlib
import re
import sys
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, Mapping
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy import v22_layer1_rank3_mfeh_nav_snapshot as policy  # noqa: E402


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-mfeh-nav-snapshot-v1-2026-08-20.md"

DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
IDENTITY_RECONCILIATION_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-identity-reconciliation-v1-2026-08-20.json"
CONTROLLED_TRANSLATION_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-controlled-translation-review-v1-2026-08-20.json"


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[str] = []

    def handle_data(self, data: str) -> None:
        text = " ".join(html.unescape(data).split())
        if text:
            self.tokens.append(text)


def _sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_path(path: pathlib.Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def _file_reference(path: pathlib.Path, role: str) -> dict[str, str]:
    return {"path": _repo_path(path), "sha256": _sha256(path), "role": role}


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _document_binding(payload: Mapping[str, Any], document_id: str) -> dict[str, Any]:
    matches = [
        item for item in payload["document_bindings"]
        if item.get("document_id") == document_id
    ]
    if len(matches) != 1:
        raise ValueError(f"document binding not unique: {document_id}")
    return dict(matches[0])


def _parse_nav(data: bytes) -> dict[str, Any]:
    parser = _TextExtractor()
    parser.feed(data.decode("utf-8", errors="replace"))
    tokens = parser.tokens
    try:
        start = next(
            index for index, token in enumerate(tokens)
            if token.lower().startswith("net asset value")
        )
    except StopIteration:
        raise ValueError("issuer NAV field not found") from None
    window = tokens[start + 1:start + 18]
    value_token = next(
        (
            token for token in window
            if re.fullmatch(r"[A-Z]{3}\s+[0-9]+(?:\.[0-9]+)?", token)
        ),
        None,
    )
    date_token = next(
        (
            token for token in window
            if re.search(r"\b\d{2}/\d{2}/\d{4}\b", token)
        ),
        None,
    )
    if value_token is None or date_token is None:
        raise ValueError("issuer NAV value/date not found")
    currency, value = value_token.split()
    match = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", date_token)
    if match is None:
        raise ValueError("issuer NAV date parse failed")
    as_of = datetime.strptime(match.group(1), "%m/%d/%Y").date().isoformat()
    return {"nav_currency": currency, "nav_value": float(value), "nav_as_of_date": as_of}


def build_artifact() -> dict[str, Any]:
    binding_payload = _load_json(DOCUMENT_BINDING_PATH)
    identity = _load_json(IDENTITY_RECONCILIATION_PATH)
    translation = _load_json(CONTROLLED_TRANSLATION_REVIEW_PATH)
    binding = _document_binding(binding_payload, policy.SOURCE_DOCUMENT_ID)
    if identity["identity_gate_result"]["core_identity_matched"] is not True:
        raise ValueError("MFEH identity reconciliation not complete")
    if translation["translation_review_result"]["translation_completed"] is not True:
        raise ValueError("MFEH translation review not complete")
    private_archive = binding["private_archive"]
    archive_path = REPO_ROOT / private_archive["path"]
    if _sha256(archive_path) != private_archive["sha256"]:
        raise ValueError("MFEH issuer archive hash mismatch")
    nav = _parse_nav(archive_path.read_bytes())
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "hash-bound MFEH issuer product page containing the NAV field",
            ),
            "mfeh_identity_reconciliation": _file_reference(
                IDENTITY_RECONCILIATION_PATH,
                "MFEH identity reconciliation; still no product selection",
            ),
            "controlled_translation_review": _file_reference(
                CONTROLLED_TRANSLATION_REVIEW_PATH,
                "MFEH controlled translation review; no legal equivalence claim",
            ),
        },
        "source_binding": {
            "document_id": binding["document_id"],
            "url": binding["url"],
            "final_url": binding["final_url"],
            "http_status": binding["http_status"],
            "content_type": binding["content_type"],
            "content_length_bytes": binding["content_length_bytes"],
            "retrieved_at": binding["retrieved_at"],
            "private_archive": {
                "path": private_archive["path"],
                "sha256": private_archive["sha256"],
                "bytes": private_archive["bytes"],
                "mode": private_archive["mode"],
            },
        },
        "nav_fact": {
            "instrument_id": "managed-futures-imgp-mfeh",
            "isin": "LU3359622902",
            "source_label": "issuer_product_page_net_asset_value",
            "fact_status": "PARSED_FROM_BOUND_ISSUER_HTML",
            **nav,
        },
        "interpretation": {
            "result_label": "OFFICIAL_NAV_SNAPSHOT_ONLY_NOT_NAV_DEVIATION_GATE",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "A bound official MFEH issuer page contains a current NAV field and was reduced to a public NAV fact.",
                "The NAV fact is useful for future NAV-deviation pairing, but it is not return evidence or a product-selection signal.",
                "MFEH still needs future read-only quote/depth observations before any execution/NAV-deviation review.",
            ],
            "remaining_blockers": [
                "Activate a MFEH read-only execution-evidence schedule only after explicit owner authorization.",
                "Collect paired MFEH quote/depth observations in pre-registered future windows.",
                "Resolve Dutch tax and withholding treatment before any after-tax comparison or selection update.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "official_bound_source_verified": True,
            "private_archive_hash_verified": True,
            "nav_fact_parsed": True,
            "raw_html_published": False,
            "performance_or_return_inputs_used": False,
            "nav_deviation_gate_completed": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Draft the MFEH read-only quote/depth and NAV-deviation evidence plan.",
            "Do not add MFEH to the live scheduler without explicit owner activation.",
            "Pair any future eligible quote/depth observations with official NAV snapshots dated within the staleness rule.",
            "Keep exact selection, admission, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_nav_snapshot(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: pathlib.Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: pathlib.Path, payload: Mapping[str, Any]) -> None:
    nav = payload["nav_fact"]
    source = payload["source_binding"]
    lines = [
        "# V22 Layer 1 Rank 3 MFEH NAV Snapshot",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## NAV Fact",
        "",
        f"- NAV: {nav['nav_currency']} {nav['nav_value']}",
        f"- As of: {nav['nav_as_of_date']}",
        f"- Source: {source['url']}",
        f"- Private archive SHA-256: {source['private_archive']['sha256']}",
        "",
        "## Boundary",
        "",
        "This is an official NAV snapshot only. It is not a NAV-deviation gate result, product selection, candidate admission, allocation, order or trade authority.",
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_nav_snapshot(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
