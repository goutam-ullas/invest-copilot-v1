import json,inspect
from datetime import date,datetime,timezone
from decimal import Decimal
import pytest
from app.fund_policy.outcome_fx_manifest_universe_v5 import (
    FXRunActivationClosed, PROFILE_ID, REGISTRY_HASH, SERIES_ID, SOURCE_ID,
    _EXPECTED_VERIFICATION, _bh, _load_exact_run_activation,
    execute_authorized_outcome_fx_reconciliation_v5, select_bound_complete_universe,
)

DATES=("2025-11-28","2025-12-31")
def _row(day,**changes):
 row={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_date":date.fromisoformat(day),"available_at":datetime(2026,1,2,tzinfo=timezone.utc),"retrieved_at":datetime(2026,1,3,tzinfo=timezone.utc),"release_id":"17","revision_id":f"r-{day}","value":Decimal("1.0500"),"source_payload_hash":"1"*64};row.update(changes);return row
def test_public_runtime_has_no_injection_points_and_activation_closed():
 assert tuple(inspect.signature(execute_authorized_outcome_fx_reconciliation_v5).parameters)==()
 with pytest.raises(FXRunActivationClosed):execute_authorized_outcome_fx_reconciliation_v5()
def test_bound_digest_is_reordering_invariant_and_binds_anchors_parameters_snapshot():
 rows=[_row(DATES[0]),_row(DATES[1])]
 left=select_bound_complete_universe(rows,endpoint_dates=DATES,snapshot_id="s1",manifest_verification=_EXPECTED_VERIFICATION)
 right=select_bound_complete_universe(list(reversed(rows)),endpoint_dates=DATES,snapshot_id="s1",manifest_verification=_EXPECTED_VERIFICATION)
 assert left==right
 changed=select_bound_complete_universe(rows,endpoint_dates=DATES,snapshot_id="s2",manifest_verification=_EXPECTED_VERIFICATION)
 assert left[DATES[0]]["proof"]["complete_universe_binding_hash"]!=changed[DATES[0]]["proof"]["complete_universe_binding_hash"]
def test_canonical_decimal_is_preserved_without_float_round_trip():
 result=select_bound_complete_universe([_row(DATES[0],value=Decimal("1.0500")),_row(DATES[1])],endpoint_dates=DATES,snapshot_id="s",manifest_verification=_EXPECTED_VERIFICATION)
 assert result[DATES[0]]["value"]=="1.05"
@pytest.mark.parametrize("field",["source_registry_hash","source_payload_hash"])
def test_malformed_hash_grammar_fails(field):
 with pytest.raises(ValueError):select_bound_complete_universe([_row(DATES[0],**{field:"g"*64}),_row(DATES[1])],endpoint_dates=DATES,snapshot_id="s",manifest_verification=_EXPECTED_VERIFICATION)
def test_activation_schema_authority_and_date_attacks(tmp_path,monkeypatch):
 base={"schema_version":"1.0","artifact":"stage3_outcome_FX_policy_v3_run_activation","owner_profile_id":"pilot_project_owner_personal_fund","run_id":"stage3_outcome_FX_policy_v3_run_1","endpoint_dates":list(DATES),"bindings":{key:"1"*64 for key in ("design","design_review","owner_design_acceptance","implementation","tests","runtime_dependencies","implementation_review")},"authority":{"one_database_value_query_and_reconciliation_run":True,"PIT_use":False,"feature_construction":False,"calibration":False,"selection":False,"admission":False,"allocation":False,"deployment":False,"orders":False,"trades":False}}
 path=tmp_path/"activation.json";path.write_text(json.dumps(base,separators=(",",":")))
 monkeypatch.setattr("app.fund_policy.outcome_fx_manifest_universe_v5.RUN_ACTIVATION_PATH",path);monkeypatch.setattr("app.fund_policy.outcome_fx_manifest_universe_v5.RUN_ACTIVATION_SHA256",_bh(path.read_bytes()))
 assert _load_exact_run_activation()["endpoint_dates"]==list(DATES)
 for mutation in (lambda p:p["authority"].update(PIT_use=True),lambda p:p["bindings"].pop("tests"),lambda p:p.update(endpoint_dates=[DATES[1],DATES[0]])):
  payload=json.loads(path.read_text());mutation(payload);path.write_text(json.dumps(payload,separators=(",",":")));monkeypatch.setattr("app.fund_policy.outcome_fx_manifest_universe_v5.RUN_ACTIVATION_SHA256",_bh(path.read_bytes()))
  with pytest.raises(ValueError):_load_exact_run_activation()
