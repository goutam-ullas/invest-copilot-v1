"""Offline metadata remediation for byte conjunction and parser/state evasions."""

from __future__ import annotations

import hashlib,io,json,re,zlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any
import pdfplumber
from bs4 import BeautifulSoup
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import DECODED_LIMIT,EXTRACTED_TEXT_LIMIT,MetadataRunActivationClosed,RETURN_ENUM,TARGETS,WIRE_LIMIT
from app.fund_policy.strategic_metadata_acquisition_runtime_v5 import OneRunStateStore,_ACTIVE_PDF,_ENCRYPTED_PDF,_REPEATED_NUMERIC,_normalized

PARSER_VERSION="metadata-byte-parser:v6:css-hidden:strict-gzip:opaque-pdf-reject"
def execute_authorized_metadata_run_v6()->None:raise MetadataRunActivationClosed("metadata v6 remains an offline-only foundation")
def _bh(v:bytes)->str:return hashlib.sha256(v).hexdigest()
def _decode_pdf_name_escapes(value:bytes)->bytes:
    return re.sub(rb"#([0-9A-Fa-f]{2})",lambda m:bytes([int(m.group(1),16)]),value)

def stream_and_process_v6(*,target_id:str,requested_URL:str,final_URL:str,status:int,content_type:str,content_encoding:str,chunks:Iterable[bytes])->dict[str,Any]:
    target=TARGETS[target_id]
    if requested_URL!=target["URL"] or final_URL!=requested_URL or status!=200:raise ValueError("transport identity differs")
    parts=[part.strip() for part in content_type.split(";")];expected=target["content_type"]
    if parts[0].casefold()!=expected:raise ValueError("content type differs")
    params=parts[1:]
    if expected=="text/html" and params not in ([],["charset=utf-8"],["charset=UTF-8"]):raise ValueError("HTML charset differs")
    if expected=="application/pdf" and params:raise ValueError("PDF parameters differ")
    if content_encoding not in {"identity","gzip"}:raise ValueError("encoding differs")
    wire=bytearray();decoded=bytearray();decoder=zlib.decompressobj(16+zlib.MAX_WBITS) if content_encoding=="gzip" else None
    for chunk in chunks:
        if not isinstance(chunk,bytes) or len(chunk)>65536:raise ValueError("chunk differs")
        wire.extend(chunk)
        if len(wire)>WIRE_LIMIT:raise ValueError("wire limit")
        try:piece=decoder.decompress(chunk,DECODED_LIMIT+1-len(decoded)) if decoder else chunk
        except zlib.error as exc:raise ValueError("gzip invalid") from exc
        decoded.extend(piece)
        if len(decoded)>DECODED_LIMIT or (decoder and decoder.unconsumed_tail):raise ValueError("decoded limit")
    if decoder:
        try:decoded.extend(decoder.flush(DECODED_LIMIT+1-len(decoded)))
        except zlib.error as exc:raise ValueError("gzip invalid") from exc
        if not decoder.eof or decoder.unused_data:raise ValueError("gzip incomplete or trailing data")
    wire_b=bytes(wire);decoded_b=bytes(decoded);nodes=_html_nodes(decoded_b) if expected=="text/html" else _pdf_nodes(decoded_b)
    joined=" ".join(text for _,text in nodes);identity=_normalized(target["ISIN"]) in _normalized(joined) and _normalized(target["benchmark"]) in _normalized(joined)
    base={"target_id":target_id,"wire_sha256":_bh(wire_b),"decoded_sha256":_bh(decoded_b),"wire_count":len(wire_b),"decoded_count":len(decoded_b),"content_encoding":content_encoding,"parser_version":PARSER_VERSION}
    if not identity:return {**base,"status":"identity_missing","failure_class":"identity_missing","identity_gate_passed":False,"fields":[]}
    fields=[];provider=[(o,t) for o,t in nodes if t==target["provider"]]
    if provider:
        o,_=min(provider);fields.append(_field(target,"provider_and_identifier",target["provider"],o,base,expected))
    if target["return_allowed"]:
        found={item for _,text_value in nodes for item in RETURN_ENUM if text_value==item}
        if len(found)>1:return {**base,"status":"field_ambiguity","failure_class":"field_ambiguity","identity_gate_passed":True,"fields":[]}
        if found:
            value=next(iter(found));o=min(o for o,t in nodes if t==value);fields.append(_field(target,"return_type_and_distribution_reinvestment",value,o,base,expected))
    return {**base,"status":"success","failure_class":None,"identity_gate_passed":True,"fields":fields}

