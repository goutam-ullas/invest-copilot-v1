from __future__ import annotations

import json

import pytest

import scripts.acquire_authenticated_python_31312_metadata_v11 as v11


class Response:
    def __init__(self, status=200, body=b"{}", headers=None):
        self.status = status
        self.body = body
        self.offset = 0
        self.headers = headers or {"Content-Type": "application/json", "Content-Encoding": "identity"}

    def getheader(self, name):
        return self.headers.get(name)

    def read(self, size):
        result = self.body[self.offset:self.offset + size]
        self.offset += len(result)
        return result


class Connection:
    response = Response()

    def __init__(self, host, port, timeout, context):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.sock = None
        self.request_value = None

    def request(self, method, path, headers):
        self.request_value = (method, path, headers)

    def getresponse(self):
        return self.response

    def close(self):
        pass


def install_connection(monkeypatch, response):
    class Bound(Connection):
        pass

    Bound.response = response
    monkeypatch.setattr(v11.http.client, "HTTPSConnection", Bound)
    return Bound


def test_fetch_is_exact_direct_tls_identity_encoded(monkeypatch):
    bound = install_connection(monkeypatch, Response(body=b"[]"))
    record = v11.DirectTlsFetcher().fetch(v11.URLS[2])
    assert record.body == b"[]"
    assert bound.response.status == 200
    with pytest.raises(v11.TransportError, match="not compiled"):
        v11.DirectTlsFetcher().fetch("https://api.github.com/other")


@pytest.mark.parametrize("response,match", [
    (Response(status=302), "redirect"),
    (Response(headers={"Content-Type": "application/json", "Content-Encoding": "gzip"}), "encoding"),
    (Response(headers={"Content-Type": "application/octet-stream"}), "content type"),
    (Response(headers={"Content-Type": "application/json", "Content-Length": str(v11.PER_LIMIT + 1)}), "declared size"),
])
def test_transport_rejects_redirect_encoding_type_and_size(monkeypatch, response, match):
    install_connection(monkeypatch, response)
    with pytest.raises(v11.TransportError, match=match):
        v11.DirectTlsFetcher().fetch(v11.URLS[0])


def test_homebrew_and_standalone_parsing_is_bounded():
    brew = v11.ResponseRecord(v11.URLS[3], 200, "application/json", "identity", json.dumps({
        "versions": {"stable": "3.13.12"},
        "dependencies": ["openssl@3"],
        "license": "Python-2.0",
        "urls": {"stable": {"url": "https://example.invalid/source.tgz"}},
    }).encode())
    parsed = v11._parse_record(brew)
    assert parsed["homebrew"]["stable_version"] == "3.13.12"

    github = v11.ResponseRecord(v11.URLS[2], 200, "application/json", "identity", json.dumps([{
        "assets": [{"name": "cpython-3.13.12-aarch64-apple-darwin-install_only.tar.gz", "size": 10, "browser_download_url": "https://example.invalid/a", "digest": "sha256:x"}]
    }]).encode())
    assert len(v11._parse_record(github)["standalone_assets"]) == 1


def test_html_parser_records_links_without_fetching_them():
    record = v11.ResponseRecord(v11.URLS[1], 200, "text/html", "identity", b'<a href="python-3.13.12-macos11.pkg">pkg</a><a href="other">other</a>')
    assert v11._parse_record(record)["python_links"] == [{"href": "python-3.13.12-macos11.pkg"}]


def test_source_has_no_redirect_proxy_or_payload_client():
    source = open(v11.__file__, encoding="ascii").read()
    for forbidden in ("urlopen", "ProxyHandler", "HTTPRedirectHandler", "subprocess", "requests.get"):
        assert forbidden not in source
