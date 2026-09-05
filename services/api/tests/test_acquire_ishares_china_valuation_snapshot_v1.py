import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts/acquire_ishares_china_valuation_snapshot_v1.py"
SPEC = spec_from_file_location("acquire_ishares_china_valuation_snapshot_v1", SCRIPT)
MODULE = module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def payload(pe=13.79, pb=1.68, pe_date=20260828, pb_date=20260828):
    return json.dumps(
        {
            "productId": 239619,
            "componentsByNameMap": {
                "fundamentalsAndRisk": {
                    "containersByNameMap": {
                        "default": {
                            "dataPointsByNameMap": {
                                "priceEarnings": {"asOfDate": pe_date, "value": pe},
                                "priceBook": {"asOfDate": pb_date, "value": pb},
                            }
                        }
                    }
                }
            },
        }
    ).encode("ascii")


def test_parse_snapshot_preserves_dated_issuer_values():
    result = MODULE.parse_snapshot(payload())
    assert result["as_of_date"] == "2026-08-28"
    assert result["price_to_earnings"] == 13.79
    assert result["price_to_book"] == 1.68
    assert result["ticker"] == "MCHI"


def test_parse_snapshot_rejects_mismatched_dates():
    with pytest.raises(ValueError, match="dates differ"):
        MODULE.parse_snapshot(payload(pb_date=20260827))


@pytest.mark.parametrize("pe,pb", [(0, 1.0), (101, 1.0), (10, 0), (10, 21)])
def test_parse_snapshot_rejects_semantically_implausible_values(pe, pb):
    with pytest.raises(ValueError, match="content-sanity"):
        MODULE.parse_snapshot(payload(pe=pe, pb=pb))
