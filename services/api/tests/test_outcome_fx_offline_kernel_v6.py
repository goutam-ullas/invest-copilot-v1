import inspect
from datetime import date,datetime,timezone
from decimal import Decimal
import pytest
from app.fund_policy.outcome_fx_offline_kernel_v6 import evaluate_synthetic_complete_universe,execute_outcome_fx_offline_kernel_v6
from app.fund_policy.outcome_fx_manifest_universe_v5 import FXRunActivationClosed,PROFILE_ID,REGISTRY_HASH,SERIES_ID,SOURCE_ID
D=("2025-11-28","2025-12-31")
def _r(day,**kw):
 r={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_date":date.fromisoformat(day),"available_at":datetime(2026,1,2,tzinfo=timezone.utc),"retrieved_at":datetime(2026,1,3,tzinfo=timezone.utc),"release_id":"17","revision_id":f"r-{day}","value":Decimal("1.05"),"source_payload_hash":"1"*64};r.update(kw);return r
def test_kernel_entrypoint_no_args_and_closed():
 assert tuple(inspect.signature(execute_outcome_fx_offline_kernel_v6).parameters)==()
 with pytest.raises(FXRunActivationClosed):execute_outcome_fx_offline_kernel_v6()
def test_tied_row_order_is_fully_invariant_and_winner_count_present():
 a=_r(D[0]);b=_r(D[0]);rows=[a,b,_r(D[1])]
 left=evaluate_synthetic_complete_universe(rows,endpoint_dates=D,snapshot_id="s");right=evaluate_synthetic_complete_universe(list(reversed(rows)),endpoint_dates=D,snapshot_id="s")
 assert left==right and left[D[0]]["proof"]["winning_revision_row_count"]==2
def test_binding_changes_with_anchor_snapshot_or_row():
 rows=[_r(D[0]),_r(D[1])];base=evaluate_synthetic_complete_universe(rows,endpoint_dates=D,snapshot_id="s")
 changed=evaluate_synthetic_complete_universe(rows,endpoint_dates=D,snapshot_id="t")
 assert base[D[0]]["proof"]["complete_universe_binding_hash"]!=changed[D[0]]["proof"]["complete_universe_binding_hash"]
def test_ambiguity_conflict_and_missing_abstain():
 with pytest.raises(ValueError):evaluate_synthetic_complete_universe([_r(D[0],revision_id="a"),_r(D[0],revision_id="b",source_payload_hash="2"*64),_r(D[1])],endpoint_dates=D,snapshot_id="s")
 with pytest.raises(ValueError):evaluate_synthetic_complete_universe([_r(D[0]),_r(D[0],value=Decimal("1.06"),source_payload_hash="2"*64),_r(D[1])],endpoint_dates=D,snapshot_id="s")
 with pytest.raises(ValueError):evaluate_synthetic_complete_universe([_r(D[0])],endpoint_dates=D,snapshot_id="s")
