"""Fetch partitioned, read-only IBKR Flex evidence into the private workspace."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys
from datetime import date, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.owner_config import load_owner_profile  # noqa: E402
from app.integrations.ibkr.flex import FlexClient, partition_flex_windows  # noqa: E402
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


API_ROOT = pathlib.Path(__file__).resolve().parents[1]
PRIVATE_ROOT = API_ROOT / ".fund-account-truth"


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _write_private(path: pathlib.Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    temporary = path.with_suffix(path.suffix + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    temporary.replace(path)
    os.chmod(path, 0o600)


def _owner_output_dir(owner_profile_id: str) -> pathlib.Path:
    private_root = PRIVATE_ROOT.resolve()
    output_dir = (private_root / owner_profile_id / "ibkr-flex").resolve()
    if private_root not in output_dir.parents:
        raise ValueError("owner profile resolves outside private evidence workspace")
    return output_dir


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--owner-config",
        type=pathlib.Path,
        default=API_ROOT / "config/fund_owners/pilot_project_owner_personal_fund.json",
    )
    parser.add_argument("--account-inception", type=date.fromisoformat, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.start < args.account_inception:
        raise SystemExit("--start cannot precede --account-inception")
    if args.end < args.start:
        raise SystemExit("--end cannot precede --start")
    _ensure_env()
    from app.core.config import settings

    owner = load_owner_profile(args.owner_config)
    client = FlexClient(
        token=settings.IBKR_FLEX_TOKEN,
        query_id=settings.IBKR_FLEX_QUERY_ID,
    )
    output_dir = _owner_output_dir(owner.profile_id)
    manifest_path = output_dir / "download-manifest.json"
    manifest_path.unlink(missing_ok=True)
    _write_private(
        output_dir / "download-attempt.json",
        (json.dumps({
            "status": "in_progress",
            "requested_start": args.start.isoformat(),
            "requested_end": args.end.isoformat(),
            "trade_execution_authorized": False,
        }, indent=2, sort_keys=True) + "\n").encode(),
    )
    files = []
    for window in partition_flex_windows(args.start, args.end):
        payload = client.fetch(window)
        filename = (
            f"activity-flex-{window.start:%Y%m%d}-{window.end:%Y%m%d}.xml"
        )
        _write_private(output_dir / filename, payload)
        files.append({
            "requested_start": window.start.isoformat(),
            "requested_end": window.end.isoformat(),
            "sha256": _sha256(payload),
            "bytes": len(payload),
            "filename": filename,
        })

    archive_gap = None
    if args.start > args.account_inception:
        archive_gap = {
            "start": args.account_inception.isoformat(),
            "end": (args.start - timedelta(days=1)).isoformat(),
            "resolution": "obtain archived IBKR statements and normalize separately",
        }
    manifest = {
        "schema_version": "1.0",
        "owner_profile_id": owner.profile_id,
        "account_inception": args.account_inception.isoformat(),
        "requested_start": args.start.isoformat(),
        "requested_end": args.end.isoformat(),
        "query_id_sha256": _sha256(settings.IBKR_FLEX_QUERY_ID.encode()),
        "token_persisted": False,
        "read_only_reporting_endpoint": True,
        "partition_count": len(files),
        "partitions": files,
        "archive_gap": archive_gap,
        "complete_since_account_inception": archive_gap is None,
        "normalization_complete": False,
        "stage1_acceptance_complete": False,
        "trade_execution_authorized": False,
    }
    manifest["content_hash"] = _sha256(json.dumps(
        manifest, sort_keys=True, separators=(",", ":")
    ).encode())
    _write_private(
        manifest_path,
        (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(),
    )
    _write_private(
        output_dir / "download-attempt.json",
        (json.dumps({
            "status": "complete",
            "manifest_content_hash": manifest["content_hash"],
            "trade_execution_authorized": False,
        }, indent=2, sort_keys=True) + "\n").encode(),
    )
    print(json.dumps({
        "output_dir": str(output_dir),
        "partition_count": len(files),
        "archive_gap": archive_gap,
        "complete_since_account_inception": manifest["complete_since_account_inception"],
        "normalization_complete": False,
    }, indent=2))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
