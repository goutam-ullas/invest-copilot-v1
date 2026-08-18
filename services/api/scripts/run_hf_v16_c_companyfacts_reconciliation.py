#!/usr/bin/env python3
"""One-shot V16-C SEC Company Facts context and diluted-EPS reconciliation."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.dataset as pads


ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "api"
PRIVATE = API / ".fund-runtime" / "hf-v16-c-companyfacts"
PANEL = API / ".fund-runtime/hf-research-v1/ziplime/data/data_bundle/sec_fundamentals_pit/1784818614/data.delta"
OUTPUT = ROOT / "docs/fund/hf-v16-c-companyfacts-reconciliation-v2-2026-08-18.json"
REVISION = "4fc44fb1b8041bc8bfc73947eb6c11aa4d82dcec"
EXPECTED_PANEL_COMPOSITE = "3d5d9b1e8c00320283939713ee7a68d8c989330c8088f860debc9bc4b918d74b"
HISTORICAL_CIKS = {"XOM": ("0000034088",)}
CORRECTIVE_FETCH_ALLOWLIST = {("XOM", "0000034088")}
sys.path.insert(0, str(API))

from app.engines import docloader  # noqa: E402
from app.fund_policy.hf_research import normalized_accession, values_close  # noqa: E402


def _atomic_write(path: Path, data: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
        raise


def _day(value) -> str:
    if value is None:
        return ""
    return value.date().isoformat() if hasattr(value, "date") else str(value)[:10]


def _is_eps_alias(concept: str) -> bool:
    lowered = concept.lower()
    return "earningspershare" in lowered and ("diluted" in lowered or "dilutive" in lowered)


def _panel_manifest(root: Path) -> tuple[list[dict], str]:
    rows = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        raw = path.read_bytes()
        rows.append({
            "path": str(path.relative_to(root)),
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })
    encoded = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    return rows, hashlib.sha256(encoded).hexdigest()


def _validate_payload_cik(payload: dict, expected_cik: str) -> None:
    actual = str(payload.get("cik") or "").zfill(10)
    if actual != str(expected_cik).zfill(10) or not str(payload.get("entityName") or "").strip():
        raise ValueError("SEC payload issuer identity does not match requested CIK")


def _ciks_for_symbol(symbol: str, current_cik: str) -> tuple[str, ...]:
    normalized = str(current_cik).zfill(10)
    return tuple(dict.fromkeys((*HISTORICAL_CIKS.get(symbol, ()), normalized)))


def _assert_corrective_fetch_authorized(symbol: str, cik: str) -> None:
    if (symbol, cik) not in CORRECTIVE_FETCH_ALLOWLIST:
        raise RuntimeError("corrective run forbids fetching any other missing payload")


def _classify(expected: float, candidates: list[dict]) -> tuple[str, dict | None]:
    eps = [row for row in candidates if row.get("unit") == "USD/shares" and _is_eps_alias(str(row.get("concept") or ""))]
    exact = [row for row in eps if row.get("concept") == "EarningsPerShareDiluted"]
    for row in exact:
        if values_close(row.get("val"), expected):
            return "EXACT_CONCEPT_VALUE_MATCH", row
    for row in eps:
        if row.get("concept") != "EarningsPerShareDiluted" and values_close(row.get("val"), expected):
            return "ALIAS_CONCEPT_VALUE_MATCH", row
    if eps:
        return "ACCESSION_PERIOD_PRESENT_EPS_VALUE_MISMATCH", eps[0]
    if candidates:
        return "ACCESSION_PERIOD_PRESENT_NO_DILUTED_EPS", None
    return "ACCESSION_PERIOD_NOT_PRESENT", None


def main() -> int:
    if not PANEL.exists():
        raise RuntimeError("frozen local ZipLime panel is unavailable")
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(PRIVATE, 0o700)

    panel_files, panel_composite = _panel_manifest(PANEL)
    if panel_composite != EXPECTED_PANEL_COMPOSITE:
        raise RuntimeError("frozen external panel bytes do not match the corrective binding")
    external = pads.dataset(PANEL, format="parquet", partitioning="hive").to_table().to_pylist()
    eps_external = [row for row in external if row.get("eps_diluted") is not None]
    symbols = sorted({str(row["entity_id"]).upper() for row in external})
    by_key: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    source_files = []
    unavailable = []

    for symbol in symbols:
        current_cik = docloader.ticker_to_cik(symbol)
        if not current_cik:
            unavailable.append({"symbol": symbol, "reason": "CIK_UNAVAILABLE"})
            continue
        ciks = _ciks_for_symbol(symbol, current_cik)
        for cik in ciks:
            legacy = PRIVATE / f"{symbol}.json"
            path = legacy if cik == str(current_cik).zfill(10) and legacy.exists() else PRIVATE / f"{symbol}-{cik}.json"
            disposition = "V1_PRIVATE_CACHE_REUSED"
            observed_at = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat() if path.exists() else None
            if path.exists():
                raw = path.read_bytes()
                payload = json.loads(raw)
            else:
                _assert_corrective_fetch_authorized(symbol, cik)
                url = docloader.COMPANYFACTS_URL.format(cik=cik)
                try:
                    payload = docloader._sec_get_json(url, timeout=60)
                except Exception as exc:
                    unavailable.append({"symbol": symbol, "cik": cik, "reason": type(exc).__name__})
                    continue
                raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n"
                _atomic_write(path, raw)
                disposition = "V2_CORRECTIVE_FETCH"
                observed_at = datetime.now(timezone.utc).isoformat()
            try:
                _validate_payload_cik(payload, cik)
            except ValueError:
                unavailable.append({"symbol": symbol, "cik": cik, "reason": "PAYLOAD_CIK_MISMATCH"})
                continue
            source_files.append({"symbol": symbol, "cik": cik, "entity_name": payload.get("entityName"), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "source_disposition": disposition, "file_time_observed_at": observed_at})
            for fact in docloader._iter_companyfacts_rows(payload):
                key = (symbol, normalized_accession(fact.get("accn")), _day(fact.get("end")))
                by_key[key].append(fact)

    counts = Counter()
    by_year: dict[str, Counter] = defaultdict(Counter)
    context = Counter()
    matched = 0
    examples = []
    unavailable_symbols = {item["symbol"] for item in unavailable}
    for row in eps_external:
        symbol = str(row["entity_id"]).upper()
        year = _day(row.get("knowledge_date"))[:4] or "UNKNOWN"
        if symbol in unavailable_symbols:
            status, fact = "CIK_OR_SOURCE_UNAVAILABLE", None
        else:
            key = (symbol, normalized_accession(row.get("accession_no")), _day(row.get("event_date")))
            status, fact = _classify(float(row["eps_diluted"]), by_key.get(key, []))
        counts[status] += 1
        by_year[year][status] += 1
        if fact is not None and status.endswith("VALUE_MATCH"):
            matched += 1
            context["duration_start"] += fact.get("start") is not None
            context["duration_end"] += fact.get("end") is not None
            context["fiscal_focus"] += fact.get("fy") is not None and fact.get("fp") is not None
            context["amendment_identity"] += bool(fact.get("accn") and fact.get("filed") and fact.get("form"))
            context["dimensions_explicit"] += fact.get("dimensions") is not None
        if len(examples) < 20 and status != "EXACT_CONCEPT_VALUE_MATCH":
            examples.append({"symbol": symbol, "accession": normalized_accession(row.get("accession_no")), "period_end": _day(row.get("event_date")), "status": status})

    ordered = sorted(eps_external, key=lambda row: (_day(row.get("knowledge_date")), str(row.get("entity_id"))))
    values = [float(row["eps_diluted"]) for row in eps_external]
    sanity_row = lambda row: {"symbol": str(row["entity_id"]), "period_end": _day(row.get("event_date")), "filed": _day(row.get("knowledge_date")), "form": row.get("form"), "unit": "USD/shares", "value": row.get("eps_diluted")}
    coverage = (counts["EXACT_CONCEPT_VALUE_MATCH"] + counts["ALIAS_CONCEPT_VALUE_MATCH"]) / len(eps_external)
    rates = {name: (value / matched if matched else 0.0) for name, value in context.items()}
    gates = {
        "archive_coverage_at_least_90pct": coverage >= 0.90,
        "duration_start_at_least_95pct": rates.get("duration_start", 0) >= 0.95,
        "amendment_identity_at_least_99pct": rates.get("amendment_identity", 0) >= 0.99,
        "fiscal_focus_at_least_90pct": rates.get("fiscal_focus", 0) >= 0.90,
        "cross_source_context_equivalence": False,
    }
    payload = {
        "artifact": "hf_v16_c_companyfacts_reconciliation_v2",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "external_source": {"repo": "ZipLime/sec-fundamentals-pit", "revision": REVISION, "panel_files": panel_files, "panel_composite_sha256": panel_composite, "rows": len(external), "symbols": len(symbols), "non_null_eps": len(eps_external), "schema_has_duration_start": False, "schema_has_dimensions": False},
        "sec_source_files": source_files,
        "unavailable": unavailable,
        "classification_counts": dict(sorted(counts.items())),
        "classification_by_year": {year: dict(sorted(value.items())) for year, value in sorted(by_year.items())},
        "match_coverage": coverage,
        "matched_context_rates": rates,
        "gates": gates,
        "terminal_status": "PASS" if all(gates.values()) else "HOLD_CONTEXT_INTEGRITY",
        "content_sanity": {"first_three": [sanity_row(row) for row in ordered[:3]], "last_three": [sanity_row(row) for row in ordered[-3:]], "minimum": min(values), "maximum": max(values), "positive": sum(value > 0 for value in values), "negative": sum(value < 0 for value in values), "zero": sum(value == 0 for value in values), "units": ["USD/shares"]},
        "non_exact_examples_without_values": examples,
        "predecessor_disposition": "V1_INVALIDATED_BY_WRONG_XOM_SUCCESSOR_CIK_AND_UNBOUND_EXTERNAL_PANEL",
        "interpretation": "Value and source-context coverage are data-integrity evidence only. V2 merges XOM historical and successor CIK archives and authenticates the frozen external panel bytes. The external schema still omits duration start and dimensions, so exact cross-source accounting-context equivalence cannot be established and affected historical QV/quality use remains held.",
        "authority": {"research": True, "factor_validation": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    OUTPUT.write_bytes(raw)
    print(json.dumps({"path": str(OUTPUT), "sha256": hashlib.sha256(raw).hexdigest(), "terminal_status": payload["terminal_status"], "match_coverage": coverage, "source_files": len(source_files), "unavailable": len(unavailable)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
