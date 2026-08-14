"""Exact validator for metadata acquisition design v3."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.fund_policy.strategic_metadata_acquisition_design_v2 import validate_design_v2

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-design-v3-2026-08-09.json"
EXPECTED_FILE_SHA256 = "77a76a6728a01fe1a53d753c791bb7af27a22e23e658111a85449e918d36dd20"
EXPECTED_CANONICAL_SHA256 = "b6275b6f1203cb9c1354c1dbdd0b55e44fa79a94a7fc49c238abb218406b2178"
EXPECTED_BINDINGS = {
    "v2_design": ("docs/fund/strategic-policy-metadata-acquisition-design-v2-2026-08-09.json", "1f0fa10491e08703139952b60a53071723d25d1fa030508495af4649a9d39f21"),
    "v2_validator": ("services/api/app/fund_policy/strategic_metadata_acquisition_design_v2.py", "35fcc13ee7018de207a4c902009e5a4c71b7ea358dd586afb025b02b067df416"),
    "v2_tests": ("services/api/tests/test_strategic_metadata_acquisition_design_v2.py", "a74ecd7b6cdf7e456996122924577f5547865e013d1b1efadba98a0df87b6a22"),
    "v2_independent_review": ("docs/fund/strategic-policy-metadata-acquisition-design-v2-independent-review-2026-08-09.json", "618d5f24b1389f6f08145103cc7b798d66b3d2e5695ed1bc67264f339a6cb045"),
}

def _fh(path: Path) -> str: return hashlib.sha256(path.read_bytes()).hexdigest()
def _ch(value: Any) -> str: return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def validate_design_v3(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if _ch(payload) != EXPECTED_CANONICAL_SHA256: raise ValueError("metadata acquisition v3 differs")
    if set(payload["bindings"]) != set(EXPECTED_BINDINGS): raise ValueError("metadata acquisition v3 bindings differ")
    for key,(path,sha) in EXPECTED_BINDINGS.items():
        if payload["bindings"][key] != {"path":path,"sha256":sha}: raise ValueError(f"binding differs: {key}")
        candidate=repo_root/path
        if not candidate.is_file() or _fh(candidate)!=sha: raise ValueError(f"binding missing or changed: {key}")
    validate_design_v2(json.loads((repo_root/EXPECTED_BINDINGS["v2_design"][0]).read_text()),repo_root=repo_root)
    if payload["canonical_field_outputs"]["free_form_strings"] is not False: raise ValueError("free form output opened")
    if payload["activation_gates"]["design_acceptance_cannot_activate_run"] is not True: raise ValueError("activation gates weakened")
    if payload["requested_future_owner_authority"]["run_execution_or_network_access"] is not False: raise ValueError("run requested")
    if any(payload["authority"].values()): raise ValueError("current authority opened")
    return {"valid":True,"results_blind":True,"free_form_outputs":False,"design_acceptance_can_activate_run":False,"implementation_authorized":False,"run_authorized":False,"content_hash":EXPECTED_CANONICAL_SHA256}

def load_and_validate_design_v3(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve()!=DEFAULT_PATH.resolve(): raise ValueError("exact v3 path required")
    if _fh(path)!=EXPECTED_FILE_SHA256: raise ValueError("v3 file bytes differ")
    return validate_design_v3(json.loads(path.read_text()))
