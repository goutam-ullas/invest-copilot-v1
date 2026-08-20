"""Build the V22 Rank 3 MFEH translation-review gate request."""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_rank3_mfeh_translation_gate_request as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-mfeh-translation-gate-request-v1-2026-08-20.md"

DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
SEMANTIC_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"
EXACT_SELECTION_RUBRIC_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.json"


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "sha256": _sha256_path(path),
        "role": role,
    }


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _binding_by_document_id(binding: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(item["document_id"]): item for item in binding["document_bindings"]}


def _recheck_url(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0 Safari/537.36"
            ),
            "Accept": "application/pdf,text/html;q=0.9,*/*;q=0.8",
        },
        method="GET",
    )
    checked_at = datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            status = response.getcode()
            final_url = response.geturl()
            content_type = response.headers.get("Content-Type", "unknown")
    except urllib.error.HTTPError as error:
        raw = error.read()
        status = error.code
        final_url = error.geturl()
        content_type = error.headers.get("Content-Type", "unknown")
    digest = hashlib.sha256(raw).hexdigest() if status == 200 and raw else None
    return {
        "checked_at": checked_at,
        "url": url,
        "http_status": status,
        "final_url": final_url,
        "content_type": content_type,
        "content_length_bytes": len(raw),
        "sha256": digest,
    }


def _require_mfeh_block(binding: Mapping[str, Any], semantic: Mapping[str, Any], rubric: Mapping[str, Any]) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    documents = _binding_by_document_id(binding)
    english = documents["mfeh_kid_en_issuer_advertised_current_404"]
    german = documents["mfeh_kid_de_issuer_pdf"]
    if english["status"] != "MISSING_CURRENT_HTTP_404" or english["http_status"] != 404:
        raise ValueError("MFEH English KID is no longer a current HTTP 404 blocker")
    if english.get("private_archive") is not None or english.get("sha256") is not None:
        raise ValueError("MFEH missing English KID unexpectedly has archived bytes")
    if german["status"] != "BOUND" or german["private_archive"]["sha256"] != german["sha256"]:
        raise ValueError("MFEH German KID is not bound as an alternate official-language source")
    reviews = {item["subject_id"]: item for item in semantic["subject_semantic_reviews"]}
    mfeh_semantic = reviews["managed-futures-imgp-mfeh"]
    if mfeh_semantic["gate_status"] != "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW":
        raise ValueError("MFEH semantic gate is not blocked on English KID or translation review")
    applications = {item["subject_id"]: item for item in rubric["applications"]}
    mfeh_application = applications["managed-futures-imgp-mfeh"]
    if mfeh_application["overall_status"] != "HARD_BLOCKED_NOT_SELECTED":
        raise ValueError("MFEH exact-selection application is not hard-blocked")
    if mfeh_application["exact_product_selected"] is not False:
        raise ValueError("MFEH is unexpectedly selected")
    return english, german


