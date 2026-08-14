"""Final D4 ECB completion: one retained index and three untouched documents."""

from __future__ import annotations

import csv
import io
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

import requests

from scripts import acquire_d4_extended_sources_v1 as base
from scripts import acquire_d4_source_continuation_v1 as prior


REPO_ROOT = Path(__file__).resolve().parents[3]
RETAINED_INDEX = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-continuation-v1/ecb_cash/estr-index.csv"
RETAINED_INDEX_SHA256 = "9e7684cc3cc7b314fc1eadea8e469e3db1bc9038604afb822876cf86c4cce512"
OUTPUT_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-ecb-final-context-v1"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/d4-ecb-final-context-public-receipt-2026-08-15.json"
REQUEST_PATH = "docs/fund/d4-ecb-final-context-owner-decision-request-2026-08-14.md"
REQUEST_SHA256 = "c6e8ec6029c31155edc3f4ecd7aa28c3d32957ea65096f1a0c2b897505a3542f"
ACCEPTANCE_PATH = "docs/fund/d4-ecb-final-context-owner-acceptance-2026-08-15.json"

FINAL_ARTIFACTS = [
    ("transition.html", "https://www.ecb.europa.eu/stats/euro-short-term-rates/interest_rate_benchmarks/WG_euro_risk-free_rates/html/transition.en.html", "html"),
    ("compounding-rules.pdf", "https://www.ecb.europa.eu/stats/euro-short-term-rates/interest_rate_benchmarks/WG_euro_risk-free_rates/shared/pdf/ecb.Compounded_euro_short-term_rate_calculation_rules.sv.pdf", "pdf"),
    ("terms.html", "https://www.ecb.europa.eu/services/disclaimer/html/index.en.html", "html"),
]
HOSTS = {"ecb.europa.eu", "www.ecb.europa.eu"}
CONTACTED_URLS = prior.CONTACTED_PREDECESSOR_URLS | {
    prior.CONTINUATION["aqr_commodities"]["artifacts"][0][1],
    prior.CONTINUATION["world_bank_gold"]["artifacts"][0][1],
    prior.CONTINUATION["ecb_cash"]["artifacts"][0][1],
    prior.CONTINUATION["ecb_cash"]["artifacts"][1][1],
}
FINAL_URLS = {url for _, url, _ in FINAL_ARTIFACTS}

TRUE_AUTHORITY = {"implementation", "synthetic_testing", "independent_review", "offline_validation_of_retained_compounded_index", "one_request_for_each_of_three_unrequested_ecb_documents"}
FALSE_AUTHORITY = {"repeat_request_for_any_prior_d4_url", "outcome_construction", "calibration", "selection", "admission", "allocation", "deployment", "orders", "trades"}


def validate_acceptance() -> None:
    if base.sha256_bytes((REPO_ROOT / REQUEST_PATH).read_bytes()) != REQUEST_SHA256:
        raise ValueError("final ECB request hash differs")
    body = base._load_json(REPO_ROOT / ACCEPTANCE_PATH)
    expected_keys = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "owner_identity", "accepted_request", "owner_statement", "authorization"}
    if set(body) != expected_keys or body.get("schema_version") != "1.0" or body.get("artifact") != "d4_ecb_final_context_owner_acceptance" or body.get("as_of_date") != "2026-08-15" or body.get("owner_profile_id") != "pilot_project_owner_personal_fund" or body.get("owner_identity") != "contact@example.com" or body.get("owner_statement") != "accepted":
        raise ValueError("final ECB acceptance identity differs")
    if body.get("accepted_request") != {"path": REQUEST_PATH, "sha256": REQUEST_SHA256}:
        raise ValueError("final ECB request binding differs")
    authority = body.get("authorization", {})
    if set(authority) != TRUE_AUTHORITY | FALSE_AUTHORITY or any(authority.get(key) is not True for key in TRUE_AUTHORITY) or any(authority.get(key) is not False for key in FALSE_AUTHORITY):
        raise ValueError("final ECB authority differs")


