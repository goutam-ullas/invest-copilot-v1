import json
from pathlib import Path
import pytest
from app.fund_policy.strategic_metadata_acquisition_runtime_v7 import *
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import TARGETS
def _run(body):
 t=TARGETS["global_equity"];return stream_and_process_v7(target_id="global_equity",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="text/html",content_encoding="identity",chunks=[body])
def _body(style,aria=""):
 t=TARGETS["global_equity"];return f"<html><head><style>{style}</style></head><body><div>{t['ISIN']} {t['benchmark']}</div><div class='x' aria-hidden='{aria}'>{t['provider']}</div></body></html>".encode()
@pytest.mark.parametrize("style",[".x { display : none }",".x { display /*c*/ : /*d*/ none }",".x { visibility : hidden }"])
def test_CSS_whitespace_and_comments_cannot_promote(style):assert _run(_body(style))["fields"]==[]
def test_mixed_case_aria_hidden_cannot_promote():assert _run(_body("",aria="TrUe"))["fields"]==[]
def test_visible_provider_still_promotes():assert len(_run(_body(""))["fields"])==1
def test_boolean_generation_rejected(tmp_path:Path):
 store=ExactOneRunStateStore(tmp_path)
 with store.acquire():store._atomic_state_write({"owner_profile_id":"pilot_project_owner_personal_fund","run_id":"SP2a_metadata_acquisition_2026_08_09_run_1","state":"RUNNING","generation":True})
 with store.acquire():
  with pytest.raises(ValueError):store.read()
