import copy,hashlib,json,pytest
from app.fund_policy.strategic_metadata_acquisition_design_v4 import *
def _p():return json.loads(DEFAULT_PATH.read_text())
def test_exact_v4():
 assert hashlib.sha256(DEFAULT_PATH.read_bytes()).hexdigest()==EXPECTED_FILE_SHA256
 assert load_and_validate_design_v4()=={"valid":True,"benchmark_chain_promotion":False,"separate_run_activation_required":True,"implementation_authorized":False,"run_authorized":False,"content_hash":EXPECTED_CANONICAL_SHA256}
@pytest.mark.parametrize("f",["schema_version","artifact","as_of_date","owner_profile_id","status","purpose","run_id"])
def test_identity(f):
 p=_p();p[f]="x"
 with pytest.raises(ValueError):validate_design_v4(p)
@pytest.mark.parametrize("s",["claim_scope_correction","commit_activation_conjunction","recovery_supersession","required_additional_implementation_attacks","requested_future_owner_authority"])
def test_contract(s):
 p=_p();v=p[s];v.append("x") if isinstance(v,list) else v.update(extra=False)
 with pytest.raises(ValueError):validate_design_v4(p)
@pytest.mark.parametrize("a",tuple(_p()["authority"]))
def test_authority(a):
 p=copy.deepcopy(_p());p["authority"][a]=True
 with pytest.raises(ValueError):validate_design_v4(p)
def test_benchmark_and_run_attacks():
 p=_p();p["claim_scope_correction"]["exact_product_benchmark_name_and_version_chain"]["extraction_or_promotion_permitted"]=True
 with pytest.raises(ValueError):validate_design_v4(p)
 p=_p();p["requested_future_owner_authority"]["run_network_or_external_entitlement_access"]=True
 with pytest.raises(ValueError):validate_design_v4(p)