def validate_retained_index() -> dict[str, Any]:
    body = RETAINED_INDEX.read_bytes()
    if base.sha256_bytes(body) != RETAINED_INDEX_SHA256:
        raise ValueError("retained compounded-index hash differs")
    rows = list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
    if not rows:
        raise ValueError("retained compounded index is empty")
    for row in rows:
        if row["KEY"] != "EST.B.EU000A2QQF08.CI" or row["FREQ"] != "B" or row["DATA_TYPE_EST"] != "CI" or row["UNIT_MEASURE"] != "IX" or row["UNIT_INDEX_BASE"] not in {"", None}:
            raise ValueError("retained compounded-index metadata differs")
        if row["TITLE"] != "Compounded euro short-term rate index (1 Oct 2019 = 100)" or row["TITLE_COMPL"] != row["TITLE"] or not math.isfinite(float(row["OBS_VALUE"])):
            raise ValueError("retained compounded-index title or observation differs")
    dates = [date.fromisoformat(row["TIME_PERIOD"]) for row in rows]
    expected = base._target_business_days(date(2019, 10, 1), date(2026, 8, 3))
    if dates != sorted(set(dates)) or set(dates) != expected or len(rows) != 1751:
        raise ValueError("retained compounded-index calendar differs")
    return {"series_key": "EST.B.EU000A2QQF08.CI", "frequency": "B", "data_type": "CI", "unit_measure": "IX", "index_base": "1 Oct 2019 = 100", "row_count": len(rows), "first_date": dates[0].isoformat(), "last_date": dates[-1].isoformat()}


def _fetch(url: str, get: Callable[..., Any]) -> tuple[Any, list[str]]:
    current = url
    redirects: list[str] = []
    for _ in range(6):
        base._validate_url(current, HOSTS)
        response = get(current, timeout=180, allow_redirects=False, stream=True, headers={"User-Agent": "invest-copilot-owner-research/1.0"})
        if response.status_code in {301, 302, 303, 307, 308}:
            from urllib.parse import urljoin
            target = urljoin(current, response.headers.get("Location", ""))
            base._validate_url(target, HOSTS)
            if target in CONTACTED_URLS or target in FINAL_URLS:
                raise ValueError("redirect targets a reserved D4 URL")
            redirects.append(current)
            current = target
            continue
        base._validate_url(response.url, HOSTS)
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        return response, redirects
    raise ValueError("redirect limit exceeded")


def validate_document(filename: str, kind: str, body: bytes) -> dict[str, Any]:
    if kind == "pdf":
        return prior.validate_new_artifact("ecb_cash", filename, kind, body)
    return base.validate_artifact("ecb_cash", filename, kind, body, REPO_ROOT)


def run(get: Callable[..., Any] = requests.get, *, synthetic: bool = False, output_root: Path = OUTPUT_ROOT) -> dict[str, Any]:
    if not synthetic and (get is not requests.get or output_root.resolve() != OUTPUT_ROOT.resolve()):
        raise ValueError("production final ECB run must use canonical transport and root")
    if FINAL_URLS & CONTACTED_URLS or len(FINAL_URLS) != 3:
        raise ValueError("final ECB endpoint set differs")
    retained = validate_retained_index()
    marker = output_root / "attempt-consumed.json"
    if marker.exists():
        return recover(output_root)
    base._write_once(marker, (json.dumps({"consumed_at": datetime.now(timezone.utc).isoformat()}, sort_keys=True) + "\n").encode("ascii"))
    records: list[dict[str, Any]] = []
    status, failure = "completed", None
    try:
        for filename, url, kind in FINAL_ARTIFACTS:
            response, redirects = _fetch(url, get)
            body = base._read_bounded_response(response)
            base._write_once(output_root / filename, body)
            record = {"filename": filename, "requested_url": url, "final_url": response.url, "redirect_chain": redirects, "retrieved_at": datetime.now(timezone.utc).isoformat(), "http_status": response.status_code, "headers": dict(response.headers), "bytes": len(body), "sha256": base.sha256_bytes(body), "validation": {"status": "pending"}}
            records.append(record)
            try:
                content_length = response.headers.get("Content-Length")
                if content_length and not response.headers.get("Content-Encoding") and int(content_length) != len(body):
                    raise ValueError("response Content-Length differs")
                if any(key.lower() in {"x-next-page", "x-continuation-token"} for key in response.headers):
                    raise ValueError("unexpected continuation metadata")
                record["validation"] = {"status": "passed", "evidence": validate_document(filename, kind, body)}
            except Exception as exc:
                record["validation"] = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
                raise
    except Exception as exc:
        status, failure = "terminal_failure", f"{type(exc).__name__}: {exc}"
    private = {"schema_version": "1.0", "artifact": "d4_ecb_final_context_private_receipt", "status": status, "retained_index_validation": retained, "records": records, "failure": failure}
    receipt_bytes = (json.dumps(private, indent=2, sort_keys=True) + "\n").encode("utf-8")
    base._write_once(output_root / "private-receipt.json", receipt_bytes)
    return {"status": status, "retained_index_validation_passed": True, "new_artifact_count": len(records), "private_receipt_sha256": base.sha256_bytes(receipt_bytes), "failure_reason": failure}


