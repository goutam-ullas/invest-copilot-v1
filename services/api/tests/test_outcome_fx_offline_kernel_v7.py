from datetime import date,datetime,timezone
from decimal import Decimal
import pytest
from app.fund_policy.outcome_fx_offline_kernel_v7 import *
from app.fund_policy.outcome_fx_manifest_universe_v5 import PROFILE_ID,REGISTRY_HASH,SERIES_ID,SOURCE_ID
D=("2025-11-28","2025-12-31")
def _r(day,**kw):
 r={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_date":date.fromisoformat(day),"available_at":datetime(2026,1,2,tzinfo=timezone.utc),"retrieved_at":datetime(2026,1,3,tzinfo=timezone.utc),"release_id":"17","revision_id":f"r-{day}","value":Decimal("1.05"),"source_payload_hash":"1"*64};r.update(kw);return r
def test_exact_proof_schema_and_frozen_contract_fields():
 result=evaluate_synthetic_complete_universe_v7([_r(D[0]),_r(D[1])],endpoint_dates=D,snapshot_id="s")
 proof=result[D[0]]["proof"];assert set(proof)==PROOF_KEYS
 assert proof["manifest_cutoff"]==CUTOFF and proof["manifest_hash"]==MANIFEST_HASH and proof["query_contract_hash"]==ENDPOINT_QUERY_SHA256
@pytest.mark.parametrize("change",[{"value":0},{"value":-1},{"revision_id":""},{"release_id":""},{"available_at":datetime(2026,8,7,tzinfo=timezone.utc)},{"retrieved_at":datetime(2026,8,7,tzinfo=timezone.utc)}])
def test_rate_cutoff_and_revision_attacks_fail(change):
 with pytest.raises(ValueError):evaluate_synthetic_complete_universe_v7([_r(D[0],**change),_r(D[1])],endpoint_dates=D,snapshot_id="s")
def test_extra_wrong_date_and_reordering_fail_or_remain_invariant():
 rows=[_r(D[0]),_r(D[1])]
 assert evaluate_synthetic_complete_universe_v7(rows,endpoint_dates=D,snapshot_id="s")==evaluate_synthetic_complete_universe_v7(list(reversed(rows)),endpoint_dates=D,snapshot_id="s")
 with pytest.raises(ValueError):evaluate_synthetic_complete_universe_v7(rows+[_r("2025-12-30")],endpoint_dates=D,snapshot_id="s")
