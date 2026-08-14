import json

from scripts import extract_cash_pdf_identity_worker_v1 as worker


def test_worker_authority_is_closed_in_source_result_shape():
    source = open(worker.__file__, encoding="utf-8").read()
    for name in ("allocation", "deployment", "orders", "trades"):
        assert f'"{name}"' in source


def test_worker_limits_are_bounded():
    assert worker.MAX_PAGES == 3
    assert worker.MAX_TEXT_BYTES == 131072
    assert worker.EXPECTED_INPUT_BYTES == 223267


def test_canonical_output_rejects_non_finite_values():
    try:
        worker.canonical_bytes({"x": float("nan")})
    except ValueError:
        pass
    else:
        raise AssertionError("non-finite value accepted")
