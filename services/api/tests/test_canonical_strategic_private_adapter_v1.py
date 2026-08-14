from __future__ import annotations

import csv
import hashlib
import io
import json

import pytest

from app.fund_policy import canonical_strategic_private_adapter_v1 as adapter


def _panel(rows: list[list[str]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(adapter.HEADER)
    writer.writerows(rows)
    return output.getvalue().encode("ascii")


def _row(variant: str, month: str) -> list[str]:
    dates = ["2020-01-31", "2020-01-30", "2020-01-29", "2020-01-28", "2020-01-27", "2020-01-26"]
    returns = ["0.01", "0.02", "0.03", "0.04", "0.05", "0.06"]
    paired = [item for pair in zip(returns, dates) for item in pair]
    return [variant, month, *paired, "accepted_exact_panel_v2", "2020-01-26", "2020-01-31", "5"]


def test_small_parser_enforces_order_and_reorders_sleeves() -> None:
    variants, months = ("v1", "v2"), ("2020-01", "2020-02")
    rows = [_row(variant, month) for variant in variants for month in months]
    cube = adapter._parse_csv_cube(_panel(rows), variants, months)
    assert cube[0][0] == ["0.03", "0.06", "0.05", "0.04", "0.01", "0.02"]
    rows[1][1] = "2020-03"
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="identity"):
        adapter._parse_csv_cube(_panel(rows), variants, months)


@pytest.mark.parametrize(
    ("index", "value", "message"),
    [(2, "nan", "decimal"), (2, "-1", "greater"), (3, "2020-02-31", "invalid"), (14, "selected_proxy", "kind transition"), (17, "04", "spread grammar")],
)
def test_small_parser_rejects_malformed_values(index: int, value: str, message: str) -> None:
    row = _row("v1", "2020-01")
    row[index] = value
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match=message):
        adapter._parse_csv_cube(_panel([row]), ("v1",), ("2020-01",))


def test_small_parser_rejects_header_extra_rows_and_bad_bounds() -> None:
    row = _row("v1", "2020-01")
    bad_header = _panel([row]).replace(b"variant_id", b"candidate_id", 1)
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="header"):
        adapter._parse_csv_cube(bad_header, ("v1",), ("2020-01",))
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="extra"):
        adapter._parse_csv_cube(_panel([row, row]), ("v1",), ("2020-01",))
    row[15] = "2020-01-27"
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="bounds"):
        adapter._parse_csv_cube(_panel([row]), ("v1",), ("2020-01",))


def test_public_adapter_rejects_unauthenticated_bytes_before_parsing() -> None:
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="panel hash"):
        adapter.adapt_authenticated_private_panel(b"not-the-panel\n", b"not-lineage\n")


def _lineage() -> dict:
    return {
        "schema_version": "1.0", "artifact": "private_extended_EUR_outcome_panels_v1",
        "owner_profile_id": adapter.OWNER, "contract_sha256": adapter.CONSTRUCTION_CONTRACT_SHA256,
        "panel_sha256": adapter.PANEL_SHA256, "row_count": 30645, "variant_count": 135,
        "months_per_variant": 227, "first_month": "2007-09", "last_month": "2026-07",
        "exact_panel_unchanged_from": "2011-06", "variant_definitions": adapter.expected_variant_definitions(),
        "bindings": adapter.EXPECTED_BINDINGS, "controls": adapter._CONTROLS,
    }


def _lineage_bytes(value: dict) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def test_lineage_hash_nested_schema_duplicates_and_serialization(monkeypatch) -> None:
    raw = _lineage_bytes(_lineage())
    monkeypatch.setattr(adapter, "LINEAGE_SHA256", hashlib.sha256(raw).hexdigest())
    assert adapter._validate_lineage(raw)["row_count"] == 30645

    changed = _lineage()
    changed["bindings"] = {**adapter.EXPECTED_BINDINGS, "FX_sha256": "0" * 64}
    changed_raw = _lineage_bytes(changed)
    monkeypatch.setattr(adapter, "LINEAGE_SHA256", hashlib.sha256(changed_raw).hexdigest())
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="identity"):
        adapter._validate_lineage(changed_raw)

    duplicate = raw.replace(b'{"artifact":', b'{"artifact":"duplicate","artifact":', 1)
    monkeypatch.setattr(adapter, "LINEAGE_SHA256", hashlib.sha256(duplicate).hexdigest())
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="duplicate"):
        adapter._validate_lineage(duplicate)

    noncanonical = json.dumps(_lineage(), indent=2, sort_keys=True).encode("ascii") + b"\n"
    monkeypatch.setattr(adapter, "LINEAGE_SHA256", hashlib.sha256(noncanonical).hexdigest())
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="serialization"):
        adapter._validate_lineage(noncanonical)

    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="lineage hash"):
        adapter._validate_lineage(b"{}\n")


def test_source_kind_transition_and_csv_encoding_are_exact() -> None:
    proxy = _row("v1", "2011-05")
    proxy[14] = "pre_inception_proxy_splice"
    adapter._parse_csv_cube(_panel([proxy]), ("v1",), ("2011-05",))
    exact = _row("v1", "2011-06")
    adapter._parse_csv_cube(_panel([exact]), ("v1",), ("2011-06",))
    exact[14] = "pre_inception_proxy_splice"
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="transition"):
        adapter._parse_csv_cube(_panel([exact]), ("v1",), ("2011-06",))
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="encoding"):
        adapter._parse_csv_cube(_panel([_row("v1", "2011-06")]).replace(b"\n", b"\r\n"), ("v1",), ("2011-06",))
    long = _row("v1", "2011-06")
    long[0] = "v" * 65
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="field length"):
        adapter._parse_csv_cube(_panel([long]), ("v" * 65,), ("2011-06",))


@pytest.mark.parametrize(
    "value",
    ["1.25e-05", "-1.25e-05", "1.25e-06", "-1.25e-06", "0.1e-07", "-0.1e-07"],
)
def test_exact_scientific_return_grammar_is_accepted(value: str) -> None:
    row = _row("v1", "2011-06")
    row[2] = value
    adapter._parse_csv_cube(_panel([row]), ("v1",), ("2011-06",))


@pytest.mark.parametrize("value", ["-100000.0e-05", "-100001.0e-05"])
def test_scientific_return_at_or_below_minus_one_is_rejected_by_bound(value: str) -> None:
    row = _row("v1", "2011-06")
    row[2] = value
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="greater than minus one"):
        adapter._parse_csv_cube(_panel([row]), ("v1",), ("2011-06",))


@pytest.mark.parametrize("value", ["1.25E-05", "1.25e+05", "1.25e-5", "1.25e-08", "1e-05", "nan", "inf", "-1.0e-05e-05"])
def test_noncanonical_scientific_return_grammar_is_rejected(value: str) -> None:
    row = _row("v1", "2011-06")
    row[2] = value
    with pytest.raises(adapter.CanonicalStrategicPrivateAdapterError, match="decimal grammar"):
        adapter._parse_csv_cube(_panel([row]), ("v1",), ("2011-06",))
