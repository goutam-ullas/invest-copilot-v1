import copy,gzip,inspect,json,os
from pathlib import Path
import pytest
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import (
    DECODED_LIMIT, EXPECTED_TARGET_ORDER, MetadataRunActivationClosed, TARGETS,
    _bytes_hash, _canonical_bytes, _publish_package_for_synthetic_test,
    build_synthetic_terminal_package, execute_authorized_metadata_run,
    extract_canonical_fields, identity_gate, recovery_action, build_public_receipt,
    validate_terminal_package, validate_transport_payload,
)

H="1"*64
def _node(text,label="provider_identifier",kind="text",**kw): return {"document_kind":kw.get("document_kind","HTML_element"),"ordinal":kw.get("ordinal",1),"label":label,"text":text,"structural_kind":kind}
def _results():
 out=[]
 for target_id,target in TARGETS.items():
  raw=f"synthetic-{target_id}".encode();rh=_bytes_hash(raw);fields=extract_canonical_fields(target_id,[_node(target["provider"])],raw_sha256=rh)
  out.append({"target_id":target_id,"status":"success","failure_class":None,"raw_body":raw,"content_type":target["content_type"],"identity_gate_passed":True,"fields":fields,"started_at":"synthetic-start","completed_at":"synthetic-end"})
 return out
def _package(results=None): return build_synthetic_terminal_package(design_sha256=H,implementation_sha256="2"*64,implementation_review_sha256="3"*64,owner_design_acceptance_sha256="4"*64,owner_run_activation_sha256="5"*64,target_results=results or _results())

def test_public_entrypoint_is_argument_free_and_closed(monkeypatch):
 assert tuple(inspect.signature(execute_authorized_metadata_run).parameters)==()
 monkeypatch.setattr(os,"open",lambda *a,**k:pytest.fail("filesystem touched"))
 with pytest.raises(MetadataRunActivationClosed,match="remains closed"):execute_authorized_metadata_run()
def test_transport_exact_URL_redirect_MIME_encoding_and_active_PDF_controls():
 t=TARGETS["global_equity"];body=b"<html>ok</html>"
 assert validate_transport_payload(target_id="global_equity",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="text/html; charset=UTF-8",content_encoding="gzip",wire_body=gzip.compress(body))==body
 for changes in ({"final_URL":t["URL"]+"?x=1"},{"status":302},{"content_type":"application/json"},{"content_encoding":"br"}):
  args={"target_id":"global_equity","requested_URL":t["URL"],"final_URL":t["URL"],"status":200,"content_type":"text/html","content_encoding":"identity","wire_body":body};args.update(changes)
  with pytest.raises(ValueError):validate_transport_payload(**args)
 p=TARGETS["cash_EUR_overnight"]
 with pytest.raises(ValueError):validate_transport_payload(target_id="cash_EUR_overnight",requested_URL=p["URL"],final_URL=p["URL"],status=200,content_type="application/pdf",content_encoding="identity",wire_body=b"%PDF /JavaScript")
def test_wire_decoded_gzip_and_UTF8_bounds_fail_closed():
 t=TARGETS["global_equity"]
 base={"target_id":"global_equity","requested_URL":t["URL"],"final_URL":t["URL"],"status":200,"content_type":"text/html","content_encoding":"identity"}
 with pytest.raises(ValueError,match="wire body exceeds"):validate_transport_payload(**base,wire_body=b"x"*25_000_001)
 with pytest.raises(ValueError,match="decoded body exceeds"):validate_transport_payload(**{**base,"content_encoding":"gzip"},wire_body=gzip.compress(b"x"*(DECODED_LIMIT+1)))
 with pytest.raises(UnicodeDecodeError):validate_transport_payload(**base,wire_body=b"\xff")
def test_identity_requires_ISIN_and_benchmark_conjunction():
 t=TARGETS["physical_gold"]
 assert identity_gate("physical_gold",f"{t['ISIN']} {t['benchmark']}")
 assert not identity_gate("physical_gold",t["ISIN"])
def test_only_canonical_provider_and_allowed_return_values_emit():
 t=TARGETS["cash_EUR_overnight"];nodes=[_node(t["provider"]),_node("total_return",label="return_type"),_node(t["benchmark"],label="benchmark")]
 fields=extract_canonical_fields("cash_EUR_overnight",nodes,raw_sha256=H)
 assert {x["field_name"] for x in fields}=={"provider_and_identifier","return_type_and_distribution_reinvestment"}
 assert "exact_product_benchmark_name_and_version_chain" not in {x["field_name"] for x in fields}
def test_incidental_values_in_all_structures_emit_no_value():
 values=[]
 for kind in ("text","table","chart","script","json_array","repeated_numeric_row"):
  values+=extract_canonical_fields("global_equity",[_node("NAV: 123.45",kind=kind)],raw_sha256=H)
 assert values==[]
 assert "123.45" not in json.dumps(values)
