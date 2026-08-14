import gzip,json,multiprocessing,os
from pathlib import Path
import pytest
from app.fund_policy.strategic_metadata_acquisition_runtime_v5 import *

def _html(target_id,extra=""):
 t=TARGETS[target_id];return f"<html><body><div>{t['ISIN']}</div><div>{t['benchmark']}</div><div>{t['provider']}</div>{extra}</body></html>".encode()
def _transport(target_id,body=None,encoding="identity",content_type=None,chunks=None):
 t=TARGETS[target_id];body=body if body is not None else _html(target_id);wire=gzip.compress(body) if encoding=="gzip" else body
 return stream_decode_chunks(target_id=target_id,requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type=content_type or t["content_type"],content_encoding=encoding,chunks=chunks or [wire[i:i+65536] for i in range(0,len(wire),65536)])
def test_public_entrypoint_and_production_package_remain_closed():
 with pytest.raises(MetadataRunActivationClosed):execute_authorized_metadata_run_v5()
 with pytest.raises(MetadataRunActivationClosed):validate_production_package_v5({})
def test_streaming_counts_hashes_and_gzip_divergence():
 body=_html("global_equity");record=_transport("global_equity",body,encoding="gzip")
 assert record["decoded_bytes"]==body and record["wire_count"]!=record["decoded_count"]
 assert record["wire_sha256"]!=record["decoded_sha256"]
def test_chunk_charset_gzip_and_content_type_attacks_fail():
 t=TARGETS["global_equity"];args={"target_id":"global_equity","requested_URL":t["URL"],"final_URL":t["URL"],"status":200,"content_type":"text/html","content_encoding":"identity"}
 with pytest.raises(ValueError,match="chunk"):stream_decode_chunks(**args,chunks=[b"x"*65537])
 with pytest.raises(ValueError,match="charset"):stream_decode_chunks(**{**args,"content_type":"text/html; charset=iso-8859-1"},chunks=[b"ok"])
 with pytest.raises(ValueError,match="incomplete"):stream_decode_chunks(**{**args,"content_encoding":"gzip"},chunks=[gzip.compress(b"ok")[:-2]])
 with pytest.raises(ValueError):stream_decode_chunks(**{**args,"content_type":"text/html; boundary=x"},chunks=[b"ok"])
def test_parser_is_derived_from_same_archived_bytes_and_identity():
 record=_transport("global_equity");result=process_archived_response("global_equity",record)
 assert result["status"]=="success" and result["fields"][0]["wire_sha256"]==record["wire_sha256"]
 forged=dict(record);forged["wire_sha256"]="0"*64
 with pytest.raises(ValueError):process_archived_response("global_equity",forged)
 other=_transport("global_equity",b"<html><body>unrelated</body></html>")
 assert process_archived_response("global_equity",other)["status"]=="identity_missing"
def test_hidden_table_script_and_repeated_numeric_content_cannot_promote():
 t=TARGETS["global_equity"]
 body=f"<html><body><div>{t['ISIN']} {t['benchmark']}</div><table><tr><td>{t['provider']}</td></tr></table><script>{t['provider']}</script><div hidden>{t['provider']}</div><div>NAV: 1 2 3 4</div></body></html>".encode()
 result=process_archived_response("global_equity",_transport("global_equity",body))
 assert result["fields"]==[]
def test_return_ambiguity_abstains_and_benchmark_never_promotes():
 extra="<div>total_return</div><div>price_return</div>";result=process_archived_response("broad_commodities",_transport("broad_commodities",_html("broad_commodities",extra)))
 assert result["status"]=="field_ambiguity" and result["fields"]==[]
def test_PDF_active_encrypted_and_malformed_documents_fail():
 t=TARGETS["cash_EUR_overnight"]
 for body in (b"%PDF /Java Script",b"%PDF /Encrypt",b"not a pdf"):
  record=stream_decode_chunks(target_id="cash_EUR_overnight",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="application/pdf",content_encoding="identity",chunks=[body])
  with pytest.raises(ValueError):process_archived_response("cash_EUR_overnight",record)
def test_durable_forward_only_CAS_and_state_mutation(tmp_path:Path):
 store=OneRunStateStore(tmp_path)
 with store.acquire():
  assert store.read()["state"]=="AUTHORIZED_NOT_STARTED";store.cas("AUTHORIZED_NOT_STARTED","RUNNING");store.cas("RUNNING","COMMITTED")
  with pytest.raises(ValueError):store.cas("COMMITTED","RUNNING")
 assert oct(store.state_path.stat().st_mode&0o777)=="0o600"
 store.state_path.write_text('{"bad":true}')
 with store.acquire():
  with pytest.raises(ValueError):store.read()
def test_nonblocking_lock_contention(tmp_path:Path):
 first=OneRunStateStore(tmp_path);second=OneRunStateStore(tmp_path)
 with first.acquire():
  with pytest.raises(RuntimeError,match="already held"):
   with second.acquire():pass
def test_synthetic_marker_cannot_claim_production():
 validate_synthetic_untrusted_package_marker({"artifact":"synthetic_metadata_package_untrusted","production_authoritative":False,"run_activation_bound":False})
 with pytest.raises(ValueError):validate_synthetic_untrusted_package_marker({"artifact":"synthetic_metadata_package_untrusted","production_authoritative":True,"run_activation_bound":False})
