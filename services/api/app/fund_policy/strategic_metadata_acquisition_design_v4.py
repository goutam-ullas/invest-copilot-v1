import hashlib,json
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from app.fund_policy.strategic_metadata_acquisition_design_v3 import validate_design_v3
REPO_ROOT=Path(__file__).resolve().parents[4]
DEFAULT_PATH=REPO_ROOT/"docs/fund/strategic-policy-metadata-acquisition-design-v4-2026-08-09.json"
EXPECTED_FILE_SHA256="60c4c708828a008969d192aab2bbddb16978ea859f820a9c9cbd8cdc9b3b85a6"
EXPECTED_CANONICAL_SHA256="46829a9cddbe1b463ef17956817ca3bbd44fca94707ca07ae1117ae897e0b99e"
EXPECTED_BINDINGS={"v3_design":("docs/fund/strategic-policy-metadata-acquisition-design-v3-2026-08-09.json","77a76a6728a01fe1a53d753c791bb7af27a22e23e658111a85449e918d36dd20"),"v3_validator":("services/api/app/fund_policy/strategic_metadata_acquisition_design_v3.py","93ccdd092249f19481e86d74b468c51345c520a5ab5f2aabc150c42dab3e1f9c"),"v3_tests":("services/api/tests/test_strategic_metadata_acquisition_design_v3.py","38761ead1c58ebbd1184f69aa1463e2efb51d7e4f175f77e3e0a4342bae4f50a"),"v3_independent_review":("docs/fund/strategic-policy-metadata-acquisition-design-v3-independent-review-2026-08-09.json","82b8d1300f115a17d0f01395c5972147fa37be9db30c284705a15a9f59a59a0a")}
def _fh(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def _ch(v:Any):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def validate_design_v4(payload:Mapping[str,Any],*,repo_root:Path=REPO_ROOT):
    if _ch(payload)!=EXPECTED_CANONICAL_SHA256:raise ValueError("metadata acquisition v4 differs")
    if set(payload["bindings"])!=set(EXPECTED_BINDINGS):raise ValueError("bindings differ")
    for k,(p,s) in EXPECTED_BINDINGS.items():
        if payload["bindings"][k]!={"path":p,"sha256":s}:raise ValueError("binding differs")
        if not (repo_root/p).is_file() or _fh(repo_root/p)!=s:raise ValueError("binding missing or changed")
    validate_design_v3(json.loads((repo_root/EXPECTED_BINDINGS["v3_design"][0]).read_text()),repo_root=repo_root)
    if payload["claim_scope_correction"]["exact_product_benchmark_name_and_version_chain"]["extraction_or_promotion_permitted"] is not False:raise ValueError("benchmark chain opened")
    if payload["requested_future_owner_authority"]["run_network_or_external_entitlement_access"] is not False:raise ValueError("run opened")
    if any(payload["authority"].values()):raise ValueError("authority opened")
    return {"valid":True,"benchmark_chain_promotion":False,"separate_run_activation_required":True,"implementation_authorized":False,"run_authorized":False,"content_hash":EXPECTED_CANONICAL_SHA256}
def load_and_validate_design_v4(path:Path=DEFAULT_PATH):
    if path.resolve()!=DEFAULT_PATH.resolve():raise ValueError("exact path required")
    if _fh(path)!=EXPECTED_FILE_SHA256:raise ValueError("file bytes differ")
    return validate_design_v4(json.loads(path.read_text()))
