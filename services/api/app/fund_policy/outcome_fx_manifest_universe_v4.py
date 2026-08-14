"""Additive remediation of the FX v3 implementation review findings."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import bindparam, text

from app.fund_policy.macro_vintage_manifest import verify_stored_vintage_manifest
from app.fund_policy.outcome_fx_manifest_universe_v3 import (
    CUTOFF, DATASET_HASH, ENDPOINT_QUERY, ENDPOINT_QUERY_SHA256, FXRunActivationClosed,
    MANIFEST_HASH, MANIFEST_ROW_COUNT, OWNER_ACCEPTANCE_PATH, OWNER_ACCEPTANCE_SHA256,
    PROFILE_ID, REGISTRY_HASH, SERIES_ID, SOURCE_ID, _validate_construction_authority,
)

REPO_ROOT=Path(__file__).resolve().parents[4]
PREDECESSOR_REVIEW_PATH=REPO_ROOT/"docs/fund/stage3-outcome-FX-policy-v3-implementation-independent-review-2026-08-09.json"
PREDECESSOR_REVIEW_SHA256="ba6d06d00c48492d0cc8d1b485466a3a2c710056610ce62cc5625eb588c8e7d9"
RUN_ACTIVATION_SHA256: str|None=None
_OWNED_TRANSACTION_TOKEN=object()
_ROW_FIELDS={"research_profile_id","source_registry_hash","source_id","series_id","observation_date","available_at","retrieved_at","release_id","revision_id","value","source_payload_hash"}

def _fh(path:Path)->str:return hashlib.sha256(path.read_bytes()).hexdigest()
def _cb(value:Any)->bytes:return json.dumps(value,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
def _ch(value:Any)->str:return hashlib.sha256(_cb(value)).hexdigest()

def execute_authorized_outcome_fx_reconciliation_v4()->None:
    _validate_construction_authority()
    if _fh(PREDECESSOR_REVIEW_PATH)!=PREDECESSOR_REVIEW_SHA256:raise ValueError("FX implementation review changed")
    if RUN_ACTIVATION_SHA256 is None:raise FXRunActivationClosed("FX v4 database and value execution remains closed")
    raise FXRunActivationClosed("FX v4 activation and internal anchor derivation are not implemented")

def _timestamp(value:Any)->str:
    if not isinstance(value,(str,datetime)):raise ValueError("timestamp type differs")
    parsed=value if isinstance(value,datetime) else datetime.fromisoformat(value.replace("Z","+00:00"))
    if parsed.tzinfo is None:raise ValueError("timestamp is timezone naive")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")

def _date(value:Any)->str:
    if isinstance(value,datetime):value=value.date()
    if isinstance(value,date):return value.isoformat()
    parsed=date.fromisoformat(str(value));return parsed.isoformat()

def _number(value:Any)->str:
    if isinstance(value,bool):raise ValueError("FX value cannot be boolean")
    try:number=Decimal(str(value))
    except (InvalidOperation,ValueError) as exc:raise ValueError("FX value differs") from exc
    if not number.is_finite() or number<=0 or not math.isfinite(float(number)):raise ValueError("FX value must be positive finite")
    rendered=format(number.normalize(),"f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered

def canonicalize_typed_row(raw:Mapping[str,Any])->dict[str,str]:
    if set(raw)!=_ROW_FIELDS:raise ValueError("FX typed row fields differ")
    row={key:str(raw[key]) for key in _ROW_FIELDS}
    row["observation_date"]=_date(raw["observation_date"]);row["available_at"]=_timestamp(raw["available_at"]);row["retrieved_at"]=_timestamp(raw["retrieved_at"]);row["value"]=_number(raw["value"])
    if (row["research_profile_id"]!=PROFILE_ID or row["source_registry_hash"]!=REGISTRY_HASH or row["source_id"]!=SOURCE_ID or row["series_id"]!=SERIES_ID or not row["release_id"] or not row["revision_id"] or len(row["source_payload_hash"])!=64):raise ValueError("FX typed row scope differs")
    if row["available_at"]>CUTOFF or row["retrieved_at"]>CUTOFF:raise ValueError("FX typed row exceeds cutoff")
    return row

def select_complete_typed_universe(rows:Sequence[Mapping[str,Any]],*,requested_dates:tuple[date,date],snapshot_id:str,manifest_verification:Mapping[str,Any])->dict[str,dict[str,Any]]:
    dates=tuple(_date(value) for value in requested_dates)
    if tuple(sorted(set(dates)))!=dates or len(dates)!=2:raise ValueError("internal endpoint dates differ")
    expected_verification={"verified":True,"manifest_hash":MANIFEST_HASH,"dataset_hash":DATASET_HASH,"row_count":MANIFEST_ROW_COUNT}
    if dict(manifest_verification)!=expected_verification:raise ValueError("manifest verification differs")
    if not isinstance(snapshot_id,str) or not snapshot_id:raise ValueError("transaction snapshot identity missing")
    normalized=[canonicalize_typed_row(row) for row in rows]
    if not normalized or any(row["observation_date"] not in dates for row in normalized):raise ValueError("complete endpoint universe differs")
    output={}
    for endpoint in dates:
        candidates=[row for row in normalized if row["observation_date"]==endpoint]
        if not candidates:raise ValueError("FX endpoint missing")
        latest=max(row["available_at"] for row in candidates);winners=[row for row in candidates if row["available_at"]==latest]
        revisions={row["revision_id"] for row in winners}
        if len(revisions)!=1:raise ValueError("FX latest revision IDs ambiguous")
        semantic_fields=sorted(_ROW_FIELDS-{"retrieved_at"});semantic={_ch({field:row[field] for field in semantic_fields}) for row in winners}
        if len(semantic)!=1:raise ValueError("FX winning semantic content conflicts")
        selected=min(winners,key=lambda row:row["retrieved_at"])
        output[endpoint]={"value":float(selected["value"]),"proof":{"complete_candidate_count":len(candidates),"complete_candidate_universe_hash":_ch(sorted(candidates,key=lambda row:(row["available_at"],row["revision_id"],row["source_payload_hash"],row["retrieved_at"]))),"latest_available_at_count":len(winners),"distinct_revision_id_count_at_latest_available_at":1,"winning_revision_row_count":len(winners),"semantic_identity_hash":next(iter(semantic)),"selected_revision_id":selected["revision_id"],"selected_available_at":selected["available_at"],"selected_retrieved_at":selected["retrieved_at"],"selected_source_payload_hash":selected["source_payload_hash"],"manifest_verification_result_hash":_ch(expected_verification),"manifest_hash":MANIFEST_HASH,"query_contract_hash":ENDPOINT_QUERY_SHA256,"transaction_snapshot_hash":_ch({"isolation":"repeatable read","read_only":"on","snapshot_id":snapshot_id})}}
    return output

def _query_in_owned_repeatable_read_transaction(conn,*,requested_dates:tuple[date,date],ownership_token:object):
    if ownership_token is not _OWNED_TRANSACTION_TOKEN:raise ValueError("connection is not implementation owned")
    isolation=str(conn.execute(text("SHOW transaction_isolation")).scalar_one()).casefold()
    read_only=str(conn.execute(text("SHOW transaction_read_only")).scalar_one()).casefold()
    if isolation!="repeatable read" or read_only not in {"on","true"}:raise ValueError("database transaction is not repeatable-read read-only")
    snapshot_id=str(conn.execute(text("SELECT txid_current_snapshot()::text")).scalar_one())
    verification=verify_stored_vintage_manifest(conn,MANIFEST_HASH)
    if verification.get("verified") is not True:raise ValueError("manifest verification failed before endpoint query")
    params={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_dates":tuple(_date(value) for value in requested_dates),"manifest_cutoff":CUTOFF}
    query=text(ENDPOINT_QUERY).bindparams(bindparam("observation_dates",expanding=True));rows=list(conn.execute(query,params).mappings())
    return select_complete_typed_universe(rows,requested_dates=requested_dates,snapshot_id=snapshot_id,manifest_verification=verification)
