import pytest
from app.fund_policy.strategic_metadata_acquisition_runtime_v8 import *
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import TARGETS
def _run(tid,body):
 t=TARGETS[tid];return stream_and_process_v8(target_id=tid,requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="text/html",content_encoding="identity",chunks=[body])
def _body(tid,inner,style=""):
 t=TARGETS[tid];return f"<html><head>{style}</head><body>{inner.format(isin=t['ISIN'],benchmark=t['benchmark'],provider=t['provider'])}</body></html>".encode()
def test_hidden_identity_cannot_pass():
 body=_body("global_equity","<div class='hide'>{isin} {benchmark}</div><div>{provider}</div>","<style>.hide { display : none }</style>")
 assert _run("global_equity",body)["status"]=="identity_missing"
def test_hidden_return_does_not_create_ambiguity():
 inner="<div>{isin} {benchmark} {provider}</div><div>total_return</div><div style='display /*x*/ : none'>price_return</div>"
 result=_run("broad_commodities",_body("broad_commodities",inner));assert result["status"]=="success" and any(f["normalized_string"]=="total_return" for f in result["fields"])
def test_padded_mixed_aria_hidden_provider_not_promoted():
 inner="<div>{isin} {benchmark}</div><div aria-hidden='  TrUe  '>{provider}</div>";assert _run("global_equity",_body("global_equity",inner))["fields"]==[]
def test_invalid_first_chunk_short_circuits_iterator():
 t=TARGETS["global_equity"];consumed=[]
 def chunks():
  yield b"x"*65537;consumed.append(True);yield b"later"
 with pytest.raises(ValueError,match="chunk"):stream_and_process_v8(target_id="global_equity",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="text/html",content_encoding="identity",chunks=chunks())
 assert consumed==[]
