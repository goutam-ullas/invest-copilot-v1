from scripts import run_cash_pdf_identity_supervisor_v3 as supervisor_v3


def test_v3_exact_predecessor_and_warning_bindings():
    supervisor_v3.validate_predecessor()
    assert supervisor_v3.sha256_bytes(supervisor_v3.V2_SUPERVISOR.read_bytes()) == supervisor_v3.V2_SUPERVISOR_SHA256


def test_v3_accepts_only_one_exact_warning():
    assert supervisor_v3.sha256_bytes(supervisor_v3.EXPECTED_STDERR) == supervisor_v3.EXPECTED_STDERR_SHA256
    assert b"Xref table not zero-indexed" in supervisor_v3.EXPECTED_STDERR


def test_v3_artifact_names_and_authority_are_native_and_closed():
    source = open(supervisor_v3.__file__, encoding="utf-8").read()
    for artifact in ("cash_pdf_identity_v3_terminal", "strategic_policy_cash_pdf_identity_v3_private_result", "strategic_policy_cash_pdf_identity_v3_public_receipt"):
        assert artifact in source
    for action in ("allocation", "deployment", "orders", "trades"):
        assert f'"{action}"' in source
