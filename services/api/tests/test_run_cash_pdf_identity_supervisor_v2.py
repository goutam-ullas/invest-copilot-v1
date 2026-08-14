import sys

from scripts import run_cash_pdf_identity_supervisor_v2 as supervisor_v2


def test_v2_exact_bindings_and_failed_predecessor_are_present():
    supervisor_v2.validate_predecessor()
    assert supervisor_v2.sha256_file(supervisor_v2.V1_SUPERVISOR) == supervisor_v2.V1_SUPERVISOR_SHA256


def test_rss_watchdog_is_bounded():
    assert supervisor_v2.MAX_RSS_KIB == 256 * 1024
    assert supervisor_v2.POLL_SECONDS == 0.05
    assert supervisor_v2.WALL_SECONDS == 10


def test_rss_reader_rejects_non_process_as_zero():
    try:
        supervisor_v2.read_process_group_rss_kib(99999999)
    except RuntimeError:
        pass
    else:
        raise AssertionError("missing process group did not fail closed")


def test_v2_artifact_identities_are_native():
    source = open(supervisor_v2.__file__, encoding="utf-8").read()
    assert '"artifact":"strategic_policy_cash_pdf_identity_v2_private_result"' in source
    assert '"artifact":"strategic_policy_cash_pdf_identity_v2_public_receipt"' in source
    assert '"artifact":"cash_pdf_identity_v2_terminal"' in source


def test_process_group_watchdog_kills_over_limit(monkeypatch):
    monkeypatch.setattr(supervisor_v2, "MAX_RSS_KIB", 1)
    command = [sys.executable, "-I", "-c", "import time; time.sleep(1)"]
    try:
        supervisor_v2.run_bounded_with_rss(command, {"PATH":"/usr/bin:/bin","LANG":"C"})
    except MemoryError as exc:
        assert str(exc) == "worker RSS limit exceeded"
    else:
        raise AssertionError("over-limit process group was not killed")
