from __future__ import annotations

from app.fund_policy import macro_pit_admission_v2 as core
from scripts import run_macro_pit_admission_v3 as runner


def test_v3_identity_binds_all_behavior_and_both_test_files() -> None:
    implementation, tests, files = runner.implementation_binding()
    assert len(implementation) == len(tests) == 64
    assert {str(path.relative_to(runner.ROOT)) for path in (*runner.BEHAVIOR_PATHS, *runner.TESTS_PATHS)} == set(files)


def test_v3_namespace_and_predecessor_failure_binding() -> None:
    assert runner.LOCK_PATH.name == "macro-pit-admission-v3.run-state.json"
    assert runner.TEMP_DIRECTORY.name == ".macro-pit-admission-v3.tmp"
    assert runner.FINAL_DIRECTORY.name == "macro-pit-admission-v3"
    receipt = runner._receipt(
        status="failed", run_identity="synthetic", implementation_sha256="a" * 64,
        tests_sha256="b" * 64, implementation_review_sha256="c" * 64,
    )
    assert receipt["artifact"] == "macro_pit_feature_admission_v3_public_terminal_receipt"
    assert receipt["predecessor_failed_receipt_sha256"] == "73d34ddb2d0a91c2590b14c69c773b37debc2f0b588889c22ca7c63764bd01a5"
    assert core.CONTRACT_CHAIN[-1][1] == "d8c5e929e050c1937d54385c54ea39fbd14dd347559a07c035958165a5ccadf7"
