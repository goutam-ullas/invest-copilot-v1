"""Build the Netherlands HICP initial-release/revised panel from ECB history."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.inflation_vintages import build_nl_hicp_vintages  # noqa: E402
from app.fund_policy.eurostat_hicp import load_verified_eurostat_recoveries  # noqa: E402
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402
from app.fund_policy.account_independent_foundation import (  # noqa: E402
    load_research_config,
)
from app.fund_policy.measurement_config import load_measurement_profile  # noqa: E402
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import (  # noqa: E402
    upgrade as ensure_schema,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


def load_reviewed_hicp_overrides(profile, owner, repo_root: pathlib.Path) -> list[dict[str, str]]:
    inflation = profile.payload["hurdles"]["inflation"]
    artifact_reference = inflation.get("reviewed_vintage_artifact_reference")
    artifact_sha256 = inflation.get("reviewed_vintage_artifact_sha256")
    if not artifact_reference:
        return []
    if profile.owner_profile_id != owner.profile_id:
        raise ValueError("owner and measurement profile mismatch")
    repo_root = repo_root.resolve()
    artifact_path = (repo_root / str(artifact_reference)).resolve()
    if (
        not artifact_path.is_relative_to(repo_root)
        or hashlib.sha256(artifact_path.read_bytes()).hexdigest() != artifact_sha256
    ):
        raise ValueError("reviewed HICP artifact trust anchor mismatch")
    artifact = json.loads(artifact_path.read_text())
    lineage_reference = artifact.get("eurostat_fpd_lineage", {}).get("private_reference")
    if (
        artifact.get("owner_profile_id") != owner.profile_id
        or artifact.get("measurement_profile_id") != profile.profile_id
        or not lineage_reference
    ):
        raise ValueError("reviewed HICP artifact owner or measurement binding mismatch")
    lineage_path = (repo_root / str(lineage_reference)).resolve()
    expected_private_root = (
        repo_root / "services/api/.fund-account-truth" / owner.profile_id
    ).resolve()
    if not lineage_path.is_relative_to(expected_private_root):
        raise ValueError("reviewed HICP private lineage path is outside owner scope")
    return load_verified_eurostat_recoveries(
        lineage_path,
        owner_profile_id=owner.profile_id,
        measurement_profile_id=profile.profile_id,
        expected_lineage_sha256=artifact["eurostat_fpd_lineage"]["sha256"],
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist the governed panel; preview mode is read-only by default",
    )
    parser.add_argument("--owner-config", type=pathlib.Path)
    args = parser.parse_args()
    _ensure_env()
    profile = load_measurement_profile()
    research = load_research_config()
    from app.db import get_engine
    overrides = []
    if profile.payload["hurdles"]["inflation"].get("reviewed_vintage_artifact_reference"):
        if not args.owner_config:
            parser.error("--owner-config is required for reviewed Eurostat recovery evidence")
        owner = load_owner_profile(args.owner_config)
        overrides = load_reviewed_hicp_overrides(
            profile, owner, pathlib.Path(__file__).resolve().parents[3]
        )
    with get_engine().begin() as conn:
        ensure_schema(conn)
        result = build_nl_hicp_vintages(
            conn, measurement_profile_id=profile.profile_id,
            research_profile_id=research["research_profile_id"],
            first_release_overrides=overrides,
            persist=args.apply,
        )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 2 if not result["acceptance_complete"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
