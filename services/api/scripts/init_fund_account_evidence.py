"""Initialize or seal the ignored private Stage 1 evidence bundle.

This utility never connects to IBKR. Exported files are placed manually in the
created directory, then `--seal` records their SHA-256 digests in the manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.account_evidence import REQUIRED_SECTIONS
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile


def _sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def initialize_bundle(root: pathlib.Path, owner_config: pathlib.Path) -> pathlib.Path:
    profile = load_owner_profile(owner_config)
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "manifest.json"
    if manifest_path.exists():
        raise FileExistsError(f"manifest already exists: {manifest_path}")
    payload = {
        "schema_version": "1.0",
        "owner_profile_id": profile.profile_id,
        "source_provider": "IBKR Ireland",
        "account_inception_date": "REPLACE_WITH_YYYY-MM-DD",
        "coverage_start": "REPLACE_WITH_ACCOUNT_INCEPTION_DATE",
        "coverage_end": "REPLACE_WITH_STATEMENT_END_DATE",
        "complete_since_account_inception": False,
        "expected_account_count": 1,
        "files": [
            {"section": section, "path": f"{section}.csv", "sha256": ""}
            for section in sorted(REQUIRED_SECTIONS)
        ],
    }
    manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def seal_bundle(manifest_path: pathlib.Path) -> None:
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in payload.get("files", []):
        path = manifest_path.parent / str(item.get("path") or "")
        if not path.is_file() or path.is_symlink():
            raise FileNotFoundError(f"missing regular evidence file for {item.get('section')}: {path}")
        item["sha256"] = _sha256(path)
    payload["sealed_at"] = datetime.now(timezone.utc).isoformat()
    manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize or seal private fund account evidence")
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path(".fund-account-truth/pilot_project_owner_personal_fund"),
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--init", action="store_true")
    action.add_argument("--seal", action="store_true")
    args = parser.parse_args()
    try:
        if args.init:
            path = initialize_bundle(args.root, args.owner_config)
            print(path.resolve())
        else:
            path = args.root / "manifest.json"
            seal_bundle(path)
            print(path.resolve())
    except Exception as exc:
        print(f"Stage 1 evidence bundle operation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
