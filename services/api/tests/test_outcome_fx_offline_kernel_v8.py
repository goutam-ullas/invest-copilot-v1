from datetime import date,datetime,timezone
from decimal import Decimal
import pytest
from app.fund_policy.outcome_fx_offline_kernel_v8 import *
from app.fund_policy.outcome_fx_offline_kernel_v8 import _ch
from app.fund_policy.outcome_fx_manifest_universe_v5 import PROFILE_ID,REGISTRY_HASH,SERIES_ID,SOURCE_ID
D=("2025-11-28","2025-12-31")
def _r(day,**kw):
 r={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_date":date.fromisoformat(day),"available_at":datetime(2026,1,2,tzinfo=timezone.utc),"retrieved_at":datetime(2026,1,3,tzinfo=timezone.utc),"release_id":"17","revision_id":f"r-{day}","value":Decimal("1.05"),"source_payload_hash":"1"*64};r.update(kw);return r
def test_exact_v8_proof_preimages():
 proof=evaluate_synthetic_complete_universe_v8([_r(D[0]),_r(D[1])],endpoint_dates=D,snapshot_id="s")[D[0]]["proof"]
 assert set(proof)==PROOF_KEYS_V8 and proof["manifest_verification_result_hash"]==_ch(MANIFEST_VERIFICATION)
 assert proof["query_parameters"]["observation_dates"]==list(D)
@pytest.mark.parametrize("field",["release_id","revision_id"])
def test_whitespace_lineage_rejected(field):
 with pytest.raises(ValueError):evaluate_synthetic_complete_universe_v8([_r(D[0],**{field:"   "}),_r(D[1])],endpoint_dates=D,snapshot_id="s")
@pytest.mark.parametrize("snapshot",[None,1,True,"","   "])
def test_snapshot_exact_type_and_nonblank(snapshot):
 with pytest.raises(ValueError):evaluate_synthetic_complete_universe_v8([_r(D[0]),_r(D[1])],endpoint_dates=D,snapshot_id=snapshot)
