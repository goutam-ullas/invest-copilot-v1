from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


pytestmark = pytest.mark.unit
SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "acquire_v17_g1_bnp_operational_documents.py"
)
SPEC = importlib.util.spec_from_file_location(
    "acquire_v17_g1_bnp_operational_documents", SCRIPT
)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class FakeHeaders:
    def __init__(self, content_type: str):
        self.content_type = content_type

    def get_content_type(self):
        return self.content_type


class FakeResponse:
    def __init__(self, raw: bytes, content_type: str):
        self.raw = raw
        self.headers = FakeHeaders(content_type)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.raw


def test_download_accepts_only_pdf_signature_and_content_type(monkeypatch):
    monkeypatch.setattr(
        runner.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: FakeResponse(b"%PDF-1.7\nsynthetic", "application/pdf"),
    )
    assert runner._download("https://official.example/document") == b"%PDF-1.7\nsynthetic"


@pytest.mark.parametrize(
    ("raw", "content_type"),
    [(b"not pdf", "application/pdf"), (b"%PDF-1.7", "text/html")],
)
def test_download_fails_closed_on_non_pdf(monkeypatch, raw: bytes, content_type: str):
    monkeypatch.setattr(
        runner.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: FakeResponse(raw, content_type),
    )
    with pytest.raises(RuntimeError, match="not a PDF"):
        runner._download("https://official.example/document")


def test_document_roles_do_not_mislabel_notice_as_full_prospectus():
    roles = {item["role"] for item in runner.DOCUMENTS}
    assert "prospectus_notice_not_full_prospectus" in roles
    assert "full_prospectus" not in roles


def test_product_page_requires_exact_isin_and_netherlands_profile_markers(monkeypatch):
    raw = (
        b'<div data-isincode="lu3307218399"></div>'
        b'<script>const allSeg={"2":"PV_NL-FSE;ENG;NLD",'
        b'"0":"IP_NL-FAD;ENG;NLD"};</script>'
    )
    monkeypatch.setattr(
        runner.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: FakeResponse(raw, "text/html"),
    )
    assert runner._download_product_page("https://official.example/nl-product") == raw


def test_product_page_fails_closed_when_netherlands_marker_is_missing(monkeypatch):
    raw = b'<div data-isincode="lu3307218399"></div>'
    monkeypatch.setattr(
        runner.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: FakeResponse(raw, "text/html"),
    )
    with pytest.raises(RuntimeError, match="markers missing"):
        runner._download_product_page("https://official.example/nl-product")
