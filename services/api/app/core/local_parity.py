"""Make a local process use the flags production runs on.

Five separate conclusions were drawn on 2026-08-28 from local runs that
production has never run — a different scenario pipeline, different inversion
channels, a terminal-multiple scale of 1.0 against prod's 0.7, half the
iteration budget, and a frontier measurement taken with every repair channel
off. Each looked plausible. None announced itself, except the last, and only
because that artifact happened to record its own kernel flags.

The loader was originally written inside the batch script, which is why the
measurement script did not get it. It belongs somewhere every entry point can
reach.

Values are applied ONLY when the variable is absent, so an explicit override
always wins and a deliberate experiment can still vary one flag. Set
LOCAL_PROD_PARITY=0 to skip.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

log = logging.getLogger(__name__)

_CONFIG = Path(__file__).resolve().parent.parent.parent / "config" / "prod-parity.env"


def apply_prod_parity(verbose: bool = True) -> int:
    """Apply the committed production flags. Returns how many were set.
    MUTATES os.environ FOR THE WHOLE PROCESS. That is the point in a script and
    a hazard in a pytest session: everything that runs after it inherits
    production flags. It cost one regression --
    `test_engine_whatif_off_falls_to_legacy` asserts a reroute does NOT fire
    with its flags off, and it passed alone while failing in the suite because
    parity had switched them on several files earlier. Any test that calls this
    must snapshot and restore os.environ (see the autouse fixture in
    tests/test_prod_parity_config.py).
"""
    if os.getenv("LOCAL_PROD_PARITY", "1").lower() in ("0", "false", "no"):
        if verbose:
            print("  prod parity: SKIPPED (LOCAL_PROD_PARITY=0) — flags may differ from production", file=sys.stderr)
        return 0
    if not _CONFIG.exists():
        if verbose:
            print(f"  prod parity: {_CONFIG} missing — running on code defaults, "
                  "which may differ from production", file=sys.stderr)
        return 0
    applied = 0
    for line in _CONFIG.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if os.getenv(k) is None:
            os.environ[k] = v
            applied += 1
    if verbose:
        # stderr, not stdout: scripts such as xe_frontier_measure pipe JSON on
        # stdout, and a diagnostic line there corrupts the artifact.
        print(f"  prod parity: applied {applied} flags from config/prod-parity.env",
              file=sys.stderr)
    return applied
