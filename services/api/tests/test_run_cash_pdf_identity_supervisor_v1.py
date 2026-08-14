from scripts import run_cash_pdf_identity_supervisor_v1 as supervisor


def test_supervisor_inputs_are_exact_and_available():
    supervisor.validate_inputs()


def test_outputs_are_private_and_capital_authority_is_absent():
    assert supervisor.PRIVATE_ROOT.is_relative_to(supervisor.REPO_ROOT / "docs/fund/private")
    source = open(supervisor.__file__, encoding="utf-8").read()
    for name in ("allocation", "deployment", "orders", "trades"):
        assert f'"{name}"' in source


def test_bounded_runner_captures_small_output():
    code, stdout, stderr = supervisor.run_bounded(["/usr/bin/printf", "ok"], {"PATH":"/usr/bin:/bin"})
    assert (code, stdout, stderr) == (0, b"ok", b"")


def test_bounded_runner_kills_on_stream_overflow():
    try:
        supervisor.run_bounded(["/usr/bin/yes"], {"PATH":"/usr/bin:/bin"})
    except ValueError as exc:
        assert str(exc) == "worker stdout limit exceeded"
    else:
        raise AssertionError("unbounded child output was accepted")


def test_worker_result_schema_rejects_missing_fields():
    try:
        supervisor.validate_worker_result({"artifact":"cash_pdf_identity_worker_v1_result"})
    except ValueError as exc:
        assert str(exc) == "worker result schema differs"
    else:
        raise AssertionError("malformed worker result was accepted")
