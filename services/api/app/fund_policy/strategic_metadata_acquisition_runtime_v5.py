"""Additive byte-derived and durable-state remediation for metadata acquisition."""

from __future__ import annotations

import fcntl
import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Mapping

import pdfplumber
from bs4 import BeautifulSoup

from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import (
    DECODED_LIMIT, EXTRACTED_TEXT_LIMIT, MetadataRunActivationClosed, OWNER_ACCEPTANCE_PATH,
    OWNER_ACCEPTANCE_SHA256, RETURN_ENUM, RUN_ID, TARGETS, WIRE_LIMIT,
    _validate_construction_authority,
)

REPO_ROOT=Path(__file__).resolve().parents[4]
PREDECESSOR_REVIEW_PATH=REPO_ROOT/"docs/fund/strategic-policy-metadata-acquisition-v4-implementation-independent-review-2026-08-09.json"
PREDECESSOR_REVIEW_SHA256="5a626e66f60b78bc60c33b7ce87dceaac9af747136e52e28cffdcff7ad03f91c"
RUN_ACTIVATION_SHA256: str|None=None
PARSER_VERSION="metadata-byte-parser:v5:bs4-lxml:pdfplumber"
FAILURE_CLASSES={"transport","TLS","HTTP","redirect","wire_oversize","decoded_oversize","encoding","content_type","parser_bound","identity_missing","identity_conflict","incidental_value","field_ambiguity","durability","concurrency","unexpected"}
STATES=("AUTHORIZED_NOT_STARTED","RUNNING","COMMITTED","FAILED_TERMINAL")
_ACTIVE_PDF=re.compile(rb"(?is)/(?:java\s*script|js|open\s*action|aa|launch|rich\s*media)\b")
_ENCRYPTED_PDF=re.compile(rb"(?is)/encrypt\b")
_REPEATED_NUMERIC=re.compile(r"(?:[-+]?\d[\d.,%]*\s+){3,}")

