import pytest
from app.fund_policy.strategic_metadata_acquisition_runtime_v9 import *
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import TARGETS
def _run(body):
 t=TARGETS["global_equity"];return stream_and_process_v9(target_id="global_equity",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="text/html",content_encoding="identity",chunks=[body])
def test_nested_hidden_subtree_is_safe_and_cannot_promote():
 t=TARGETS["global_equity"];body=f"<html><body><div>{t['ISIN']} {t['benchmark']}</div><section hidden><div><span>{t['provider']}</span></div></section></body></html>".encode();result=_run(body);assert result["status"]=="success" and result["fields"]==[]
def test_nested_CSS_hidden_identity_returns_missing_not_exception():
 t=TARGETS["global_equity"];body=f"<style>.x{{display:none}}</style><div class=x><section><span>{t['ISIN']} {t['benchmark']}</span></section></div><div>{t['provider']}</div>".encode();assert _run(body)["status"]=="identity_missing"
def test_PDF_locator_and_repeated_numeric_controls_are_frozen(monkeypatch):
 t=TARGETS["cash_EUR_overnight"];monkeypatch.setattr("app.fund_policy.strategic_metadata_acquisition_runtime_v9._pdf_nodes",lambda body:[(2,t["ISIN"]),(2,t["benchmark"]),(2,t["provider"]),(2,"1 2 3 4")])
 result=stream_and_process_v9(target_id="cash_EUR_overnight",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="application/pdf",content_encoding="identity",chunks=[b"%PDF synthetic"])
 assert result["fields"][0]["source_locator"]["document_kind"]=="PDF_page" and result["fields"][0]["source_locator"]["ordinal"]==2
