from types import SimpleNamespace

from scripts import run_strategic_metadata_acquisition_v15 as collector


def test_cash_metadata_extracts_current_and_partial_chain_fields():
    text = (
        "LU0290358497 Solactive ESTR +8.5 Daily Total Return Index Capitalizing "
        "interest being re-invested On 30/11/2023 benchmark changed"
    )
    identity, fields = collector.identity_and_fields("cash_EUR_overnight", text)
    assert identity is True
    assert [field["field_name"] for field in fields] == [
        "provider_and_identifier",
        "return_type_and_distribution_reinvestment",
    ]
    assert fields[1]["normalized_string"] == "unresolved"
    assert all(field["state"] == "SOURCE_BOUND_candidate" for field in fields)


def test_identity_fails_when_isin_or_benchmark_is_missing():
    assert collector.identity_and_fields("global_equity", "MSCI ACWI IMI")[0] is False
    assert collector.identity_and_fields("global_equity", "IE00B3YLTY66 unrelated")[0] is False


def test_identity_normalizes_benchmark_hyphenation():
    text = "IE00B0M62X26 Bloomberg Euro Government Inflation-Linked Bond Index"
    assert collector.identity_and_fields("EUR_inflation_linked_bonds", text)[0] is True


def test_unapproved_return_fields_are_not_promoted():
    text = "IE00B3YLTY66 MSCI ACWI IMI Index accumulating total return"
    identity, fields = collector.identity_and_fields("global_equity", text)
    assert identity is True
    assert [field["field_name"] for field in fields] == ["provider_and_identifier"]


def test_html_normalization_strips_markup_and_decodes_entities():
    text = collector.normalized_text(b"<html><body>A &amp; B <b>total return</b></body></html>", "text/html")
    assert text == "A & B total return"


def test_html_normalization_excludes_non_visible_content():
    raw = b"<html><style>MSCI ACWI IMI</style><script>IE00B3YLTY66</script><body>Visible</body></html>"
    assert collector.normalized_text(raw, "text/html") == "Visible"


def test_html_text_limit_is_enforced_during_parsing(monkeypatch):
    monkeypatch.setattr(collector, "MAX_EXTRACTED_TEXT", 4)
    try:
        collector.normalized_text(b"<html><body>12345</body></html>", "text/html")
    except ValueError as exc:
        assert str(exc) == "extracted text limit exceeded"
    else:
        raise AssertionError("text limit was not enforced")


def test_identity_requires_bounded_context():
    text = "IE00B3YLTY66" + (" x" * 6_000) + " MSCI ACWI IMI"
    assert collector.identity_and_fields("global_equity", text)[0] is False


def test_public_authority_never_opens_capital_actions():
    assert collector.AUTHORITY["allocation"] is False
    assert collector.AUTHORITY["deployment"] is False
    assert collector.AUTHORITY["orders"] is False
    assert collector.AUTHORITY["trades"] is False


def test_runtime_bindings_are_exact():
    evidence = collector.verify_runtime_and_sources()
    assert evidence["target_registry_sha256"] == collector.BOUND_TARGET_REGISTRY_SHA256
    assert evidence["CA_file_sha256"] == collector.CA_FILE_SHA256


def test_pdf_parsing_is_outside_acquisition_boundary():
    try:
        collector.normalized_text(b"%PDF synthetic", "application/pdf")
    except ValueError as exc:
        assert str(exc) == "PDF parsing is outside this acquisition run"
    else:
        raise AssertionError("PDF parsing unexpectedly opened")


def test_redirect_allowlist_is_exact_and_https_only():
    assert all(url.startswith("https://") for urls in collector.ALLOWED_REDIRECTS.values() for url in urls)
    handler = collector.BoundedRedirect(collector.ALLOWED_REDIRECTS["global_equity"])
    request = SimpleNamespace(full_url=collector.TARGETS["global_equity"]["URL"])
    try:
        handler.redirect_request(request, None, 302, "", {}, "http://www.ishares.com/")
    except ValueError as exc:
        assert str(exc) == "redirect target rejected"
    else:
        raise AssertionError("HTTP downgrade was accepted")


def test_output_locations_are_fixed_and_private_raw_root_is_ignored():
    assert collector.PRIVATE_ROOT.is_relative_to(collector.REPO_ROOT / "docs/fund/private")
    assert collector.PUBLIC_RECEIPT.parent == collector.REPO_ROOT / "docs/fund"