def _field(target,field,value,ordinal,base,content_type):
    return {"field_name":field,"state":"SOURCE_BOUND_candidate","normalized_string":value,"wire_sha256":base["wire_sha256"],"decoded_sha256":base["decoded_sha256"],"parser_version":PARSER_VERSION,"source_locator":{"document_kind":"PDF_page" if content_type=="application/pdf" else "HTML_element","ordinal":ordinal,"label":"provider_identifier" if field=="provider_and_identifier" else "return_type"}}

def _html_nodes(decoded:bytes):
    text=decoded.decode("utf-8",errors="strict");soup=BeautifulSoup(text,"lxml")
    if soup.find("link",rel=lambda value:value and "stylesheet" in value):raise ValueError("external stylesheet prohibited")
    selectors=[]
    for style in soup.find_all("style"):
        css=style.get_text(" ")
        for selector,body in re.findall(r"([^{}]+)\{([^{}]+)\}",css):
            compact=body.replace(" ","").casefold()
            if "display:none" in compact or "visibility:hidden" in compact:selectors.extend(item.strip() for item in selector.split(","))
    for selector in selectors:
        try:
            for tag in soup.select(selector):tag.decompose()
        except Exception as exc:raise ValueError("CSS selector unsupported") from exc
    for tag in soup.find_all(["script","style","table","svg","canvas","iframe","template","noscript"]):tag.decompose()
    for tag in soup.find_all(True):
        style=str(tag.get("style","")).replace(" ","").casefold()
        if tag.has_attr("hidden") or tag.get("aria-hidden")=="true" or "display:none" in style or "visibility:hidden" in style:tag.decompose()
    values=[];size=0
    for ordinal,item in enumerate(soup.stripped_strings,start=1):
        value=" ".join(str(item).split());size+=len(value.encode())
        if size>EXTRACTED_TEXT_LIMIT:raise ValueError("HTML text limit")
        if value and not _REPEATED_NUMERIC.search(value):values.append((ordinal,value))
    return values

def _pdf_nodes(decoded:bytes):
    normalized=_decode_pdf_name_escapes(decoded)
    if _ENCRYPTED_PDF.search(normalized) or _ACTIVE_PDF.search(normalized) or re.search(rb"(?is)/objstm\b",normalized):raise ValueError("PDF unsafe or opaque content")
    values=[]
    try:
        with pdfplumber.open(io.BytesIO(decoded)) as document:
            if len(document.pages)>500:raise ValueError("PDF page limit")
            for page_no,page in enumerate(document.pages,start=1):
                if page.find_tables():continue
                for line in (page.extract_text() or "").splitlines():
                    value=" ".join(line.split())
                    if value and not _REPEATED_NUMERIC.search(value):values.append((page_no,value))
    except ValueError:raise
    except Exception as exc:raise ValueError("PDF parsing failed") from exc
    if sum(len(v.encode()) for _,v in values)>EXTRACTED_TEXT_LIMIT:raise ValueError("PDF text limit")
    return values

class StrictOneRunStateStore(OneRunStateStore):
    def read(self):
        payload=super().read();expected_generation={"AUTHORIZED_NOT_STARTED":0,"RUNNING":1,"COMMITTED":2,"FAILED_TERMINAL":2}
        if payload["generation"]!=expected_generation[payload["state"]]:raise ValueError("run state and generation impossible")
        return payload
