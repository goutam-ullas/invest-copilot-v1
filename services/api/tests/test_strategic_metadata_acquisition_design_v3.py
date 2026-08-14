import copy, hashlib, json
import pytest
from app.fund_policy.strategic_metadata_acquisition_design_v3 import DEFAULT_PATH,EXPECTED_CANONICAL_SHA256,EXPECTED_FILE_SHA256,load_and_validate_design_v3,validate_design_v3

def _p(): return json.loads(DEFAULT_PATH.read_text())

def test_exact_v3_validates_without_run_authority():
    assert hashlib.sha256(DEFAULT_PATH.read_bytes()).hexdigest()==EXPECTED_FILE_SHA256
    assert load_and_validate_design_v3()=={"valid":True,"results_blind":True,"free_form_outputs":False,"design_acceptance_can_activate_run":False,"implementation_authorized":False,"run_authorized":False,"content_hash":EXPECTED_CANONICAL_SHA256}

@pytest.mark.parametrize("field",["schema_version","artifact","as_of_date","owner_profile_id","status","purpose","run_id"])
def test_identity_mutation_fails(field):
    p=_p();p[field]="x"
    with pytest.raises(ValueError):validate_design_v3(p)

@pytest.mark.parametrize("section",["canonical_field_outputs","candidate_acceptance","terminal_package_contract","activation_gates","required_implementation_attack_matrix","requested_future_owner_authority"])
def test_contract_mutation_fails(section):
    p=_p();v=p[section];v.append("x") if isinstance(v,list) else v.update(extra=False)
    with pytest.raises(ValueError):validate_design_v3(p)

@pytest.mark.parametrize("authority",tuple(_p()["authority"]))
def test_authority_opening_fails(authority):
    p=copy.deepcopy(_p());p["authority"][authority]=True
    with pytest.raises(ValueError):validate_design_v3(p)

def test_free_form_output_and_run_activation_attacks_fail():
    p=_p();p["canonical_field_outputs"]["free_form_strings"]=True
    with pytest.raises(ValueError):validate_design_v3(p)
    p=_p();p["requested_future_owner_authority"]["run_execution_or_network_access"]=True
    with pytest.raises(ValueError):validate_design_v3(p)