def recover(output_root: Path = OUTPUT_ROOT) -> dict[str, Any]:
    receipt_path = output_root / "private-receipt.json"
    if not receipt_path.exists():
        return {"status": "terminal_failure", "retained_index_validation_passed": False, "new_artifact_count": 0, "private_receipt_sha256": None, "failure_reason": "attempt consumed before private receipt"}
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes, object_pairs_hook=base._reject_duplicate_keys)
    if set(receipt) != {"schema_version", "artifact", "status", "retained_index_validation", "records", "failure"} or receipt.get("schema_version") != "1.0" or receipt.get("artifact") != "d4_ecb_final_context_private_receipt" or receipt.get("retained_index_validation") != validate_retained_index():
        raise ValueError("final ECB private receipt differs")
    expected_files = [item[0] for item in FINAL_ARTIFACTS]
    expected_urls = [item[1] for item in FINAL_ARTIFACTS]
    records = receipt.get("records", [])
    if [record.get("filename") for record in records] != expected_files[:len(records)]:
        raise ValueError("final ECB record prefix differs")
    record_keys = {"filename", "requested_url", "final_url", "redirect_chain", "retrieved_at", "http_status", "headers", "bytes", "sha256", "validation"}
    for index, record in enumerate(records):
        if set(record) != record_keys or record.get("requested_url") != expected_urls[index] or record.get("http_status") != 200:
            raise ValueError("final ECB record identity differs")
        base._validate_url(record.get("final_url", ""), HOSTS)
        if record.get("final_url") in CONTACTED_URLS or record.get("final_url") in FINAL_URLS and record.get("final_url") != record.get("requested_url"):
            raise ValueError("final ECB record reached a reserved URL")
        if not isinstance(record.get("redirect_chain"), list) or any(url in CONTACTED_URLS or url in FINAL_URLS and url != record.get("requested_url") for url in record["redirect_chain"]):
            raise ValueError("final ECB redirect lineage differs")
        path = output_root / record["filename"]
        body = path.read_bytes() if path.is_file() else b""
        if len(body) != record.get("bytes") or base.sha256_bytes(body) != record.get("sha256"):
            raise ValueError("final ECB file binding differs")
    if receipt.get("status") == "completed" and (len(records) != 3 or receipt.get("failure") is not None or any(record.get("validation", {}).get("status") != "passed" for record in records)):
        raise ValueError("completed final ECB receipt differs")
    if receipt.get("status") == "terminal_failure" and (not receipt.get("failure") or any(record.get("validation", {}).get("status") not in {"passed", "failed"} for record in records)):
        raise ValueError("failed final ECB receipt differs")
    if receipt.get("status") not in {"completed", "terminal_failure"}:
        raise ValueError("final ECB status differs")
    return {"status": receipt["status"], "retained_index_validation_passed": True, "new_artifact_count": len(records), "private_receipt_sha256": base.sha256_bytes(receipt_bytes), "failure_reason": receipt.get("failure")}


def validate_public_receipt() -> dict[str, Any]:
    public = base._load_json(PUBLIC_RECEIPT)
    expected_keys = {"schema_version", "artifact", "as_of_date", "accepted_request_sha256", "terminal_status", "result", "authority"}
    if set(public) != expected_keys or public.get("schema_version") != "1.0" or public.get("artifact") != "d4_ecb_final_context_public_receipt" or public.get("as_of_date") != "2026-08-15" or public.get("accepted_request_sha256") != REQUEST_SHA256:
        raise ValueError("final ECB public receipt identity differs")
    authority = {"source_validation_completed_as_historical_fact": True, "final_context_attempt_consumed_as_historical_fact": True, "outcome_construction": False, "calibration": False, "selection": False, "admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False}
    if public.get("authority") != authority or public.get("result") != recover() or public.get("terminal_status") != public["result"]["status"]:
        raise ValueError("final ECB public/private receipt differs")
    return public


def main() -> int:
    validate_acceptance()
    if PUBLIC_RECEIPT.exists():
        public = validate_public_receipt()
        return 0 if public.get("terminal_status") == "completed" else 1
    result = run()
    public = {"schema_version": "1.0", "artifact": "d4_ecb_final_context_public_receipt", "as_of_date": "2026-08-15", "accepted_request_sha256": REQUEST_SHA256, "terminal_status": result["status"], "result": result, "authority": {"source_validation_completed_as_historical_fact": True, "final_context_attempt_consumed_as_historical_fact": True, "outcome_construction": False, "calibration": False, "selection": False, "admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False}}
    base._write_once(PUBLIC_RECEIPT, (json.dumps(public, indent=2, sort_keys=True) + "\n").encode("utf-8"), 0o644)
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
