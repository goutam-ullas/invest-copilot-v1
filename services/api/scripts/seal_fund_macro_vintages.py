"""Preview, apply, or verify immutable normalized macro-vintage manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import date

from sqlalchemy import text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.account_independent_foundation import (  # noqa: E402
    DEFAULT_RESEARCH_CONFIG,
    load_research_config,
)
from app.fund_policy.macro_vintage_manifest import (  # noqa: E402
    build_vintage_manifest,
    persist_vintage_manifest,
    resolve_row_source_registry_hash,
    verify_stored_vintage_manifest,
    verify_vintage_manifest,
)
from app.migrations.versions.v20260806_0248_macro_vintage_manifests import (  # noqa: E402
    upgrade as ensure_manifest_schema,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


def _hash(payload) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _series_scopes(values: list[str]) -> dict[str, list[str]]:
    scopes: dict[str, list[str]] = {}
    for value in values:
        source, separator, series_id = value.partition("=")
        if not separator or not source or not series_id:
            raise ValueError("--series must use SOURCE=SERIES_ID")
        scopes.setdefault(source, []).append(series_id)
    return {source: sorted(set(series)) for source, series in scopes.items()}


def _available_sources(conn, research_profile_id: str) -> list[str]:
    return [str(value) for value in conn.execute(text(
        "SELECT DISTINCT source_id FROM fund_macro_source_vintages "
        "WHERE research_profile_id=:profile ORDER BY source_id"
    ), {"profile": research_profile_id}).scalars()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=pathlib.Path, default=DEFAULT_RESEARCH_CONFIG)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--series", action="append", default=[], metavar="SOURCE=SERIES_ID")
    parser.add_argument("--retrieval-batch-id")
    parser.add_argument("--archived-source-registry", type=pathlib.Path)
    parser.add_argument("--archived-source-registry-sha256")
    parser.add_argument("--verify-manifest-hash", action="append", default=[])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json-out", type=pathlib.Path)
    args = parser.parse_args()

    _ensure_env()
    config = load_research_config(args.config)
    profile = str(config["research_profile_id"])
    configured_registry_hash = _hash(config["source_registry"])
    if bool(args.archived_source_registry) != bool(args.archived_source_registry_sha256):
        raise ValueError(
            "--archived-source-registry and --archived-source-registry-sha256 "
            "must be supplied together"
        )
    archived_registry_definition = None
    archived_registry_file_sha256 = None
    if args.archived_source_registry:
        archived_bytes = args.archived_source_registry.read_bytes()
        archived_registry_file_sha256 = hashlib.sha256(archived_bytes).hexdigest()
        expected_file_sha256 = args.archived_source_registry_sha256.lower()
        if archived_registry_file_sha256 != expected_file_sha256:
            raise ValueError("archived source registry file SHA-256 mismatch")
        try:
            archived_registry_definition = json.loads(archived_bytes)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("archived source registry is not valid JSON") from exc
        if not isinstance(archived_registry_definition, dict):
            raise ValueError("archived source registry must be a JSON object")
    scopes = _series_scopes(args.series)
    from app.db import get_engine

    engine = get_engine()
    results: dict[str, object] = {
        "schema_version": "1.0",
        "artifact": "fund_macro_vintage_manifest_run",
        "research_profile_id": profile,
        "as_of_date": args.as_of.isoformat(),
        "apply_requested": args.apply,
        "database_apply_performed": False,
        "configured_source_registry_hash": configured_registry_hash,
        "archived_source_registry_file_sha256": archived_registry_file_sha256,
        "manifests": [],
        "stored_verifications": [],
    }
    with engine.connect() as conn:
        for manifest_hash in args.verify_manifest_hash:
            results["stored_verifications"].append(
                verify_stored_vintage_manifest(conn, manifest_hash)
            )
        sources = sorted(set(args.source or _available_sources(conn, profile)))
        if not sources and not args.verify_manifest_hash:
            raise ValueError("no macro-vintage sources are available to seal")
        unknown_scopes = sorted(set(scopes) - set(sources))
        if unknown_scopes:
            raise ValueError(f"series scopes reference unselected sources: {','.join(unknown_scopes)}")
        for source in sources:
            row_registry_hash = resolve_row_source_registry_hash(
                conn,
                research_profile_id=profile,
                source_id=source,
                series_ids=scopes.get(source),
            )
            batch_id = args.retrieval_batch_id or f"normalized-baseline:{args.as_of.isoformat()}"
            manifest = build_vintage_manifest(
                conn,
                research_profile_id=profile,
                source_registry_hash=row_registry_hash,
                source_id=source,
                retrieval_batch_id=batch_id,
                as_of=args.as_of,
                series_ids=scopes.get(source),
                archived_registry_definition=archived_registry_definition,
                archived_registry_file_sha256=archived_registry_file_sha256,
            )
            verification = verify_vintage_manifest(conn, manifest)
            results["manifests"].append({
                "source_id": source,
                "row_source_registry_hash": row_registry_hash,
                "configured_registry_matches_rows": (
                    row_registry_hash == configured_registry_hash
                ),
                "archived_registry_matches_rows": (
                    archived_registry_definition is not None
                ),
                "registry_lineage_satisfied": (
                    row_registry_hash == configured_registry_hash
                    or archived_registry_definition is not None
                ),
                "manifest": manifest,
                "live_verification": verification,
                "applied": False,
            })

    if args.apply:
        mismatched = [
            item["source_id"]
            for item in results["manifests"]
            if not item["registry_lineage_satisfied"]
        ]
        if mismatched:
            raise ValueError(
                "cannot apply manifests without a matching current or validated "
                "archived source registry definition: " + ",".join(mismatched)
            )
        with engine.begin() as conn:
            ensure_manifest_schema(conn)
            for item in results["manifests"]:
                applied = persist_vintage_manifest(conn, item["manifest"])
                item["applied"] = applied["applied"]
                item["persistence"] = applied
            results["database_apply_performed"] = any(
                item["applied"] for item in results["manifests"]
            )

    rendered = json.dumps(results, indent=2, sort_keys=True)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    failed = any(
        not item["live_verification"].get("verified") for item in results["manifests"]
    ) or any(
        not item.get("verified") for item in results["stored_verifications"]
    )
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
