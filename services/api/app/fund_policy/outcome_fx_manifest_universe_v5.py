"""Noninjectable owned-transaction FX implementation remediation."""

from __future__ import annotations

import hashlib,json,os,re
from collections.abc import Mapping,Sequence
from datetime import date
from pathlib import Path
from typing import Any
from sqlalchemy import bindparam,create_engine,text
from app.fund_policy.macro_vintage_manifest import canonical_vintage_row,verify_stored_vintage_manifest
from app.fund_policy.outcome_fx_manifest_universe_v3 import ENDPOINT_QUERY,ENDPOINT_QUERY_SHA256,FXRunActivationClosed
from app.fund_policy.outcome_fx_manifest_universe_v4 import DATASET_HASH,MANIFEST_HASH,MANIFEST_ROW_COUNT,PROFILE_ID,REGISTRY_HASH,SERIES_ID,SOURCE_ID,_validate_construction_authority

REPO_ROOT=Path(__file__).resolve().parents[4]
PREDECESSOR_REVIEW_PATH=REPO_ROOT/"docs/fund/stage3-outcome-FX-policy-v3-implementation-remediation-v4-independent-review-2026-08-09.json"
PREDECESSOR_REVIEW_SHA256="0506befad5abc966b33571c26b677df2085651c614f2e7dde1b1c0520cad0618"
RUN_ACTIVATION_PATH=REPO_ROOT/"docs/fund/stage3-outcome-FX-policy-v3-run-activation.json"
RUN_ACTIVATION_SHA256: str|None=None
_HASH=re.compile(r"^[0-9a-f]{64}$")
_EXPECTED_VERIFICATION={"verified":True,"manifest_hash":MANIFEST_HASH,"dataset_hash":DATASET_HASH,"row_count":MANIFEST_ROW_COUNT}

