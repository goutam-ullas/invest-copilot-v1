from __future__ import annotations

import argparse
import json
from typing import Any

from app.engines.phase1_sources import run_phase1_sources_refresh
from app.engines.production_validation import run_production_validation
from app.workers.durable_jobs import reconcile_orphaned_running_jobs


def main() -> int:
    parser = argparse.ArgumentParser(description="Run post-deploy production gates.")
    parser.add_argument("--region", default="us")
    parser.add_argument("--allow-external", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    region = (args.region or "us").strip().lower() or "us"

    phase1 = run_phase1_sources_refresh(
        region=region,
        allow_external=bool(args.allow_external),
        strict=False,
    )
    reconciled = reconcile_orphaned_running_jobs()
    validation = run_production_validation(
        region=region,
        strict=bool(args.strict),
        run_scope="ops",
    )

    out: dict[str, Any] = {
        "region": region,
        "phase1_refresh": phase1,
        "reconciled_orphaned_runs": reconciled,
        "validation": validation,
        "ok": bool(phase1.get("ok")) and bool(validation.get("ok")),
    }
    print(json.dumps(out, indent=2, default=str))
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
