import gzip,json,multiprocessing
from pathlib import Path
import pytest
from app.fund_policy.strategic_metadata_acquisition_runtime_v6 import *
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import TARGETS,MetadataRunActivationClosed
def _html(tid,provider=None,css=""):
 t=TARGETS[tid];p=provider if provider is not None else t["provider"];return f"<html><head>{css}</head><body><div>{t['ISIN']}</div><div>{t['benchmark']}</div><div class='secret'>{p}</div></body></html>".encode()
def _run(tid,body,encoding="identity"):
 t=TARGETS[tid];wire=gzip.compress(body) if encoding=="gzip" else body
 return stream_and_process_v6(target_id=tid,requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type=t["content_type"],content_encoding=encoding,chunks=[wire])
def test_closed():
 with pytest.raises(MetadataRunActivationClosed):execute_authorized_metadata_run_v6()
def test_same_wire_stream_derives_decoded_hash_identity_and_fields():
 result=_run("global_equity",_html("global_equity"));assert result["status"]=="success" and result["fields"][0]["wire_sha256"]==result["wire_sha256"]
def test_CSS_hidden_and_external_stylesheet_cannot_promote():
 result=_run("global_equity",_html("global_equity",css="<style>.secret { display: none }</style>"));assert result["fields"]==[]
 body=_html("global_equity").replace(b"<head>",b"<head><link rel='stylesheet' href='x.css'>")
 with pytest.raises(ValueError,match="external stylesheet"):_run("global_equity",body)
def test_trailing_gzip_and_encoded_or_opaque_PDF_actions_fail():
 t=TARGETS["global_equity"];wire=gzip.compress(_html("global_equity"))+b"trailing"
 with pytest.raises(ValueError,match="trailing"):stream_and_process_v6(target_id="global_equity",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="text/html",content_encoding="gzip",chunks=[wire])
 p=TARGETS["cash_EUR_overnight"]
 for body in (b"%PDF /#4A#53",b"%PDF /ObjStm"):
  with pytest.raises(ValueError):stream_and_process_v6(target_id="cash_EUR_overnight",requested_URL=p["URL"],final_URL=p["URL"],status=200,content_type="application/pdf",content_encoding="identity",chunks=[body])
def test_impossible_state_generation_rejected(tmp_path:Path):
 store=StrictOneRunStateStore(tmp_path)
 with store.acquire():store._atomic_state_write({"owner_profile_id":"pilot_project_owner_personal_fund","run_id":"SP2a_metadata_acquisition_2026_08_09_run_1","state":"COMMITTED","generation":1})
 with store.acquire():
  with pytest.raises(ValueError,match="impossible"):store.read()
def _hold(root,ready,release):
 store=StrictOneRunStateStore(Path(root))
 with store.acquire():ready.set();release.wait(5)
def test_real_multiprocess_lock_contention(tmp_path:Path):
 ctx=multiprocessing.get_context("spawn");ready=ctx.Event();release=ctx.Event();proc=ctx.Process(target=_hold,args=(str(tmp_path),ready,release));proc.start();assert ready.wait(5)
 try:
  with pytest.raises(RuntimeError,match="already held"):
   with StrictOneRunStateStore(tmp_path).acquire():pass
 finally:release.set();proc.join(5)
 assert proc.exitcode==0