def _bh(value:bytes)->str:return hashlib.sha256(value).hexdigest()
def _cb(value:Any)->bytes:return json.dumps(value,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
def _fh(path:Path)->str:return _bh(path.read_bytes())

def execute_authorized_metadata_run_v5()->None:
    _validate_construction_authority()
    if _fh(PREDECESSOR_REVIEW_PATH)!=PREDECESSOR_REVIEW_SHA256:raise ValueError("metadata implementation review changed")
    if RUN_ACTIVATION_SHA256 is None:raise MetadataRunActivationClosed("metadata v5 run, package, and network access remains closed")
    raise MetadataRunActivationClosed("metadata v5 exact activation validator is not implemented")

def _parse_content_type(value:str,expected:str)->None:
    parts=[part.strip() for part in value.split(";")]
    if parts[0].casefold()!=expected:raise ValueError("content type differs")
    params={}
    for part in parts[1:]:
        if not part:continue
        if "=" not in part:raise ValueError("content type parameter malformed")
        key,item=part.split("=",1);params[key.strip().casefold()]=item.strip().strip('"').casefold()
    if expected=="text/html" and params not in ({},{"charset":"utf-8"}):raise ValueError("HTML charset differs")
    if expected=="application/pdf" and params:raise ValueError("PDF content type parameters prohibited")

def stream_decode_chunks(*,target_id:str,requested_URL:str,final_URL:str,status:int,content_type:str,content_encoding:str,chunks:Iterable[bytes])->dict[str,Any]:
    target=TARGETS[target_id]
    if requested_URL!=target["URL"] or final_URL!=requested_URL:raise ValueError("URL or redirect differs")
    if status!=200:raise ValueError("HTTP status differs")
    _parse_content_type(content_type,target["content_type"])
    if content_encoding not in {"identity","gzip"}:raise ValueError("content encoding differs")
    wire=bytearray();decoded=bytearray();decompressor=zlib.decompressobj(16+zlib.MAX_WBITS) if content_encoding=="gzip" else None
    for chunk in chunks:
        if not isinstance(chunk,bytes) or len(chunk)>65536:raise ValueError("transport chunk differs")
        wire.extend(chunk)
        if len(wire)>WIRE_LIMIT:raise ValueError("wire body exceeds limit")
        try:piece=decompressor.decompress(chunk,DECODED_LIMIT+1-len(decoded)) if decompressor else chunk
        except zlib.error as exc:raise ValueError("gzip decoding failed") from exc
        decoded.extend(piece)
        if len(decoded)>DECODED_LIMIT or (decompressor and decompressor.unconsumed_tail):raise ValueError("decoded body exceeds limit")
    if decompressor:
        try:decoded.extend(decompressor.flush(DECODED_LIMIT+1-len(decoded)))
        except zlib.error as exc:raise ValueError("gzip decoding failed") from exc
        if not decompressor.eof:raise ValueError("gzip stream incomplete")
    if len(decoded)>DECODED_LIMIT:raise ValueError("decoded body exceeds limit")
    return {"wire_bytes":bytes(wire),"decoded_bytes":bytes(decoded),"wire_count":len(wire),"decoded_count":len(decoded),"wire_sha256":_bh(bytes(wire)),"decoded_sha256":_bh(bytes(decoded)),"content_type":target["content_type"],"content_encoding":content_encoding}

def _normalized(value:str)->str:return re.sub(r"[^a-z0-9]+","",value.casefold())

def _HTML_visible_text(decoded:bytes)->list[tuple[int,str]]:
    text=decoded.decode("utf-8",errors="strict");soup=BeautifulSoup(text,"lxml")
    for tag in soup.find_all(["script","style","table","svg","canvas","iframe","template","noscript"]):tag.decompose()
    for tag in soup.find_all(True):
        style=str(tag.get("style","")).replace(" ","").casefold()
        if tag.has_attr("hidden") or tag.get("aria-hidden")=="true" or "display:none" in style or "visibility:hidden" in style:tag.decompose()
    values=[]
    for ordinal,item in enumerate(soup.stripped_strings,start=1):
        value=" ".join(str(item).split())
        if value and not _REPEATED_NUMERIC.search(value):values.append((ordinal,value))
        if sum(len(text.encode("utf-8")) for _,text in values)>EXTRACTED_TEXT_LIMIT:raise ValueError("extracted HTML text exceeds limit")
    return values

def _PDF_visible_text(decoded:bytes)->list[tuple[int,str]]:
    if _ENCRYPTED_PDF.search(decoded) or _ACTIVE_PDF.search(decoded):raise ValueError("PDF encryption or active content prohibited")
    values=[]
    try:
        with pdfplumber.open(io.BytesIO(decoded)) as document:
            if len(document.pages)>500:raise ValueError("PDF page count exceeds limit")
            for page_number,page in enumerate(document.pages,start=1):
                if page.find_tables():continue
                text=page.extract_text(x_tolerance=2,y_tolerance=2) or ""
                for line in text.splitlines():
                    value=" ".join(line.split())
                    if value and not _REPEATED_NUMERIC.search(value):values.append((page_number,value))
    except ValueError:raise
    except Exception as exc:raise ValueError("PDF parsing failed") from exc
    if sum(len(text.encode("utf-8")) for _,text in values)>EXTRACTED_TEXT_LIMIT:raise ValueError("extracted PDF text exceeds limit")
    return values

def process_archived_response(target_id:str,transport:Mapping[str,Any])->dict[str,Any]:
    expected={"wire_bytes","decoded_bytes","wire_count","decoded_count","wire_sha256","decoded_sha256","content_type","content_encoding"}
    if set(transport)!=expected or transport["wire_sha256"]!=_bh(transport["wire_bytes"]) or transport["decoded_sha256"]!=_bh(transport["decoded_bytes"]):raise ValueError("transport archive relationship differs")
    if transport["wire_count"]!=len(transport["wire_bytes"]) or transport["decoded_count"]!=len(transport["decoded_bytes"]):raise ValueError("transport byte counts differ")
    target=TARGETS[target_id];nodes=_HTML_visible_text(transport["decoded_bytes"]) if target["content_type"]=="text/html" else _PDF_visible_text(transport["decoded_bytes"])
    joined=" ".join(text for _,text in nodes)
    identity=_normalized(target["ISIN"]) in _normalized(joined) and _normalized(target["benchmark"]) in _normalized(joined)
    if not identity:return {"target_id":target_id,"status":"identity_missing","failure_class":"identity_missing","identity_gate_passed":False,"wire_sha256":transport["wire_sha256"],"decoded_sha256":transport["decoded_sha256"],"wire_count":transport["wire_count"],"decoded_count":transport["decoded_count"],"fields":[]}
    fields=[];provider_hits=[(ordinal,text) for ordinal,text in nodes if text==target["provider"]]
    if provider_hits:
        ordinal,_=min(provider_hits);fields.append({"field_name":"provider_and_identifier","state":"SOURCE_BOUND_candidate","normalized_string":target["provider"],"wire_sha256":transport["wire_sha256"],"decoded_sha256":transport["decoded_sha256"],"parser_version":PARSER_VERSION,"source_locator":{"document_kind":"PDF_page" if target["content_type"]=="application/pdf" else "HTML_element","ordinal":ordinal,"label":"provider_identifier"}})
    if target["return_allowed"]:
        found={item for _,text in nodes for item in RETURN_ENUM if text==item}
        if len(found)==1:
            value=next(iter(found));ordinal=min(ordinal for ordinal,text in nodes if text==value);fields.append({"field_name":"return_type_and_distribution_reinvestment","state":"SOURCE_BOUND_candidate","normalized_string":value,"wire_sha256":transport["wire_sha256"],"decoded_sha256":transport["decoded_sha256"],"parser_version":PARSER_VERSION,"source_locator":{"document_kind":"PDF_page" if target["content_type"]=="application/pdf" else "HTML_element","ordinal":ordinal,"label":"return_type"}})
        elif len(found)>1:return {"target_id":target_id,"status":"field_ambiguity","failure_class":"field_ambiguity","identity_gate_passed":True,"wire_sha256":transport["wire_sha256"],"decoded_sha256":transport["decoded_sha256"],"wire_count":transport["wire_count"],"decoded_count":transport["decoded_count"],"fields":[]}
    return {"target_id":target_id,"status":"success","failure_class":None,"identity_gate_passed":True,"wire_sha256":transport["wire_sha256"],"decoded_sha256":transport["decoded_sha256"],"wire_count":transport["wire_count"],"decoded_count":transport["decoded_count"],"fields":fields}

class OneRunStateStore:
    def __init__(self,root:Path):self.root=root;self.lock_path=root/f"{RUN_ID}.lock";self.state_path=root/f"{RUN_ID}.state.json";self._lock_fd=None
    @contextmanager
    def acquire(self):
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True);os.chmod(self.root,0o700);fd=os.open(self.lock_path,os.O_RDWR|os.O_CREAT,0o600)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:raise RuntimeError("metadata run lock is already held") from exc
            self._lock_fd=fd;yield self
        finally:
            self._lock_fd=None;fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def _require_lock(self):
        if self._lock_fd is None:raise RuntimeError("metadata run lock is not held")
    def read(self)->dict[str,Any]:
        self._require_lock()
        if not self.state_path.exists():return {"owner_profile_id":"pilot_project_owner_personal_fund","run_id":RUN_ID,"state":"AUTHORIZED_NOT_STARTED","generation":0}
        payload=json.loads(self.state_path.read_text())
        if set(payload)!={"owner_profile_id","run_id","state","generation"} or payload["owner_profile_id"]!="pilot_project_owner_personal_fund" or payload["run_id"]!=RUN_ID or payload["state"] not in STATES or not isinstance(payload["generation"],int):raise ValueError("run state file differs")
        return payload
    def cas(self,expected:str,new:str)->dict[str,Any]:
        self._require_lock();current=self.read();allowed={"AUTHORIZED_NOT_STARTED":{"RUNNING"},"RUNNING":{"COMMITTED","FAILED_TERMINAL"},"COMMITTED":set(),"FAILED_TERMINAL":set()}
        if current["state"]!=expected or new not in allowed[expected]:raise ValueError("run state CAS rejected")
        updated={**current,"state":new,"generation":current["generation"]+1};self._atomic_state_write(updated);return updated
    def _atomic_state_write(self,payload:Mapping[str,Any]):
        fd,temp=tempfile.mkstemp(prefix=f".{RUN_ID}.",dir=self.root);os.fchmod(fd,0o600)
        try:
            with os.fdopen(fd,"wb") as handle:handle.write(_cb(payload));handle.flush();os.fsync(handle.fileno())
            os.replace(temp,self.state_path);parent=os.open(self.root,os.O_RDONLY);os.fsync(parent);os.close(parent)
        except BaseException:
            try:os.unlink(temp)
            except FileNotFoundError:pass
            raise

def validate_synthetic_untrusted_package_marker(payload:Mapping[str,Any])->None:
    if payload!={"artifact":"synthetic_metadata_package_untrusted","production_authoritative":False,"run_activation_bound":False}:raise ValueError("synthetic package marker differs")

def validate_production_package_v5(_:Mapping[str,bytes])->None:
    if RUN_ACTIVATION_SHA256 is None:raise MetadataRunActivationClosed("production package authentication remains closed")
    raise MetadataRunActivationClosed("production activation validator not implemented")
