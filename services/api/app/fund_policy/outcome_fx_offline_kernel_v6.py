"""Reviewable offline FX selection kernel with no activation or database surface."""

from __future__ import annotations

import hashlib,json
from collections.abc import Mapping,Sequence
from typing import Any
from app.fund_policy.macro_vintage_manifest import canonical_vintage_row
from app.fund_policy.outcome_fx_manifest_universe_v5 import (
    DATASET_HASH,ENDPOINT_QUERY_SHA256,FXRunActivationClosed,MANIFEST_HASH,
    MANIFEST_ROW_COUNT,PROFILE_ID,REGISTRY_HASH,SERIES_ID,SOURCE_ID,_HASH,
)

_VERIFY={"verified":True,"manifest_hash":MANIFEST_HASH,"dataset_hash":DATASET_HASH,"row_count":MANIFEST_ROW_COUNT}
def _cb(v:Any)->bytes:return json.dumps(v,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
def _ch(v:Any)->str:return hashlib.sha256(_cb(v)).hexdigest()

def execute_outcome_fx_offline_kernel_v6()->None:
    raise FXRunActivationClosed("FX v6 is an offline kernel; activation, database, and values remain closed")

def evaluate_synthetic_complete_universe(rows:Sequence[Mapping[str,Any]],*,endpoint_dates:tuple[str,str],snapshot_id:str)->dict[str,dict[str,Any]]:
    if len(endpoint_dates)!=2 or tuple(sorted(set(endpoint_dates)))!=endpoint_dates:raise ValueError("synthetic endpoint dates differ")
    if not snapshot_id:raise ValueError("synthetic snapshot missing")
    normalized=[]
    for raw in rows:
        row=canonical_vintage_row(raw)
        if row["research_profile_id"]!=PROFILE_ID or row["source_registry_hash"]!=REGISTRY_HASH or row["source_id"]!=SOURCE_ID or row["series_id"]!=SERIES_ID or row["observation_date"] not in endpoint_dates:raise ValueError("synthetic canonical row scope differs")
        if not _HASH.fullmatch(row["source_registry_hash"]) or not _HASH.fullmatch(row["source_payload_hash"]):raise ValueError("synthetic hash grammar differs")
        normalized.append(row)
    normalized=sorted(normalized,key=lambda row:(row["observation_date"],row["available_at"],row["revision_id"],row["source_payload_hash"],row["retrieved_at"],_ch(row)))
    execution_contract={"query_sha256":ENDPOINT_QUERY_SHA256,"fixed_scope":{"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID},"endpoint_dates":endpoint_dates,"manifest":_VERIFY,"snapshot_id":snapshot_id}
    universe_binding=_ch({"execution_contract":execution_contract,"canonical_rows":normalized})
    output={}
    for endpoint in endpoint_dates:
        candidates=[row for row in normalized if row["observation_date"]==endpoint]
        if not candidates:raise ValueError("synthetic endpoint missing")
        latest=max(row["available_at"] for row in candidates);winners=[row for row in candidates if row["available_at"]==latest];revisions={row["revision_id"] for row in winners}
        if len(revisions)!=1:raise ValueError("synthetic latest revisions ambiguous")
        semantic_fields=sorted(set(candidates[0])-{"retrieved_at"});semantic={_ch({f:r[f] for f in semantic_fields}) for r in winners}
        if len(semantic)!=1:raise ValueError("synthetic winning semantics conflict")
        selected=min(winners,key=lambda row:row["retrieved_at"])
        output[endpoint]={"value":selected["value"],"proof":{"complete_candidate_count":len(candidates),"complete_candidate_universe_hash":_ch(candidates),"complete_universe_binding_hash":universe_binding,"latest_available_at_count":len(winners),"winning_revision_row_count":len(winners),"distinct_revision_id_count_at_latest_available_at":1,"semantic_identity_hash":next(iter(semantic)),"selected_revision_id":selected["revision_id"],"selected_available_at":selected["available_at"],"selected_retrieved_at":selected["retrieved_at"],"selected_source_payload_hash":selected["source_payload_hash"],"execution_contract_hash":_ch(execution_contract)}}
    return output
