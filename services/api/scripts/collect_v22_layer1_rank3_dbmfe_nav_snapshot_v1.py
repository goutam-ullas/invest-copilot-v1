from __future__ import annotations

import argparse
import hashlib
import html
import json
import pathlib
import re
import sys
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, Mapping
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy import v22_layer1_rank3_dbmfe_nav_snapshot as policy  # noqa: E402


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS_ROOT = REPO_ROOT / "docs/fund"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
PRIVATE_ROOT = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/nav-snapshots"
    / "v22-rank3-dbmfe-v1-2026-08-20"
)

EXECUTION_NAV_PLAN_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-execution-nav-deviation-plan-v1-2026-08-20.json"
)
DOCUMENT_BINDING_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
)
CURRENCY_POLICY_MEMO_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-currency-policy-decision-memo-v1-2026-08-20.json"
)
OUTPUT_JSON_PATH = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-nav-snapshot-v1-2026-08-20.md"


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[str] = []

    def handle_data(self, data: str) -> None:
        text = " ".join(html.unescape(data).split())
        if text:
            self.tokens.append(text)


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _repo_path(path: pathlib.Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def _file_reference(path: pathlib.Path, role: str) -> dict[str, str]:
    return {"path": _repo_path(path), "sha256": _sha256(path), "role": role}


def _fetch(url: str) -> tuple[str, bytes, str, int]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 V22Rank3DBMFENavSnapshot/1.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "identity",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        status = int(getattr(response, "status", response.getcode()))
        final_url = str(response.geturl())
        content_type = str(response.headers.get("Content-Type", ""))
        data = response.read()
    return final_url, data, content_type, status


def _archive_bytes(data: bytes, *, retrieved_at: datetime) -> pathlib.Path:
    PRIVATE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    PRIVATE_ROOT.chmod(0o700)
    stamp = retrieved_at.astimezone(ZoneInfo("UTC")).strftime("%Y%m%dT%H%M%S.%fZ")
    path = PRIVATE_ROOT / f"{stamp}-dbmfe-issuer-product-page.html"
    path.write_bytes(data)
    path.chmod(0o600)
    return path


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
    retrieved_at = datetime.now(ZoneInfo("Europe/Amsterdam"))
    final_url, data, content_type, status = _fetch(policy.SOURCE_URL)
    if status != 200:
        raise RuntimeError(f"issuer NAV source returned HTTP {status}")
    archive_path = _archive_bytes(data, retrieved_at=retrieved_at)
    nav = _parse_nav(data)
    return {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": retrieved_at.isoformat(timespec="seconds"),
        "owner_profile_id": OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": dict(policy.AUTHORITY),
        "policy": dict(policy.POLICY),
        "input_references": {
            "execution_nav_deviation_plan": _file_reference(
                EXECUTION_NAV_PLAN_PATH,
                "execution/NAV-deviation plan that required a sealed daily NAV collector",
            ),
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "prior official DBMFE document binding and issuer URL lineage",
            ),
            "currency_policy_decision_memo": _file_reference(
                CURRENCY_POLICY_MEMO_PATH,
                "currency-policy decision request; DBMFE remains unselected",
            ),
        },
        "source_retrieval": {
            "url": policy.SOURCE_URL,
            "final_url": final_url,
            "http_status": status,
            "content_type": content_type,
            "content_length_bytes": len(data),
            "retrieved_at": retrieved_at.isoformat(timespec="seconds"),
            "retrieval_method": "urllib.request with browser-like headers and Accept-Encoding: identity",
            "private_archive": {
                "path": _repo_path(archive_path),
                "sha256": _sha256(archive_path),
                "bytes": len(data),
                "mode": "0600",
            },
        },
        "nav_fact": {
            "instrument_id": "managed-futures-imgp-r-eur",
            "isin": "LU2951555403",
            "source_label": "issuer_product_page_net_asset_value",
            "fact_status": "PARSED_FROM_ISSUER_HTML",
            **nav,
        },
        "interpretation": {
            "result_label": "OFFICIAL_NAV_SNAPSHOT_ONLY_NOT_NAV_DEVIATION_GATE",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "A current official issuer page was archived privately and reduced to a public NAV fact.",
                "This resolves the collector/parser implementation blocker for one DBMFE NAV snapshot.",
                "The NAV snapshot still needs paired eligible quote/depth observations before NAV-deviation evidence can be reviewed.",
            ],
            "remaining_blockers": [
                "Collect paired DBMFE quote/depth observations in pre-registered windows.",
                "Build the paired execution/NAV-deviation review after provisional evidence sufficiency.",
                "Resolve owner currency-policy decision and Dutch tax evidence before exact-selection updates.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "official_source_retrieved": True,
            "private_archive_hash_recorded": True,
            "nav_fact_parsed": True,
            "raw_html_published": False,
            "performance_or_return_inputs_used": False,
            "nav_deviation_gate_completed": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Run the read-only DBMFE scheduler during the next due quote/depth window.",
            "Pair eligible quote/depth observations with official NAV snapshots dated within the staleness rule.",
            "Build a provisional execution/NAV-deviation review only after minimum evidence sufficiency.",
            "Keep exact selection, admission, allocation, orders and trades closed.",
        ],
    }


def write_markdown(artifact: Mapping[str, Any], path: pathlib.Path) -> None:
    nav = artifact["nav_fact"]
    source = artifact["source_retrieval"]
    lines = [
        "# V22 Layer 1 Rank 3 DBMFE NAV Snapshot",
        "",
        f"Generated: {artifact['generated_at']}",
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
    lines.extend(f"- {item}" for item in artifact["next_actions"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect the V22 Rank 3 DBMFE NAV snapshot")
    parser.add_argument("--json-output", type=pathlib.Path, default=OUTPUT_JSON_PATH)
    parser.add_argument("--md-output", type=pathlib.Path, default=OUTPUT_MD_PATH)
    args = parser.parse_args()

    artifact = build_artifact()
    issues = policy.validate_nav_snapshot(artifact)
    if issues:
        raise RuntimeError(f"invalid artifact: {issues}")
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_markdown(artifact, args.md_output)
    print(json.dumps(policy.summarize_nav_snapshot(args.json_output), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
