"""Create, atomically apply, or verify an immutable market-price package."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import date, datetime, timezone
from importlib.metadata import version

from sqlalchemy import text


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.market_price_manifest import (  # noqa: E402
    PRIVATE_PACKAGE_DIRECTORY,
    build_market_price_manifest,
    build_market_price_package,
    build_request_contract,
    extract_yfinance_rows,
    extractor_code_hash,
    load_market_price_package,
    persist_market_price_manifest,
    verify_market_price_manifest,
    verify_stored_market_price_manifest,
    write_private_market_price_package,
)
from app.migrations.versions.v20260806_0249_fund_market_price_manifests import (  # noqa: E402
    upgrade as ensure_market_manifest_schema,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("preview", "apply", "verify"))
    parser.add_argument("--research-profile-id")
    parser.add_argument("--retrieval-batch-id")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--package", type=pathlib.Path)
    parser.add_argument("--package-dir", type=pathlib.Path, default=PRIVATE_PACKAGE_DIRECTORY)
    parser.add_argument("--expected-manifest-hash")
    parser.add_argument("--manifest-hash")
    parser.add_argument("--json-out", type=pathlib.Path)
    return parser


def _validate_mode(args: argparse.Namespace) -> None:
    if args.mode == "preview":
        missing = [
            name for name, value in (
                ("--research-profile-id", args.research_profile_id),
                ("--retrieval-batch-id", args.retrieval_batch_id),
                ("--as-of", args.as_of),
            ) if not value
        ]
        if missing:
            raise ValueError(f"preview requires {', '.join(missing)}")
        if args.package or args.expected_manifest_hash or args.manifest_hash:
            raise ValueError("preview does not accept apply or verify bindings")
    elif args.mode == "apply":
        if not args.package or not args.expected_manifest_hash:
            raise ValueError("apply requires --package and --expected-manifest-hash")
        if args.research_profile_id or args.retrieval_batch_id or args.as_of or args.manifest_hash:
            raise ValueError("apply authority must come only from the canonical package")
    else:
        if not args.manifest_hash:
            raise ValueError("verify requires --manifest-hash")
        if args.package or args.expected_manifest_hash:
            raise ValueError("verify does not accept an apply package")


def _render(result: dict[str, object], output: pathlib.Path | None) -> None:
    rendered = json.dumps(result, indent=2, sort_keys=True)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def _select_public_schema(conn) -> None:
    """Make fund tables visible when the PostgreSQL role has an empty search_path."""
    if conn.engine.dialect.name == "postgresql":
        conn.execute(text("SET LOCAL search_path TO public"))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    _validate_mode(args)

    if args.mode == "preview":
        request_contract = build_request_contract(as_of=args.as_of)
        archive_retrieved_at = datetime.now(timezone.utc)
        rows, normalized_extract_hash = extract_yfinance_rows(
            request_contract, archive_retrieved_at=archive_retrieved_at
        )
        module_path = (
            pathlib.Path(__file__).resolve().parents[1]
            / "app/fund_policy/market_price_manifest.py"
        )
        code_hash = extractor_code_hash((module_path, pathlib.Path(__file__).resolve()))
        manifest = build_market_price_manifest(
            rows,
            research_profile_id=args.research_profile_id,
            retrieval_batch_id=args.retrieval_batch_id,
            request_contract=request_contract,
            provider_package_version=version("yfinance"),
            code_hash=code_hash,
        )
        package = build_market_price_package(manifest, rows)
        package_binding = write_private_market_price_package(
            package, directory=args.package_dir
        )
        result: dict[str, object] = {
            "schema_version": "2.0",
            "artifact": "fund_market_price_manifest_run",
            "mode": "preview",
            "database_write_performed": False,
            "provider_call_performed": True,
            "normalized_provider_extract_hash": normalized_extract_hash,
            "manifest": manifest,
            "package_binding": package_binding,
            "live_verification": verify_market_price_manifest(manifest, rows),
        }
        _render(result, args.json_out)
        return 0

    _ensure_env()
    if args.mode == "apply":
        # The apply path intentionally has no provider extraction call.
        package, package_binding = load_market_price_package(
            args.package,
            expected_manifest_hash=args.expected_manifest_hash.lower(),
        )
        from app.db import get_engine

        with get_engine().begin() as conn:
            _select_public_schema(conn)
            ensure_market_manifest_schema(conn)
            persistence = persist_market_price_manifest(
                conn, package["manifest"], package["rows"]
            )
        result = {
            "schema_version": "2.0",
            "artifact": "fund_market_price_manifest_run",
            "mode": "apply",
            "database_write_performed": persistence["applied"],
            "provider_call_performed": False,
            "package_binding": package_binding,
            "persistence": persistence,
        }
        _render(result, args.json_out)
        return 0

    from app.db import get_engine

    with get_engine().begin() as conn:
        _select_public_schema(conn)
        verification = verify_stored_market_price_manifest(conn, args.manifest_hash.lower())
    result = {
        "schema_version": "2.0",
        "artifact": "fund_market_price_manifest_run",
        "mode": "verify",
        "database_write_performed": False,
        "provider_call_performed": False,
        "verification": verification,
    }
    _render(result, args.json_out)
    return 0 if verification["verified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
