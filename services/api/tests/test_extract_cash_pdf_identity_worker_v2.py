from scripts import extract_cash_pdf_identity_worker_v2 as worker_v2


def test_v2_binds_exact_reviewed_v1_worker():
    assert worker_v2.sha256_file(worker_v2.V1_WORKER) == worker_v2.V1_WORKER_SHA256


def test_v2_only_replaces_unsupported_memory_rlimits():
    source = open(worker_v2.__file__, encoding="utf-8").read()
    assert "RLIMIT_CPU" in source
    assert "RLIMIT_FSIZE" in source
    assert "RLIMIT_NOFILE" in source
    assert "RLIMIT_AS" not in source
    assert "RLIMIT_DATA" not in source
    assert "worker.main()" in source