def _bh(value:bytes)->str:return hashlib.sha256(value).hexdigest()
def _cb(value:Any)->bytes:return json.dumps(value,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
def _ch(value:Any)->str:return _bh(_cb(value))

def _load_exact_run_activation()->dict[str,Any]:
    if RUN_ACTIVATION_SHA256 is None or not RUN_ACTIVATION_PATH.is_file():raise FXRunActivationClosed("FX v5 exact run activation is absent")
    raw=RUN_ACTIVATION_PATH.read_bytes()
    if _bh(raw)!=RUN_ACTIVATION_SHA256:raise ValueError("FX run activation bytes differ")
    payload=json.loads(raw);expected={"schema_version","artifact","owner_profile_id","run_id","endpoint_dates","bindings","authority"}
    if set(payload)!=expected or payload["artifact"]!="stage3_outcome_FX_policy_v3_run_activation" or payload["owner_profile_id"]!="pilot_project_owner_personal_fund" or payload["run_id"]!="stage3_outcome_FX_policy_v3_run_1":raise ValueError("FX run activation identity differs")
    required_bindings={"design","design_review","owner_design_acceptance","implementation","tests","runtime_dependencies","implementation_review"}
    if set(payload["bindings"])!=required_bindings or not all(_HASH.fullmatch(str(value)) for value in payload["bindings"].values()):raise ValueError("FX run activation bindings differ")
    authority=payload["authority"]
    if set(authority)!={"one_database_value_query_and_reconciliation_run","PIT_use","feature_construction","calibration","selection","admission","allocation","deployment","orders","trades"} or authority["one_database_value_query_and_reconciliation_run"] is not True or any(authority[key] is not False for key in authority if key!="one_database_value_query_and_reconciliation_run"):raise ValueError("FX run activation authority differs")
    dates=tuple(date.fromisoformat(value).isoformat() for value in payload["endpoint_dates"])
    if len(dates)!=2 or tuple(sorted(set(dates)))!=dates:raise ValueError("FX activation endpoint dates differ")
    return payload

def _normalize_complete_rows(rows:Sequence[Mapping[str,Any]],endpoint_dates:tuple[str,str])->list[dict[str,Any]]:
    normalized=[]
    for raw in rows:
        row=canonical_vintage_row(raw)
        if row["research_profile_id"]!=PROFILE_ID or row["source_registry_hash"]!=REGISTRY_HASH or row["source_id"]!=SOURCE_ID or row["series_id"]!=SERIES_ID or row["observation_date"] not in endpoint_dates:raise ValueError("FX canonical row scope differs")
        if not _HASH.fullmatch(row["source_registry_hash"]) or not _HASH.fullmatch(row["source_payload_hash"]):raise ValueError("FX canonical row hash grammar differs")
        normalized.append(row)
    return sorted(normalized,key=lambda row:(row["observation_date"],row["available_at"],row["revision_id"],row["source_payload_hash"],row["retrieved_at"]))

def select_bound_complete_universe(rows:Sequence[Mapping[str,Any]],*,endpoint_dates:tuple[str,str],snapshot_id:str,manifest_verification:Mapping[str,Any])->dict[str,dict[str,Any]]:
    if dict(manifest_verification)!=_EXPECTED_VERIFICATION:raise ValueError("FX manifest verification differs")
    if not snapshot_id:raise ValueError("FX snapshot missing")
    normalized=_normalize_complete_rows(rows,endpoint_dates)
    params={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"endpoint_dates":endpoint_dates,"manifest_cutoff":"2026-08-06T23:59:59.999999+00:00"}
    universe_binding=_ch({"query_sha256":ENDPOINT_QUERY_SHA256,"parameters":params,"snapshot_id":snapshot_id,"manifest_verification":_EXPECTED_VERIFICATION,"rows":normalized})
    output={}
    for endpoint in endpoint_dates:
        candidates=[row for row in normalized if row["observation_date"]==endpoint]
        if not candidates:raise ValueError("FX endpoint missing")
        latest=max(row["available_at"] for row in candidates);winners=[row for row in candidates if row["available_at"]==latest]
        revisions={row["revision_id"] for row in winners}
        if len(revisions)!=1:raise ValueError("FX latest revisions ambiguous")
        semantic_fields=sorted(set(candidates[0])-{"retrieved_at"});semantic={_ch({field:row[field] for field in semantic_fields}) for row in winners}
        if len(semantic)!=1:raise ValueError("FX winning semantics conflict")
        selected=min(winners,key=lambda row:row["retrieved_at"])
        output[endpoint]={"value":selected["value"],"proof":{"complete_candidate_count":len(candidates),"complete_candidate_universe_hash":_ch(candidates),"complete_universe_binding_hash":universe_binding,"latest_available_at_count":len(winners),"distinct_revision_id_count_at_latest_available_at":1,"semantic_identity_hash":next(iter(semantic)),"selected_revision_id":selected["revision_id"],"selected_available_at":selected["available_at"],"selected_retrieved_at":selected["retrieved_at"],"selected_source_payload_hash":selected["source_payload_hash"],"manifest_verification_result_hash":_ch(_EXPECTED_VERIFICATION),"query_contract_hash":ENDPOINT_QUERY_SHA256,"transaction_snapshot_hash":_ch({"isolation":"repeatable read","read_only":"on","snapshot_id":snapshot_id})}}
    return output

def execute_authorized_outcome_fx_reconciliation_v5()->dict[str,dict[str,Any]]:
    """Own activation, engine, transaction, scope and anchors; no injection points."""
    _validate_construction_authority()
    if _bh(PREDECESSOR_REVIEW_PATH.read_bytes())!=PREDECESSOR_REVIEW_SHA256:raise ValueError("FX predecessor review changed")
    activation=_load_exact_run_activation();database_url=os.environ.get("DATABASE_URL")
    if not database_url:raise ValueError("DATABASE_URL unavailable after accepted activation")
    engine=create_engine(database_url,pool_pre_ping=True)
    dates=tuple(activation["endpoint_dates"])
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
            with conn.begin():
                conn.execute(text("SET TRANSACTION READ ONLY"))
                isolation=str(conn.execute(text("SHOW transaction_isolation")).scalar_one()).casefold();read_only=str(conn.execute(text("SHOW transaction_read_only")).scalar_one()).casefold()
                if isolation!="repeatable read" or read_only not in {"on","true"}:raise ValueError("owned transaction characteristics differ")
                snapshot=str(conn.execute(text("SELECT txid_current_snapshot()::text")).scalar_one());verification=verify_stored_vintage_manifest(conn,MANIFEST_HASH)
                if verification!=_EXPECTED_VERIFICATION:raise ValueError("stored manifest rebuild differs")
                query=text(ENDPOINT_QUERY).bindparams(bindparam("observation_dates",expanding=True));params={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_dates":dates,"manifest_cutoff":"2026-08-06T23:59:59.999999+00:00"}
                rows=list(conn.execute(query,params).mappings());return select_bound_complete_universe(rows,endpoint_dates=dates,snapshot_id=snapshot,manifest_verification=verification)
    finally:engine.dispose()
