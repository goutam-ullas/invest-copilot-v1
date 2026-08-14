import hashlib,json
from collections.abc import Mapping,Sequence
from decimal import Decimal
from typing import Any
from app.fund_policy.macro_vintage_manifest import canonical_vintage_row
from app.fund_policy.outcome_fx_offline_kernel_v6 import evaluate_synthetic_complete_universe
from app.fund_policy.outcome_fx_manifest_universe_v5 import DATASET_HASH,ENDPOINT_QUERY_SHA256,MANIFEST_HASH,MANIFEST_ROW_COUNT,PROFILE_ID,REGISTRY_HASH,SERIES_ID,SOURCE_ID
CUTOFF="2026-08-06T23:59:59.999999+00:00"
PROOF_KEYS={"complete_candidate_count","complete_candidate_universe_hash","complete_universe_binding_hash","latest_available_at_count","winning_revision_row_count","distinct_revision_id_count_at_latest_available_at","semantic_identity_hash","selected_revision_id","selected_available_at","selected_retrieved_at","selected_source_payload_hash","execution_contract_hash","manifest_hash","manifest_dataset_hash","manifest_row_count","query_contract_hash","manifest_cutoff","transaction_snapshot_hash"}
def _ch(v:Any)->str:return hashlib.sha256(json.dumps(v,allow_nan=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def evaluate_synthetic_complete_universe_v7(rows:Sequence[Mapping[str,Any]],*,endpoint_dates:tuple[str,str],snapshot_id:str):
 normalized=[]
 for raw in rows:
  row=canonical_vintage_row(raw)
  if Decimal(row["value"])<=0:raise ValueError("FX rate must be positive")
  if row["available_at"]>CUTOFF or row["retrieved_at"]>CUTOFF:raise ValueError("FX row exceeds cutoff")
  if not row["release_id"] or not row["revision_id"]:raise ValueError("FX revision identity missing")
  normalized.append(row)
 output=evaluate_synthetic_complete_universe(normalized,endpoint_dates=endpoint_dates,snapshot_id=snapshot_id)
 execution={"query_sha256":ENDPOINT_QUERY_SHA256,"fixed_scope":{"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID},"endpoint_dates":endpoint_dates,"manifest_hash":MANIFEST_HASH,"manifest_dataset_hash":DATASET_HASH,"manifest_row_count":MANIFEST_ROW_COUNT,"manifest_cutoff":CUTOFF,"snapshot_id":snapshot_id}
 binding=_ch({"execution_contract":execution,"canonical_rows":sorted(normalized,key=_ch)})
 for result in output.values():
  proof=result["proof"];proof["complete_universe_binding_hash"]=binding;proof.update({"execution_contract_hash":_ch(execution),"manifest_hash":MANIFEST_HASH,"manifest_dataset_hash":DATASET_HASH,"manifest_row_count":MANIFEST_ROW_COUNT,"query_contract_hash":ENDPOINT_QUERY_SHA256,"manifest_cutoff":CUTOFF,"transaction_snapshot_hash":_ch({"snapshot_id":snapshot_id,"isolation":"repeatable read","read_only":"on"})})
  if set(proof)!=PROOF_KEYS:raise ValueError("FX proof schema differs")
 return output
