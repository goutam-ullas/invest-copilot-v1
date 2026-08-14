import gzip,re
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from bs4 import BeautifulSoup
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import TARGETS
from app.fund_policy.strategic_metadata_acquisition_runtime_v6 import StrictOneRunStateStore,stream_and_process_v6

def _robust_visible_strings(decoded:bytes)->set[str]:
 text=decoded.decode("utf-8",errors="strict");soup=BeautifulSoup(text,"lxml");selectors=[]
 for style in soup.find_all("style"):
  css=re.sub(r"/\*.*?\*/","",style.get_text(" "),flags=re.S)
  for selector,body in re.findall(r"([^{}]+)\{([^{}]+)\}",css):
   compact=re.sub(r"\s+","",body).casefold()
   if "display:none" in compact or "visibility:hidden" in compact:selectors.extend(item.strip() for item in selector.split(","))
 for selector in selectors:
  try:
   for tag in soup.select(selector):tag.decompose()
  except Exception as exc:raise ValueError("CSS selector unsupported") from exc
 for tag in soup.find_all(["script","style","table","svg","canvas","iframe","template","noscript"]):tag.decompose()
 for tag in soup.find_all(True):
  style=re.sub(r"\s+","",str(tag.get("style","")).casefold())
  aria=str(tag.get("aria-hidden","")).casefold()
  if tag.has_attr("hidden") or aria=="true" or "display:none" in style or "visibility:hidden" in style:tag.decompose()
 return {" ".join(str(item).split()) for item in soup.stripped_strings}

def stream_and_process_v7(*,target_id:str,requested_URL:str,final_URL:str,status:int,content_type:str,content_encoding:str,chunks:Iterable[bytes])->dict[str,Any]:
 materialized=tuple(chunks);result=stream_and_process_v6(target_id=target_id,requested_URL=requested_URL,final_URL=final_URL,status=status,content_type=content_type,content_encoding=content_encoding,chunks=materialized)
 if TARGETS[target_id]["content_type"]!="text/html":return result
 wire=b"".join(materialized);decoded=gzip.decompress(wire) if content_encoding=="gzip" else wire;visible=_robust_visible_strings(decoded)
 fields=[field for field in result["fields"] if field["normalized_string"] in visible]
 if fields!=result["fields"]:return {**result,"status":"success","failure_class":None,"fields":fields}
 return result

class ExactOneRunStateStore(StrictOneRunStateStore):
 def read(self):
  payload=super().read()
  if type(payload["generation"]) is not int:raise ValueError("run generation must be exact integer")
  return payload