def build_artifact() -> dict[str, Any]:
    binding = _load_json(DOCUMENT_BINDING_PATH)
    semantic = _load_json(SEMANTIC_REVIEW_PATH)
    rubric = _load_json(EXACT_SELECTION_RUBRIC_PATH)
    english, german = _require_mfeh_block(binding, semantic, rubric)
    english_recheck = _recheck_url(str(english["url"]))
    generated_at = datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds")
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": generated_at,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "official MFEH document binding with English KID 404 and German KID bytes",
            ),
            "semantic_review": _file_reference(
                SEMANTIC_REVIEW_PATH,
                "semantic review preserving MFEH document blocker",
            ),
            "exact_selection_rubric": _file_reference(
                EXACT_SELECTION_RUBRIC_PATH,
                "exact-selection rubric preserving MFEH hard block and no-selection status",
            ),
        },
        "english_kid_recheck": english_recheck,
        "translation_gate_request": {
            "decision_status": "OWNER_DECISION_REQUIRED_NOT_RECORDED",
            "allowed_owner_responses": [
                "APPROVE_TRANSLATION_REVIEW_GATE",
                "REJECT_TRANSLATION_REVIEW_GATE",
            ],
            "default_until_owner_decision": "MFEH_REMAINS_HARD_BLOCKED",
            "proposed_translation_workflow": [
                "Use only the bound official German KID archive as the translation source.",
                "Translate identity, risk, cost, holding-period, hedge and disclosure fields into English working notes.",
                "Cross-check translated fields against the English factsheet, issuer product page, shared prospectus and DBMFE English KID where shared semantics apply.",
                "Record any translation ambiguity, source mismatch, stale document date or hedge/cost discrepancy as a hard blocker.",
                "Preserve the German KID as the legal source; the translation is a supporting review artifact only.",
            ],
            "required_review_checks": [
                "Confirm ISIN LU3359622902 and share-class name match the MFEH issuer, exchange and IBKR identity records.",
                "Confirm KID date, language, version and source URL match the bound German archive.",
                "Extract risk indicator, recommended holding period and loss-protection disclosure without using performance content.",
                "Extract ongoing, transaction, entry, exit and conversion cost fields and compare them to the English factsheet.",
                "Confirm EUR HP or passive-hedged terminology and compare with issuer hedge flags and prospectus HP definitions.",
                "Confirm the review creates no tax, legal, product-selection, admission, capital, order or trade authority.",
            ],
            "forbidden_uses": [
                "Do not treat machine translation as legal equivalence to an English KID.",
                "Do not pass MFEH document availability without owner approval and an explicit follow-on translation-review artifact.",
                "Do not use translated performance scenarios, past performance, backtests or return tables for selection.",
                "Do not select MFEH, admit it as a candidate, authorize a learning pilot, allocate capital, place orders or trade.",
            ],
        },
        "interpretation": {
            "result_label": "TRANSLATION_GATE_REQUEST_ONLY_NOT_MFEH_DOCUMENT_PASS",
            "mfeh_document_gate_passed": False,
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "The issuer-advertised MFEH English KID was rechecked and remains unavailable.",
                "The German KID is current, official and hash-bound, but cannot silently substitute for English review.",
                "A translation-review route is available only if the owner explicitly approves that gate.",
                "Until then, MFEH stays hard-blocked and unselected.",
            ],
            "remaining_blockers": [
                "Owner approval or rejection of the translation-review gate.",
                "If approved, a follow-on translated semantic-review artifact with discrepancy controls.",
                "MFEH identity reconciliation across issuer, Deutsche Boerse/Xetra and IBKR.",
                "Vehicle-specific tax evidence and prospective execution/NAV-deviation evidence.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "english_kid_rechecked": True,
            "english_kid_still_missing": True,
            "german_kid_bound_as_source": german["sha256"] == german["private_archive"]["sha256"],
            "owner_translation_gate_approved": False,
            "mfeh_document_gate_passed": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Ask the owner to approve or reject the MFEH translation-review gate.",
            "If approved, build a separate translated semantic-review artifact from the bound German KID.",
            "If rejected, keep MFEH hard-blocked until an English KID is available.",
            "Continue DBMFE read-only execution, NAV-deviation, tax and owner currency-policy gates in parallel.",
        ],
    }
    issues = policy.validate_translation_gate_request(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    request = payload["translation_gate_request"]
    recheck = payload["english_kid_recheck"]
    lines = [
        "# V22 Layer 1 Rank 3 MFEH Translation-Gate Request",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "MFEH remains hard-blocked. The issuer-advertised English KID was rechecked and "
            "still did not return a usable current document. A German KID is hash-bound, but it "
            "can only support review after explicit owner approval of a translation gate."
        ),
        "",
        f"- English KID HTTP status: {recheck['http_status']}",
        f"- English KID content length: {recheck['content_length_bytes']} bytes",
        f"- Owner decision status: {request['decision_status']}",
        f"- Default until decision: {request['default_until_owner_decision']}",
        "",
        "## Allowed Owner Responses",
        "",
    ]
    lines.extend(f"- {item}" for item in request["allowed_owner_responses"])
    lines.extend(
        [
            "",
            "## Boundary",
            "",
            (
                "This artifact does not pass the MFEH document gate, select a product, admit a "
                "candidate, authorize a learning pilot, allocate capital, place orders or trade."
            ),
            "",
            "## Next Actions",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_translation_gate_request(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
