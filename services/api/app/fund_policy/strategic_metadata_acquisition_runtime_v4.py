"""Offline runtime foundation for the accepted SP2a metadata acquisition v4 design."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import math
import os
import re
import secrets
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.fund_policy.strategic_metadata_acquisition_design_v4 import load_and_validate_design_v4


REPO_ROOT = Path(__file__).resolve().parents[4]
OWNER_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-owner-acceptance-2026-08-09.json"
OWNER_ACCEPTANCE_SHA256 = "d85f1538ee5b6bb4ab5931e229b8971f6f675cfeca44234b1780b6d130e2bd4b"
RUN_ID = "SP2a_metadata_acquisition_2026_08_09_run_1"
WIRE_LIMIT = 25_000_000
DECODED_LIMIT = 25_000_000
EXTRACTED_TEXT_LIMIT = 2_000_000
RUN_ACTIVATION_SHA256: str | None = None
_HASH = re.compile(r"^[0-9a-f]{64}$")
_ECONOMIC_PATTERN = re.compile(
    r"(?i)(price|NAV|yield|return|index level|distribution|FX|portfolio value)\s*[:=]\s*[-+]?\d"
)

TARGETS = {
    "cash_EUR_overnight": {"ordinal":1,"instrument_id":"cash-xtrackers-eur-overnight-1c","ISIN":"LU0290358497","benchmark":"Solactive_ESTR_plus_8_5_Daily_Total_Return","URL":"https://etf.dws.com/en-gb/AssetDownload/Index/42e11275-ddf0-45d2-8319-ad55635c3a08/LU0290358497-GBB-FS-EN-2020-12-31.pdf","content_type":"application/pdf","provider":"DWS|LU0290358497","return_allowed":True},
    "global_equity": {"ordinal":2,"instrument_id":"global-equity-spdr-acwi-imi-acc","ISIN":"IE00B3YLTY66","benchmark":"MSCI_ACWI_IMI_Index","URL":"https://www.ssga.com/uk/en_gb/institutional/etfs/state-street-spdr-msci-all-country-world-investable-market-ucits-etf-acc-spyi-gy","content_type":"text/html","provider":"State_Street|IE00B3YLTY66","return_allowed":False},
    "nominal_EUR_government_bonds": {"ordinal":3,"instrument_id":"nominal-government-bonds-ishares-core-eur","ISIN":"IE00B4WXJJ64","benchmark":"Bloomberg_Euro_Treasury_Bond_Index","URL":"https://www.ishares.com/uk/individual/en/products/251740/ishares-core-govt-bond-ucits-etf","content_type":"text/html","provider":"BlackRock_iShares|IE00B4WXJJ64","return_allowed":False},
    "EUR_inflation_linked_bonds": {"ordinal":4,"instrument_id":"inflation-bonds-ishares-eur-linked","ISIN":"IE00B0M62X26","benchmark":"BBG_Euro_Government_Inflation_Linked_Bond_Index_EUR","URL":"https://www.ishares.com/uk/professional/en/products/251739/ishares-inflation-linked-govt-bond-ucits-etf","content_type":"text/html","provider":"BlackRock_iShares|IE00B0M62X26","return_allowed":False},
    "physical_gold": {"ordinal":5,"instrument_id":"gold-ishares-physical-gold-etc","ISIN":"IE00B4ND3602","benchmark":"LBMA_Gold_Price","URL":"https://www.ishares.com/uk/individual/en/products/258441/ishares-physical-gold-etc-fund","content_type":"text/html","provider":"BlackRock_iShares|IE00B4ND3602","return_allowed":False},
    "broad_commodities": {"ordinal":6,"instrument_id":"commodities-ishares-diversified-swap-de","ISIN":"DE000A0H0728","benchmark":"Bloomberg_Commodity_Euro_Total_Return_Index","URL":"https://www.ishares.com/uk/professionals/en/products/251772/ishares-dow-jonesubs-commodity-swap-ucits-etf-de-fund","content_type":"text/html","provider":"BlackRock_iShares|DE000A0H0728","return_allowed":True},
}
RETURN_ENUM = {"price_return","gross_total_return","net_total_return","total_return","capitalizing_NAV_net_of_fund_fees","no_income_return","unresolved"}
EXPECTED_TARGET_ORDER = tuple(TARGETS)


class MetadataRunActivationClosed(RuntimeError): pass

def _bytes_hash(value: bytes) -> str: return hashlib.sha256(value).hexdigest()
def _canonical_bytes(value: Any) -> bytes: return json.dumps(value,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
def _canonical_hash(value: Any) -> str: return _bytes_hash(_canonical_bytes(value))

def _validate_construction_authority() -> None:
    load_and_validate_design_v4()
    if _bytes_hash(OWNER_ACCEPTANCE_PATH.read_bytes()) != OWNER_ACCEPTANCE_SHA256: raise ValueError("metadata v4 owner acceptance changed")
    acceptance=json.loads(OWNER_ACCEPTANCE_PATH.read_text()); authority=acceptance["authorization"]
    if acceptance["accepted_request"]["sha256"]!="63446103c735b136c1e983da923c2cbc7003b487e37c70a4c18162b2ade2a062": raise ValueError("metadata request differs")
    if authority["implementation"] is not True or authority["synthetic_adversarial_tests"] is not True: raise ValueError("metadata construction authority absent")
    for key,value in authority.items():
        if key not in {"implementation","synthetic_adversarial_tests","independent_implementation_review"} and value is not False: raise ValueError("metadata acceptance opens prohibited authority")

def execute_authorized_metadata_run() -> None:
    """Fail before lock, filesystem mutation, environment, or network access."""
    _validate_construction_authority()
    if RUN_ACTIVATION_SHA256 is None: raise MetadataRunActivationClosed("metadata v4 run and network access remains closed")
    raise MetadataRunActivationClosed("metadata v4 run activation validator is not implemented")

def validate_transport_payload(*,target_id:str,requested_URL:str,final_URL:str,status:int,content_type:str,content_encoding:str,wire_body:bytes)->bytes:
    target=TARGETS[target_id]
    if requested_URL!=target["URL"] or final_URL!=requested_URL: raise ValueError("URL or redirect differs")
    if status!=200: raise ValueError("HTTP status differs")
    if content_type.split(";",1)[0].strip().lower()!=target["content_type"]: raise ValueError("content type differs")
    if len(wire_body)>WIRE_LIMIT: raise ValueError("wire body exceeds limit")
    if content_encoding=="identity": decoded=wire_body
    elif content_encoding=="gzip":
        with gzip.GzipFile(fileobj=io.BytesIO(wire_body), mode="rb") as stream:
            decoded=stream.read(DECODED_LIMIT + 1)
    else: raise ValueError("content encoding differs")
    if len(decoded)>DECODED_LIMIT: raise ValueError("decoded body exceeds limit")
    if target["content_type"]=="text/html": decoded.decode("utf-8",errors="strict")
    elif any(marker in decoded for marker in (b"/Encrypt",b"/JavaScript",b"/JS")): raise ValueError("PDF encryption or active content prohibited")
    return decoded

def identity_gate(target_id:str,visible_identity_text:str)->bool:
    target=TARGETS[target_id]
    if len(visible_identity_text.encode("utf-8"))>EXTRACTED_TEXT_LIMIT: raise ValueError("extracted text exceeds limit")
    normalized=lambda value: re.sub(r"[^a-z0-9]+","",value.casefold())
    return normalized(target["ISIN"]) in normalized(visible_identity_text) and normalized(target["benchmark"]) in normalized(visible_identity_text)

def extract_canonical_fields(target_id:str,nodes:Sequence[Mapping[str,Any]],*,raw_sha256:str)->list[dict[str,Any]]:
    if not _HASH.fullmatch(raw_sha256): raise ValueError("raw hash invalid")
    target=TARGETS[target_id]; candidates:dict[str,list[dict[str,Any]]]={}
    for node in nodes:
        if set(node)!={"document_kind","ordinal","label","text","structural_kind"}: raise ValueError("visible node schema differs")
        if node["structural_kind"] in {"table","chart","script","style","svg","canvas","iframe","json_array","repeated_numeric_row"}: continue
        if node["structural_kind"]!="text": raise ValueError("visible node kind differs")
        ordinal=node["ordinal"]
        if isinstance(ordinal,bool) or not isinstance(ordinal,int) or not 1<=ordinal<=10000: raise ValueError("source locator ordinal invalid")
        if node["document_kind"] not in {"PDF_page","HTML_element"} or node["label"] not in {"benchmark","provider_identifier","return_type"}: raise ValueError("source locator enum invalid")
        text_value=node["text"]
        if not isinstance(text_value,str) or "\n" in text_value or _ECONOMIC_PATTERN.search(text_value): continue
        field=None; normalized=None
        if node["label"]=="provider_identifier" and text_value==target["provider"]:
            field="provider_and_identifier";normalized=target["provider"]
        elif node["label"]=="return_type" and target["return_allowed"] and text_value in RETURN_ENUM:
            field="return_type_and_distribution_reinvestment";normalized=text_value
        # Benchmark text is identity evidence only and can never promote a historical chain field.
        if field:
            candidates.setdefault(field,[]).append({"field_name":field,"state":"SOURCE_BOUND_candidate","normalized_string":normalized,"raw_sha256":raw_sha256,"source_locator":{"document_kind":node["document_kind"],"ordinal":ordinal,"label":node["label"]}})
    output=[]
    for field,records in sorted(candidates.items()):
        unique={_canonical_hash(record):record for record in records}
        if len(unique)==1: output.append(next(iter(unique.values())))
    return output

def build_synthetic_terminal_package(*,design_sha256:str,implementation_sha256:str,implementation_review_sha256:str,owner_design_acceptance_sha256:str,owner_run_activation_sha256:str,target_results:Sequence[Mapping[str,Any]])->dict[str,bytes]:
    hashes=(design_sha256,implementation_sha256,implementation_review_sha256,owner_design_acceptance_sha256,owner_run_activation_sha256)
    if not all(_HASH.fullmatch(value) for value in hashes): raise ValueError("package governance hash invalid")
    if tuple(result.get("target_id") for result in target_results)!=EXPECTED_TARGET_ORDER: raise ValueError("package target order differs")
    files:dict[str,bytes]={}; registry_targets=[]; gaps=[]; attempts=[]; statuses=[]
    for result in target_results:
        if set(result)!={"target_id","status","failure_class","raw_body","content_type","identity_gate_passed","fields","started_at","completed_at"}: raise ValueError("target result schema differs")
        target_id=result["target_id"];target=TARGETS[target_id];raw=result["raw_body"]
        if raw is not None and not isinstance(raw,bytes): raise ValueError("raw body type differs")
        raw_hash=_bytes_hash(raw) if raw is not None else None
        raw_name=f"raw-target-{target['ordinal']:02d}.bin"
        if raw is not None: files[raw_name]=raw
        fields=result["fields"]
        if any(record.get("raw_sha256")!=raw_hash for record in fields): raise ValueError("field raw hash mismatch")
        registry_targets.append({"target_id":target_id,"instrument_id":target["instrument_id"],"ISIN":target["ISIN"],"status":result["status"],"raw_sha256":raw_hash,"content_type":result["content_type"],"identity_gate_passed":result["identity_gate_passed"],"fields":fields})
        promoted={record["field_name"] for record in fields}
        for field in ("exact_product_benchmark_name_and_version_chain","methodology_versions_and_effective_dates","provider_and_identifier","return_type_and_distribution_reinvestment"):
            if field not in promoted: gaps.append({"target_id":target_id,"field_name":field,"predecessor_state":"unchanged","result_state":"unchanged","failure_class":result["failure_class"] or "not_promoted"})
        attempts.append({"target_id":target_id,"attempted_once":True,"started_at":result["started_at"],"completed_at":result["completed_at"],"HTTP_status_class":"2xx" if raw is not None else "none","wire_bytes":len(raw) if raw is not None else 0,"decoded_bytes":len(raw) if raw is not None else 0,"raw_sha256":raw_hash,"terminal_status":result["status"],"failure_class":result["failure_class"]})
        statuses.append({"target_id":target_id,"status":result["status"]})
    base={"schema_version":"1.0","owner_profile_id":"pilot_project_owner_personal_fund","run_id":RUN_ID,"design_sha256":design_sha256}
    files["candidate-registry.json"]=_canonical_bytes({**base,"targets":registry_targets})
    files["residual-gap-matrix.json"]=_canonical_bytes({**base,"gaps":gaps})
    files["attempt-ledger.json"]=_canonical_bytes({**base,"attempts":attempts})
    expected_raw={f"raw-target-{i:02d}.bin" for i in range(1,7)}
    present={name:{"sha256":_bytes_hash(body),"size":len(body)} for name,body in sorted(files.items())}
    commit={**base,"implementation_sha256":implementation_sha256,"implementation_review_sha256":implementation_review_sha256,"owner_design_acceptance_sha256":owner_design_acceptance_sha256,"owner_run_activation_sha256":owner_run_activation_sha256,"terminal_state":"COMMITTED_COMPLETE" if all(item["status"]=="success" for item in statuses) else "COMMITTED_WITH_GAPS","present_files":present,"absent_files":sorted(expected_raw-set(files)),"target_terminal_statuses":statuses}
    commit["package_hash"]=_canonical_hash(commit);files["COMMIT.json"]=_canonical_bytes(commit)
    return files

def validate_terminal_package(files:Mapping[str,bytes])->dict[str,Any]:
    if "COMMIT.json" not in files: raise ValueError("COMMIT missing")
    commit=json.loads(files["COMMIT.json"]);declared=commit.pop("package_hash",None)
    if declared!=_canonical_hash(commit): raise ValueError("COMMIT package hash mismatch")
    expected_keys={"schema_version","owner_profile_id","run_id","design_sha256","implementation_sha256","implementation_review_sha256","owner_design_acceptance_sha256","owner_run_activation_sha256","terminal_state","present_files","absent_files","target_terminal_statuses"}
    if set(commit)!=expected_keys: raise ValueError("COMMIT fields differ")
    for name,meta in commit["present_files"].items():
        if name not in files or meta!={"sha256":_bytes_hash(files[name]),"size":len(files[name])}: raise ValueError("COMMIT file binding mismatch")
    if set(files)-{"COMMIT.json"}!=set(commit["present_files"]): raise ValueError("unbound package file")
    if tuple(item.get("target_id") for item in commit["target_terminal_statuses"])!=EXPECTED_TARGET_ORDER: raise ValueError("terminal target order differs")
    required_json={"candidate-registry.json","residual-gap-matrix.json","attempt-ledger.json"}
    raw_names={f"raw-target-{i:02d}.bin" for i in range(1,7)}
    if not required_json<=set(files) or set(commit["absent_files"])!=raw_names-(set(files)&raw_names): raise ValueError("package file cardinality differs")
    registry=json.loads(files["candidate-registry.json"]);gaps=json.loads(files["residual-gap-matrix.json"]);ledger=json.loads(files["attempt-ledger.json"])
    base={key:commit[key] for key in ("schema_version","owner_profile_id","run_id","design_sha256")}
    if {key:registry[key] for key in base}!=base or {key:gaps[key] for key in base}!=base or {key:ledger[key] for key in base}!=base: raise ValueError("cross-file governance identity differs")
    registry_targets=registry.get("targets");attempts=ledger.get("attempts")
    if tuple(item.get("target_id") for item in registry_targets or [])!=EXPECTED_TARGET_ORDER or tuple(item.get("target_id") for item in attempts or [])!=EXPECTED_TARGET_ORDER: raise ValueError("cross-file target order differs")
    status_map={item["target_id"]:item["status"] for item in commit["target_terminal_statuses"]}
    for target_record,attempt in zip(registry_targets,attempts,strict=True):
        target_id=target_record["target_id"];target=TARGETS[target_id];raw_name=f"raw-target-{target['ordinal']:02d}.bin";raw_hash=_bytes_hash(files[raw_name]) if raw_name in files else None
        if set(target_record)!={"target_id","instrument_id","ISIN","status","raw_sha256","content_type","identity_gate_passed","fields"}: raise ValueError("registry target fields differ")
        if target_record["instrument_id"]!=target["instrument_id"] or target_record["ISIN"]!=target["ISIN"] or target_record["raw_sha256"]!=raw_hash or target_record["status"]!=status_map[target_id]: raise ValueError("registry target relationship differs")
        if set(attempt)!={"target_id","attempted_once","started_at","completed_at","HTTP_status_class","wire_bytes","decoded_bytes","raw_sha256","terminal_status","failure_class"}: raise ValueError("attempt fields differ")
        if attempt["attempted_once"] is not True or attempt["raw_sha256"]!=raw_hash or attempt["terminal_status"]!=status_map[target_id] or attempt["wire_bytes"]!=(len(files[raw_name]) if raw_name in files else 0): raise ValueError("attempt relationship differs")
        for record in target_record["fields"]:
            if set(record)!={"field_name","state","normalized_string","raw_sha256","source_locator"} or record["raw_sha256"]!=raw_hash or record["field_name"] not in {"provider_and_identifier","return_type_and_distribution_reinvestment"}: raise ValueError("field record differs")
            if record["field_name"]=="provider_and_identifier" and record["normalized_string"]!=target["provider"]: raise ValueError("provider enum differs")
            if record["field_name"]=="return_type_and_distribution_reinvestment" and (not target["return_allowed"] or record["normalized_string"] not in RETURN_ENUM): raise ValueError("return enum differs")
    if any(gap.get("predecessor_state")!="unchanged" or gap.get("result_state")!="unchanged" for gap in gaps.get("gaps",[])): raise ValueError("predecessor state mutation detected")
    return {**commit,"package_hash":declared,"commit_file_sha256":_bytes_hash(files["COMMIT.json"])}

def build_public_receipt(files:Mapping[str,bytes])->dict[str,Any]:
    commit=validate_terminal_package(files)
    statuses={item["status"] for item in commit["target_terminal_statuses"]}
    counts={status:sum(item["status"]==status for item in commit["target_terminal_statuses"]) for status in sorted(statuses)}
    authority={key:False for key in ("run_execution","network_access","external_entitlement_read","economic_value_access","SP2b","PIT_use","feature_construction","calibration","selection","allocation","deployment","orders","trades")}
    return {"schema_version":"1.0","artifact":"strategic_policy_metadata_acquisition_v4_public_receipt","owner_profile_id":commit["owner_profile_id"],"run_id":commit["run_id"],"design_sha256":commit["design_sha256"],"implementation_review_sha256":commit["implementation_review_sha256"],"owner_design_acceptance_sha256":commit["owner_design_acceptance_sha256"],"owner_run_activation_sha256":commit["owner_run_activation_sha256"],"target_count":6,"attempted_count":6,"status_counts":counts,"private_commit_sha256":commit["commit_file_sha256"],"authority":authority}

def recovery_action(run_state:str,files:Mapping[str,bytes])->str:
    if run_state=="RUNNING":
        try: validate_terminal_package(files)
        except (ValueError,KeyError,TypeError,json.JSONDecodeError): return "CAS_FAILED_TERMINAL_NO_NETWORK"
        return "CAS_COMMITTED_RECONSTRUCT_RECEIPT_NO_NETWORK"
    if run_state=="COMMITTED": validate_terminal_package(files);return "RETURN_COMMIT_OR_RECEIPT_NO_NETWORK"
    if run_state=="FAILED_TERMINAL": return "RETURN_FAILURE_NO_NETWORK"
    if run_state=="AUTHORIZED_NOT_STARTED": return "REQUIRE_EXACT_RUN_ACTIVATION_BEFORE_LOCK_OR_NETWORK"
    raise ValueError("run state differs")

def _publish_package_for_synthetic_test(root:Path,files:Mapping[str,bytes])->Path:
    validate_terminal_package(files);root.mkdir(mode=0o700,parents=True,exist_ok=True);os.chmod(root,0o700)
    final=root/RUN_ID
    if final.exists(): raise FileExistsError("run package already exists")
    stage=root/f".{RUN_ID}.{secrets.token_hex(8)}"
    stage.mkdir(mode=0o700)
    try:
        for name,body in files.items():
            path=stage/name;fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"wb") as handle: handle.write(body);handle.flush();os.fsync(handle.fileno())
        directory_fd=os.open(stage,os.O_RDONLY);os.fsync(directory_fd);os.close(directory_fd)
        os.rename(stage,final);parent_fd=os.open(root,os.O_RDONLY);os.fsync(parent_fd);os.close(parent_fd)
    except BaseException:
        if stage.exists():
            for item in stage.iterdir(): item.unlink()
            stage.rmdir()
        raise
    return final
