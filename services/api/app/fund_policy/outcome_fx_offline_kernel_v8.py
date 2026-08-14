import hashlib,json
from collections.abc import Mapping,Sequence
from typing import Any
from app.fund_policy.macro_vintage_manifest import canonical_vintage_row
from app.fund_policy.outcome_fx_offline_kernel_v7 import CUTOFF,evaluate_synthetic_complete_universe_v7
from app.fund_policy.outcome_fx_manifest_universe_v5 import DATASET_HASH,ENDPOINT_QUERY_SHA256,MANIFEST_HASH,MANIFEST_ROW_COUNT,PROFILE_ID,REGISTRY_HASH,SERIES_ID,SOURCE_ID
MANIFEST_VERIFICATION={"verified":True,"manifest_hash":MANIFEST_HASH,"dataset_hash":DATASET_HASH,"row_count":MANIFEST_ROW_COUNT}
PROOF_KEYS_V8={"complete_candidate_count","complete_candidate_universe_hash","complete_universe_binding_hash","latest_available_at_count","winning_revision_row_count","distinct_revision_id_count_at_latest_available_at","semantic_identity_hash","selected_revision_id","selected_available_at","selected_retrieved_at","selected_source_payload_hash","execution_contract_hash","manifest_hash","manifest_dataset_hash","manifest_row_count","manifest_verification_result_hash","query_contract_hash","query_parameters","manifest_cutoff","transaction_snapshot_hash"}
def _ch(v:Any)->str:return hashlib.sha256(json.dumps(v,allow_nan=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def evaluate_synthetic_complete_universe_v8(rows:Sequence[Mapping[str,Any]],*,endpoint_dates:tuple[str,str],snapshot_id:str):
 if type(snapshot_id) is not str or not snapshot_id.strip():raise ValueError("snapshot identity must be nonblank text")
 for raw in rows:
  row=canonical_vintage_row(raw)
  for field in ("release_id","revision_id","source_id","series_id","research_profile_id"):
   if not row[field].strip():raise ValueError("lineage identifier is blank")
 output=evaluate_synthetic_complete_universe_v7(rows,endpoint_dates=endpoint_dates,snapshot_id=snapshot_id)
 query_parameters={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_dates":list(endpoint_dates),"manifest_cutoff":CUTOFF}
 for result in output.values():
  proof=result["proof"];proof["manifest_verification_result_hash"]=_ch(MANIFEST_VERIFICATION);proof["query_parameters"]=query_parameters
  proof["execution_contract_hash"]=_ch({"query_contract_hash":ENDPOINT_QUERY_SHA256,"query_parameters":query_parameters,"manifest_verification":MANIFEST_VERIFICATION,"snapshot_id":snapshot_id})
  if set(proof)!=PROOF_KEYS_V8:raise ValueError("v8 proof schema differs")
 return output