def test_dynamic_node_keys_locator_and_free_form_values_fail_or_emit_nothing():
 n=_node("anything");n["price"]=1
 with pytest.raises(ValueError):extract_canonical_fields("global_equity",[n],raw_sha256=H)
 assert extract_canonical_fields("global_equity",[_node("free form")],raw_sha256=H)==[]
 n=_node(TARGETS["global_equity"]["provider"],ordinal=0)
 with pytest.raises(ValueError):extract_canonical_fields("global_equity",[n],raw_sha256=H)
def test_non_cash_non_commodity_return_never_promotes():
 assert extract_canonical_fields("global_equity",[_node("total_return",label="return_type")],raw_sha256=H)==[]
def test_commit_binds_all_files_owner_acceptances_and_target_order():
 files=_package();commit=validate_terminal_package(files)
 assert commit["owner_design_acceptance_sha256"]=="4"*64 and commit["owner_run_activation_sha256"]=="5"*64
 assert tuple(item["target_id"] for item in commit["target_terminal_statuses"])==EXPECTED_TARGET_ORDER
def test_commit_missing_extra_mutated_and_owner_hash_substitution_fail():
 files=_package();bad=dict(files);bad.pop("candidate-registry.json")
 with pytest.raises(ValueError):validate_terminal_package(bad)
 bad=dict(files);bad["extra.json"]=b"{}"
 with pytest.raises(ValueError):validate_terminal_package(bad)
 bad=dict(files);commit=json.loads(bad["COMMIT.json"]);commit["owner_run_activation_sha256"]="0"*64;bad["COMMIT.json"]=_canonical_bytes(commit)
 with pytest.raises(ValueError):validate_terminal_package(bad)
def test_gap_package_tracks_absent_raw_and_preserves_states():
 results=_results();results[0]={**results[0],"status":"identity_missing","failure_class":"identity_missing","raw_body":None,"identity_gate_passed":False,"fields":[]}
 files=_package(results);commit=validate_terminal_package(files)
 assert commit["terminal_state"]=="COMMITTED_WITH_GAPS" and "raw-target-01.bin" in commit["absent_files"]
 gaps=json.loads(files["residual-gap-matrix.json"])["gaps"]
 assert all(gap["predecessor_state"]==gap["result_state"]=="unchanged" for gap in gaps)
def test_cross_file_raw_status_field_and_predecessor_mutations_fail():
 files=_package()
 for filename,mutate in (
  ("candidate-registry.json",lambda p:p["targets"][0].update(raw_sha256="0"*64)),
  ("attempt-ledger.json",lambda p:p["attempts"][0].update(terminal_status="other")),
  ("residual-gap-matrix.json",lambda p:p["gaps"][0].update(result_state="admitted")),
 ):
  bad=dict(files);payload=json.loads(bad[filename]);mutate(payload);bad[filename]=_canonical_bytes(payload)
  commit=json.loads(bad["COMMIT.json"]);commit["present_files"][filename]={"sha256":_bytes_hash(bad[filename]),"size":len(bad[filename])};commit["package_hash"]=_bytes_hash(_canonical_bytes({k:v for k,v in commit.items() if k!="package_hash"}));bad["COMMIT.json"]=_canonical_bytes(commit)
  with pytest.raises(ValueError):validate_terminal_package(bad)
def test_public_receipt_is_value_free_and_all_authority_false():
 receipt=build_public_receipt(_package());encoded=json.dumps(receipt)
 assert receipt["target_count"]==receipt["attempted_count"]==6
 assert all(value is False for value in receipt["authority"].values())
 assert "normalized_string" not in encoded and "synthetic-" not in encoded
def test_recovery_state_machine_never_requests_network():
 files=_package()
 assert recovery_action("RUNNING",files)=="CAS_COMMITTED_RECONSTRUCT_RECEIPT_NO_NETWORK"
 assert recovery_action("RUNNING",{})=="CAS_FAILED_TERMINAL_NO_NETWORK"
 assert recovery_action("COMMITTED",files)=="RETURN_COMMIT_OR_RECEIPT_NO_NETWORK"
 assert recovery_action("FAILED_TERMINAL",{})=="RETURN_FAILURE_NO_NETWORK"
def test_atomic_exclusive_synthetic_publication(tmp_path:Path):
 files=_package();final=_publish_package_for_synthetic_test(tmp_path,files)
 assert validate_terminal_package({p.name:p.read_bytes() for p in final.iterdir()})["terminal_state"]=="COMMITTED_COMPLETE"
 assert oct(final.stat().st_mode&0o777)=="0o700" and all(oct(p.stat().st_mode&0o777)=="0o600" for p in final.iterdir())
 with pytest.raises(FileExistsError):_publish_package_for_synthetic_test(tmp_path,files)
