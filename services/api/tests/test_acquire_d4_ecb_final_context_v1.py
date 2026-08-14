from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import acquire_d4_ecb_final_context_v1 as final


pytestmark = pytest.mark.unit


def test_final_set_is_exactly_three_and_disjoint_from_all_contacts():
    assert len(final.FINAL_URLS) == 3
    assert final.FINAL_URLS.isdisjoint(final.CONTACTED_URLS)
    assert final.FINAL_ARTIFACTS == final.prior.CONTINUATION["ecb_cash"]["artifacts"][2:]


def test_retained_compounded_index_validates_exact_metadata_and_calendar():
    result = final.validate_retained_index()
    assert result["row_count"] == 1751
    assert result["unit_measure"] == "IX"
    assert result["index_base"] == "1 Oct 2019 = 100"


def test_acceptance_is_exact_and_closed(monkeypatch, tmp_path: Path):
    request = tmp_path / final.REQUEST_PATH
    request.parent.mkdir(parents=True)
    request.write_text("request")
    digest = final.base.sha256_bytes(b"request")
    acceptance = json.loads((final.REPO_ROOT / final.ACCEPTANCE_PATH).read_text())
    acceptance["accepted_request"]["sha256"] = digest
    acceptance["authorization"]["trades"] = True
    path = tmp_path / final.ACCEPTANCE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(acceptance))
    monkeypatch.setattr(final, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(final, "REQUEST_SHA256", digest)
    with pytest.raises(ValueError, match="authority differs"):
        final.validate_acceptance()


def test_production_rejects_alternate_transport_and_root(tmp_path: Path):
    with pytest.raises(ValueError, match="canonical transport and root"):
        final.run(get=lambda *_a, **_k: None, output_root=tmp_path)


class Response:
    def __init__(self, url, status, location):
        self.url = url
        self.status_code = status
        self.headers = {"Location": location}


def test_redirect_to_prior_contact_is_rejected_before_contact(monkeypatch):
    start = final.FINAL_ARTIFACTS[0][1]
    forbidden = "https://www.ecb.europa.eu/already-contacted"
    monkeypatch.setattr(final, "CONTACTED_URLS", final.CONTACTED_URLS | {forbidden})
    calls = []

    def get(url, **_kwargs):
        calls.append(url)
        return Response(url, 302, forbidden)

    with pytest.raises(ValueError, match="reserved D4 URL"):
        final._fetch(start, get)
    assert calls == [start]
