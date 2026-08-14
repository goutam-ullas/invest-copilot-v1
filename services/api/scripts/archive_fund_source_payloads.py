"""Preview, download, apply, or verify immutable raw source response archives."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from sqlalchemy import text


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.raw_source_archive import (  # noqa: E402
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonicalize_url,
    load_raw_source_package,
    persist_raw_source_archive,
    verify_stored_raw_source_archive,
    write_raw_source_package,
)
from app.migrations.versions.v20260806_0250_fund_raw_source_archives import (  # noqa: E402
    upgrade as ensure_raw_archive_schema,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


_REQUEST_KEYS = {"source_id", "logical_payload_name", "canonical_url"}


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _open_without_redirects():
    return urllib.request.build_opener(_RejectRedirects()).open


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("preview", "download", "apply", "verify"))
    parser.add_argument("--request-plan", type=pathlib.Path)
    parser.add_argument("--retrieval-batch-id")
    parser.add_argument("--research-profile-id")
    parser.add_argument("--package-out", type=pathlib.Path)
    parser.add_argument("--package", type=pathlib.Path)
    parser.add_argument("--expected-manifest-hash")
    parser.add_argument("--manifest-hash")
    parser.add_argument("--json-out", type=pathlib.Path)
    return parser


def _validate_mode(args: argparse.Namespace) -> None:
    if args.mode in ("preview", "download"):
        required = {
            "--request-plan": args.request_plan,
            "--retrieval-batch-id": args.retrieval_batch_id,
            "--research-profile-id": args.research_profile_id,
        }
        if args.mode == "download":
            required["--package-out"] = args.package_out
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"{args.mode} requires {', '.join(missing)}")
        if args.package or args.expected_manifest_hash or args.manifest_hash:
            raise ValueError(f"{args.mode} does not accept apply or verify bindings")
        if args.mode == "preview" and args.package_out:
            raise ValueError("preview does not write a package")
    elif args.mode == "apply":
        if not args.package or not args.expected_manifest_hash:
            raise ValueError("apply requires --package and --expected-manifest-hash")
        if any((args.request_plan, args.retrieval_batch_id, args.research_profile_id, args.package_out)):
            raise ValueError("apply authority must come only from the exact package")
        if args.manifest_hash:
            raise ValueError("apply does not accept --manifest-hash")
    else:
        if not args.manifest_hash:
            raise ValueError("verify requires --manifest-hash")
        if any((args.request_plan, args.package, args.package_out, args.expected_manifest_hash)):
            raise ValueError("verify does not accept request or package inputs")


def load_request_plan(
    path: pathlib.Path, *, retrieval_batch_id: str, research_profile_id: str
) -> list[dict[str, str]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("request plan must be readable JSON") from exc
    if not isinstance(payload, list) or not payload:
        raise ValueError("request plan must be a non-empty JSON list")
    result = []
    names = set()
    for item in payload:
        if not isinstance(item, Mapping) or set(item) != _REQUEST_KEYS:
            raise ValueError("request plan entries differ from the exact contract")
        name = item["logical_payload_name"]
        if not isinstance(name, str) or name in names:
            raise ValueError("request plan contains duplicate logical payload names")
        names.add(name)
        # Full identifier validation occurs when entries are built; URL safety is checked now.
        validated = canonical_archive_entry(
            b"",
            source_id=item["source_id"],
            canonical_url=canonicalize_url(item["canonical_url"]),
            retrieved_at="1970-01-01T00:00:00Z",
            content_type="application/octet-stream",
            logical_payload_name=name,
            retrieval_batch_id=retrieval_batch_id,
            research_profile_id=research_profile_id,
        )
        result.append({
            "source_id": validated["source_id"],
            "logical_payload_name": validated["logical_payload_name"],
            "canonical_url": validated["canonical_url"],
        })
    return sorted(result, key=lambda item: item["logical_payload_name"])


def download_exact_entries(
    requests: list[dict[str, str]],
    *,
    retrieval_batch_id: str,
    research_profile_id: str,
    opener: Callable[..., Any] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> list[dict[str, Any]]:
    opener = opener or _open_without_redirects()
    entries = []
    for request in requests:
        http_request = urllib.request.Request(
            request["canonical_url"],
            headers={"Accept": "*/*", "User-Agent": "invest-copilot-raw-archive/1"},
            method="GET",
        )
        with opener(http_request) as response:
            final_url = canonicalize_url(response.geturl())
            if final_url != request["canonical_url"]:
                raise ValueError("redirected response URL differs from the approved canonical URL")
            response_bytes = response.read()
            content_type = response.headers.get("Content-Type") or "application/octet-stream"
            length_header = response.headers.get("Content-Length")
        if length_header is None:
            declared_length = None
        else:
            try:
                declared_length = int(length_header)
            except (TypeError, ValueError) as exc:
                raise ValueError("HTTP Content-Length is invalid") from exc
        entries.append(canonical_archive_entry(
            response_bytes,
            source_id=request["source_id"],
            canonical_url=final_url,
            retrieved_at=now(),
            content_type=content_type,
            logical_payload_name=request["logical_payload_name"],
            retrieval_batch_id=retrieval_batch_id,
            research_profile_id=research_profile_id,
            declared_content_length=declared_length,
        ))
    return entries


def _render(result: Mapping[str, Any], output: pathlib.Path | None) -> None:
    rendered = json.dumps(result, indent=2, sort_keys=True)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def _select_public_schema(conn) -> None:
    if conn.engine.dialect.name == "postgresql":
        conn.execute(text("SET LOCAL search_path TO public"))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    _validate_mode(args)

    if args.mode == "preview":
        requests = load_request_plan(
            args.request_plan,
            retrieval_batch_id=args.retrieval_batch_id,
            research_profile_id=args.research_profile_id,
        )
        _render({
            "schema_version": "1.0",
            "artifact": "fund_raw_source_archive_run",
            "mode": "preview",
            "retrieval_batch_id": args.retrieval_batch_id,
            "research_profile_id": args.research_profile_id,
            "request_count": len(requests),
            "requests": requests,
            "provider_call_performed": False,
            "package_write_performed": False,
            "database_write_performed": False,
            "historical_pit_authority": False,
        }, args.json_out)
        return 0

    if args.mode == "download":
        requests = load_request_plan(
            args.request_plan,
            retrieval_batch_id=args.retrieval_batch_id,
            research_profile_id=args.research_profile_id,
        )
        entries = download_exact_entries(
            requests,
            retrieval_batch_id=args.retrieval_batch_id,
            research_profile_id=args.research_profile_id,
        )
        manifest = build_raw_source_manifest(entries)
        package = build_raw_source_package(manifest, entries)
        binding = write_raw_source_package(package, args.package_out)
        _render({
            "schema_version": "1.0",
            "artifact": "fund_raw_source_archive_run",
            "mode": "download",
            "manifest": manifest,
            "package_binding": binding,
            "provider_call_performed": True,
            "package_write_performed": True,
            "database_write_performed": False,
            "historical_pit_authority": False,
        }, args.json_out)
        return 0

    _ensure_env()
    from app.db import get_engine

    if args.mode == "apply":
        manifest, entries, binding = load_raw_source_package(
            args.package,
            expected_manifest_hash=args.expected_manifest_hash.lower(),
        )
        with get_engine().begin() as conn:
            _select_public_schema(conn)
            ensure_raw_archive_schema(conn)
            persistence = persist_raw_source_archive(conn, manifest, entries)
        _render({
            "schema_version": "1.0",
            "artifact": "fund_raw_source_archive_run",
            "mode": "apply",
            "package_binding": binding,
            "persistence": persistence,
            "provider_call_performed": False,
            "database_write_performed": persistence["applied"],
            "historical_pit_authority": False,
        }, args.json_out)
        return 0

    with get_engine().begin() as conn:
        _select_public_schema(conn)
        verification = verify_stored_raw_source_archive(conn, args.manifest_hash.lower())
    _render({
        "schema_version": "1.0",
        "artifact": "fund_raw_source_archive_run",
        "mode": "verify",
        "verification": verification,
        "provider_call_performed": False,
        "database_write_performed": False,
        "historical_pit_authority": False,
    }, args.json_out)
    return 0 if verification["verified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
