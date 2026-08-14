import hashlib,re,zlib
from collections.abc import Iterable
from typing import Any
from bs4 import BeautifulSoup
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import DECODED_LIMIT,EXTRACTED_TEXT_LIMIT,RETURN_ENUM,TARGETS,WIRE_LIMIT
from app.fund_policy.strategic_metadata_acquisition_runtime_v6 import _REPEATED_NUMERIC,_pdf_nodes,_normalized
PARSER_VERSION="metadata-byte-parser:v8:presemantic-visibility:stream-iterator"
def _bh(v:bytes)->str:return hashlib.sha256(v).hexdigest()
def stream_and_process_v8(*,target_id:str,requested_URL:str,final_URL:str,status:int,content_type:str,content_encoding:str,chunks:Iterable[bytes])->dict[str,Any]:
 t=TARGETS[target_id]
 if requested_URL!=t["URL"] or final_URL!=requested_URL or status!=200:raise ValueError("transport identity differs")
 parts=[p.strip() for p in content_type.split(";")]
 if parts[0].casefold()!=t["content_type"]:raise ValueError("content type differs")
 if t["content_type"]=="text/html" and parts[1:] not in ([],["charset=utf-8"],["charset=UTF-8"]):raise ValueError("charset differs")
 if t["content_type"]=="application/pdf" and parts[1:]:raise ValueError("PDF parameters differ")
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
  decoded.extend(decoder.flush(DECODED_LIMIT+1-len(decoded)))
  if not decoder.eof or decoder.unused_data:raise ValueError("gzip incomplete or trailing")
 wb,db=bytes(wire),bytes(decoded);nodes=_html_nodes_v8(db) if t["content_type"]=="text/html" else _pdf_nodes(db)
 joined=" ".join(value for _,value in nodes);base={"target_id":target_id,"wire_sha256":_bh(wb),"decoded_sha256":_bh(db),"wire_count":len(wb),"decoded_count":len(db),"content_encoding":content_encoding,"parser_version":PARSER_VERSION}
 identity=_normalized(t["ISIN"]) in _normalized(joined) and _normalized(t["benchmark"]) in _normalized(joined)
 if not identity:return {**base,"status":"identity_missing","failure_class":"identity_missing","identity_gate_passed":False,"fields":[]}
 fields=[];providers=[(o,v) for o,v in nodes if v==t["provider"]]
 if providers:
  o,_=min(providers);fields.append(_field(t,"provider_and_identifier",t["provider"],o,base))
 if t["return_allowed"]:
  found={enum for _,value in nodes for enum in RETURN_ENUM if value==enum}
  if len(found)>1:return {**base,"status":"field_ambiguity","failure_class":"field_ambiguity","identity_gate_passed":True,"fields":[]}
  if found:
   value=next(iter(found));o=min(o for o,v in nodes if v==value);fields.append(_field(t,"return_type_and_distribution_reinvestment",value,o,base))
 return {**base,"status":"success","failure_class":None,"identity_gate_passed":True,"fields":fields}
def _field(t,field,value,ordinal,base):return {"field_name":field,"state":"SOURCE_BOUND_candidate","normalized_string":value,"wire_sha256":base["wire_sha256"],"decoded_sha256":base["decoded_sha256"],"parser_version":PARSER_VERSION,"source_locator":{"document_kind":"PDF_page" if t["content_type"]=="application/pdf" else "HTML_element","ordinal":ordinal,"label":"provider_identifier" if field=="provider_and_identifier" else "return_type"}}
def _html_nodes_v8(decoded:bytes):
 soup=BeautifulSoup(decoded.decode("utf-8",errors="strict"),"lxml")
 if soup.find("link",rel=lambda v:v and "stylesheet" in v):raise ValueError("external stylesheet prohibited")
 selectors=[]
 for style in soup.find_all("style"):
  css=re.sub(r"/\*.*?\*/","",style.get_text(" "),flags=re.S)
  for selector,body in re.findall(r"([^{}]+)\{([^{}]+)\}",css):
   compact=re.sub(r"\s+","",body).casefold()
   if "display:none" in compact or "visibility:hidden" in compact:selectors.extend(x.strip() for x in selector.split(","))
 for selector in selectors:
  for tag in soup.select(selector):tag.decompose()
 for tag in soup.find_all(["script","style","table","svg","canvas","iframe","template","noscript"]):tag.decompose()
 for tag in soup.find_all(True):
  style=re.sub(r"/\*.*?\*/","",str(tag.get("style", "")),flags=re.S);style=re.sub(r"\s+","",style).casefold();aria=str(tag.get("aria-hidden","")).strip().casefold()
  if tag.has_attr("hidden") or aria=="true" or "display:none" in style or "visibility:hidden" in style:tag.decompose()
 values=[];size=0
 for ordinal,item in enumerate(soup.stripped_strings,start=1):
  value=" ".join(str(item).split());size+=len(value.encode())
  if size>EXTRACTED_TEXT_LIMIT:raise ValueError("HTML text limit")
  if value and not _REPEATED_NUMERIC.search(value):values.append((ordinal,value))
 return values
