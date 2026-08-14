from __future__ import annotations

import hashlib
import io
import json
import pathlib
from dataclasses import replace

import pytest

from app.fund_policy import pmo1_phase_b_prefix_v1 as prefix
from scripts import build_pmo1_phase_b_prefix_v1 as build_script


HEADER = b"variant_id,month,economic_a,economic_b\n"


def _source(variants=("v1", "v2"), first="2023-08", last="2023-11") -> bytes:
    rows = [HEADER]
    months = prefix.calendar_months(first, last)
    for variant in variants:
        for month in months:
            rows.append(f'{variant},{month},"opaque,{variant}",secret-{month}\n'.encode("ascii"))
    return b"".join(rows)


def _construct(raw: bytes, **changes: object) -> prefix.PrefixBytes:
    options = {
        "expected_source_sha256": hashlib.sha256(raw).hexdigest(),
        "variant_ids": ("v1", "v2"),
        "prefix_first_month": "2023-08",
        "prefix_last_month": "2023-09",
        "source_last_month": "2023-11",
    }
    options.update(changes)
    return prefix.construct_prefix_bytes(io.BytesIO(raw), **options)  # type: ignore[arg-type]


def test_retained_prefix_is_byte_exact_and_withheld_rows_are_absent() -> None:
    raw = _source()
    built = _construct(raw)
    expected = HEADER + b"".join(raw.splitlines(keepends=True)[1:3] + raw.splitlines(keepends=True)[5:7])
    assert built.panel == expected
    assert b"2023-10" not in built.panel and b"2023-11" not in built.panel
    assert built.prefix_panel_sha256 == hashlib.sha256(expected).hexdigest()
    assert built.prefix_panel_bytes == len(expected)
    assert built.row_count == 4 and built.variant_count == 2


def test_withheld_economic_bytes_are_opaque_but_framing_and_identity_are_checked() -> None:
    raw = _source().replace(b"secret-2023-10", b"nan-not-a-number")
    assert _construct(raw).row_count == 4
    with pytest.raises(prefix.PrefixConstructionError, match="identity"):
        _construct(raw.replace(b"v1,2023-10", b"v9,2023-10"))
    with pytest.raises(prefix.PrefixConstructionError, match="unterminated"):
        _construct(raw.replace(b'"opaque,v1",nan-not-a-number', b'"unterminated,nan-not-a-number'))


def test_withheld_parser_materializes_only_identity_fields(monkeypatch) -> None:
    raw = _source()
    original = prefix._csv_field_slices
    calls = 0

    def header_only(value: bytes):
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(prefix, "_csv_field_slices", header_only)
    _construct(raw)
    assert calls == 1


@pytest.mark.parametrize("attack", ["hash", "order", "extra", "crlf", "width"])
def test_adapter_rejects_hash_chronology_extra_encoding_and_width(attack: str) -> None:
    raw = _source()
    kwargs: dict[str, object] = {}
    if attack == "hash":
        kwargs["expected_source_sha256"] = "0" * 64
    elif attack == "order":
        raw = raw.replace(b"v1,2023-09", b"v1,2023-12")
    elif attack == "extra":
        raw += b"extra,row,x,y\n"
    elif attack == "crlf":
        raw = raw.replace(b"\n", b"\r\n")
    else:
        raw = raw.replace(b"v2,2023-11,\"opaque,v2\",secret-2023-11", b"v2,2023-11,only-one")
    with pytest.raises(prefix.PrefixConstructionError):
        _construct(raw, **kwargs)


def test_manifest_and_canonical_schema_are_exact() -> None:
    built = _construct(_source())
    attempt = prefix.prefix_attempt_id(built.source_panel_sha256, "a" * 64)
    raw = prefix.build_manifest(built, lineage_sha256="a" * 64, attempt_id=attempt)
    value = json.loads(raw)
    assert list(sorted(value)) == sorted({
        "artifact", "attempt_id", "lineage_sha256", "owner_profile_id",
        "prefix_first_month", "prefix_last_month", "prefix_panel_bytes",
        "prefix_panel_sha256", "row_count", "schema_version",
        "source_panel_sha256", "variant_count",
    })
    assert raw == prefix.canonical_json(value)
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    with pytest.raises(prefix.PrefixConstructionError):
        prefix.canonical_json({"bad": float("nan")})


def _layout(root: pathlib.Path) -> prefix.PrefixLayout:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    private = root / "private"
    states = root / "states"
    public = root / "public"
    for path in (private, states, public):
        path.mkdir(mode=0o700)
    return prefix.PrefixLayout(private, states, public)


def _launcher(root: pathlib.Path, raw: bytes, *, fault=None, authorization="b" * 64) -> prefix.PrefixLauncher:
    return prefix.PrefixLauncher(
        _layout(root),
        required_authorization_sha256=authorization,
        expected_source_sha256=hashlib.sha256(raw).hexdigest(),
        lineage_sha256="a" * 64,
        variant_ids=("v1", "v2"),
        implementation_hashes={path: "c" * 64 for path in prefix.IMPLEMENTATION_PATHS},
        runtime_identity_sha256="e" * 64,
        created_at_utc="2026-08-12T12:00:00.000000Z",
        prefix_first_month="2023-08",
        prefix_last_month="2023-09",
        source_last_month="2023-11",
        fault=fault,
    )


def test_launcher_is_dormant_without_separate_authorization(tmp_path: pathlib.Path) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw, authorization=None)
    opened = False

    def source_factory():
        nonlocal opened
        opened = True
        return io.BytesIO(raw)

    with pytest.raises(prefix.PrefixConstructionError, match="not been separately authorized"):
        launcher.launch("b" * 64, source_factory)
    assert not opened
    assert launcher.recover() == "FRESH"


def test_one_attempt_publication_hashes_modes_and_collision(tmp_path: pathlib.Path) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw)
    receipt = launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    assert launcher.recover() == "PUBLIC_COMPLETE"
    assert launcher.layout.panel_final.read_bytes() == _construct(raw).panel
    assert launcher.layout.receipt_final.read_bytes() == receipt
    assert (launcher.layout.panel_final.stat().st_mode & 0o777) == 0o600
    assert (launcher.layout.receipt_final.stat().st_mode & 0o777) == 0o644
    assert json.loads(receipt)["authority"] == prefix.AUTHORITY
    assert json.loads(receipt)["active_weight"] == 0
    with pytest.raises(prefix.PrefixConstructionError, match="collision"):
        launcher.launch("b" * 64, lambda: io.BytesIO(raw))


def test_state_pending_collision_blocks_before_source_open(tmp_path: pathlib.Path) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw)
    launcher.layout.state_pending("000").write_bytes(b"collision\n")
    opened = False

    def source_factory():
        nonlocal opened
        opened = True
        return io.BytesIO(raw)

    with pytest.raises(prefix.PrefixConstructionError, match="collision"):
        launcher.launch("b" * 64, source_factory)
    assert not opened


@pytest.mark.parametrize(
    "crash_point",
    ["after_state_000", "after_panel_pending", "after_state_010", "after_state_020", "after_state_030"],
)
def test_crash_recovery_never_rereads_source(tmp_path: pathlib.Path, crash_point: str) -> None:
    raw = _source()

    def fault(point: str) -> None:
        if point == crash_point:
            raise RuntimeError("synthetic crash")

    launcher = _launcher(tmp_path, raw, fault=fault)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    recovered = _launcher_existing(tmp_path, raw)
    if crash_point in {"after_state_000", "after_panel_pending"}:
        assert recovered.recover() == "PUBLIC_FAILED"
        failure = json.loads(recovered.layout.failure_final.read_bytes())
        assert set(failure) == {
            "active_weight", "artifact", "attempt_id", "authority", "error_class",
            "error_message_sha256", "failed_stage", "governance_hashes",
            "schema_version", "status",
        }
        assert failure["authority"] == prefix.AUTHORITY
        assert failure["error_message_sha256"] == hashlib.sha256(b"STATE_MISMATCH:RECOVERY").hexdigest()
    else:
        assert recovered.recover() == "PUBLIC_COMPLETE"


def _launcher_existing(root: pathlib.Path, raw: bytes, *, fault=None) -> prefix.PrefixLauncher:
    layout = prefix.PrefixLayout(root / "private", root / "states", root / "public")
    return prefix.PrefixLauncher(
        layout,
        required_authorization_sha256="b" * 64,
        expected_source_sha256=hashlib.sha256(raw).hexdigest(),
        lineage_sha256="a" * 64,
        variant_ids=("v1", "v2"),
        implementation_hashes={path: "c" * 64 for path in prefix.IMPLEMENTATION_PATHS},
        runtime_identity_sha256="e" * 64,
        created_at_utc="2026-08-12T12:00:00.000000Z",
        prefix_first_month="2023-08",
        prefix_last_month="2023-09",
        source_last_month="2023-11",
        fault=fault,
    )


def test_state_tamper_and_pending_collision_fail_closed(tmp_path: pathlib.Path) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw, fault=lambda point: (_ for _ in ()).throw(RuntimeError()) if point == "after_state_010" else None)
    with pytest.raises(RuntimeError):
        launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    launcher.layout.panel_pending.write_bytes(b"tampered\n")
    recovered = _launcher_existing(tmp_path, raw)
    assert recovered.recover() == "PUBLIC_FAILED"
    assert json.loads(recovered.layout.failure_final.read_bytes())["failed_stage"] == "RECOVERY"


def test_immutable_state_predecessor_tamper_fails_closed(tmp_path: pathlib.Path) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw)
    launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    state010 = launcher.layout.state("010")
    value = json.loads(state010.read_bytes())
    value["predecessor_sha256"] = "0" * 64
    state010.write_bytes(prefix.canonical_json(value))
    with pytest.raises(prefix.PrefixConstructionError, match="state chain"):
        _launcher_existing(tmp_path, raw).recover()


def test_failure_enums_and_terminal_collision_are_fail_closed(tmp_path: pathlib.Path) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw, fault=lambda point: (_ for _ in ()).throw(RuntimeError()) if point == "after_state_000" else None)
    with pytest.raises(RuntimeError):
        launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    recovered = _launcher_existing(tmp_path, raw)
    with pytest.raises(prefix.PrefixConstructionError, match="enum"):
        recovered.publish_failure("SECRET_EXCEPTION", "RECOVERY")
    recovered.publish_failure("STATE_MISMATCH", "RECOVERY")
    assert recovered.recover() == "PUBLIC_FAILED"
    with pytest.raises(prefix.PrefixConstructionError, match="already exists"):
        recovered.publish_failure("STATE_MISMATCH", "RECOVERY")


def test_script_production_authority_is_deliberately_unset() -> None:
    assert prefix.PRODUCTION_EXECUTION_AUTHORIZATION_SHA256 is None
    assert prefix.COMPLETED_EXECUTION_BINDING_SHA256 is None
    assert prefix.EXECUTION_BINDING_PUBLICATION_AUTHORIZATION_SHA256 is None
    with pytest.raises(prefix.PrefixConstructionError, match="binding is not authorized"):
        build_script.main([])


def test_production_binding_is_exact_closed_and_dormant() -> None:
    prefix.validate_production_binding()
    binding = prefix.PRODUCTION_BINDING
    assert binding.source_panel_path == prefix.PRODUCTION_SOURCE_PANEL
    assert binding.source_lineage_path == prefix.PRODUCTION_SOURCE_LINEAGE
    assert binding.source_panel_sha256 == prefix.SOURCE_PANEL_SHA256
    assert binding.lineage_sha256 == prefix.LINEAGE_SHA256
    assert binding.variant_ids == prefix.PRODUCTION_VARIANT_IDS
    assert len(binding.variant_ids) == 135
    assert len(prefix.calendar_months(binding.prefix_first_month, binding.prefix_last_month)) == 193
    assert len(prefix.calendar_months(binding.prefix_first_month, binding.source_last_month)) == 227
    assert binding.prefix_row_count == 26_055
    assert binding.source_row_count == 30_645
    launcher = prefix.PrefixLauncher.production(
        implementation_hashes={path: "c" * 64 for path in prefix.IMPLEMENTATION_PATHS},
        runtime_identity_sha256="e" * 64,
        created_at_utc="2026-08-12T12:00:00.000000Z",
    )
    assert launcher.production_binding is binding
    assert launcher.layout == binding.layout
    assert launcher.expected_source_sha256 == prefix.SOURCE_PANEL_SHA256
    assert launcher.lineage_sha256 == prefix.LINEAGE_SHA256
    assert launcher.variant_ids == prefix.PRODUCTION_VARIANT_IDS
    assert launcher.required_authorization_sha256 is None


@pytest.mark.parametrize(
    ("field", "mutation"),
    [
        ("source_panel_path", pathlib.Path("/tmp/source.csv")),
        ("source_lineage_path", pathlib.Path("/tmp/lineage.json")),
        ("private_root", pathlib.Path("/tmp/private")),
        ("state_root", pathlib.Path("/tmp/states")),
        ("public_root", pathlib.Path("/tmp/public")),
        ("source_panel_sha256", "0" * 64),
        ("lineage_sha256", "0" * 64),
        ("variant_order_sha256", "0" * 64),
        ("prefix_first_month", "2007-10"),
        ("prefix_last_month", "2023-08"),
        ("source_last_month", "2026-06"),
        ("variant_count", 134),
        ("retained_month_count", 192),
        ("source_month_count", 226),
        ("prefix_row_count", 26_054),
        ("source_row_count", 30_644),
    ],
)
def test_production_scalar_and_path_mutations_are_rejected(field: str, mutation: object) -> None:
    with pytest.raises(prefix.PrefixConstructionError, match="production"):
        prefix.validate_production_binding(replace(prefix.PRODUCTION_BINDING, **{field: mutation}))


@pytest.mark.parametrize("mutation", ["reorder", "drop", "duplicate", "replace"])
def test_production_variant_lineage_mutations_are_rejected(mutation: str) -> None:
    variants = list(prefix.PRODUCTION_VARIANT_IDS)
    if mutation == "reorder":
        variants[0], variants[1] = variants[1], variants[0]
    elif mutation == "drop":
        variants.pop()
    elif mutation == "duplicate":
        variants[-1] = variants[0]
    else:
        variants[0] = "eq_mutated__gold_base__bond_D5_DE_NL_IT_equal"
    with pytest.raises(prefix.PrefixConstructionError, match="variant"):
        prefix.validate_production_binding(
            replace(prefix.PRODUCTION_BINDING, variant_ids=tuple(variants))
        )


def test_production_factory_has_no_binding_override_parameters() -> None:
    import inspect

    parameters = set(inspect.signature(prefix.PrefixLauncher.production).parameters)
    assert parameters == {
        "implementation_hashes", "runtime_identity_sha256", "created_at_utc", "fault"
    }


@pytest.mark.parametrize(
    ("source_sha", "lineage_sha", "message"),
    [
        ("0" * 64, prefix.LINEAGE_SHA256, "source hash"),
        (prefix.SOURCE_PANEL_SHA256, "0" * 64, "lineage hash"),
    ],
)
def test_production_constructor_rejects_identity_mutation_before_read(
    source_sha: str, lineage_sha: str, message: str,
) -> None:
    class NoRead(io.BytesIO):
        def readline(self, *args, **kwargs):
            raise AssertionError("production mutation must fail before source read")

        def read(self, *args, **kwargs):
            raise AssertionError("production mutation must fail before source read")

    with pytest.raises(prefix.PrefixConstructionError, match=message):
        prefix.construct_production_prefix_bytes(
            NoRead(),
            source_path=prefix.PRODUCTION_SOURCE_PANEL,
            lineage_path=prefix.PRODUCTION_SOURCE_LINEAGE,
            authenticated_source_sha256=source_sha,
            authenticated_lineage_sha256=lineage_sha,
        )


@pytest.mark.parametrize(
    ("source_path", "lineage_path", "message"),
    [
        (pathlib.Path("/tmp/source.csv"), prefix.PRODUCTION_SOURCE_LINEAGE, "source path"),
        (prefix.PRODUCTION_SOURCE_PANEL, pathlib.Path("/tmp/lineage.json"), "lineage path"),
    ],
)
def test_production_constructor_rejects_path_mutation_before_read(
    source_path: pathlib.Path, lineage_path: pathlib.Path, message: str,
) -> None:
    class NoRead(io.BytesIO):
        def readline(self, *args, **kwargs):
            raise AssertionError("production path mutation must fail before source read")

    with pytest.raises(prefix.PrefixConstructionError, match=message):
        prefix.construct_production_prefix_bytes(
            NoRead(),
            source_path=source_path,
            lineage_path=lineage_path,
            authenticated_source_sha256=prefix.SOURCE_PANEL_SHA256,
            authenticated_lineage_sha256=prefix.LINEAGE_SHA256,
        )


def test_production_constructor_uses_frozen_unoverrideable_shape() -> None:
    import inspect

    parameters = set(inspect.signature(prefix.construct_production_prefix_bytes).parameters)
    assert parameters == {
        "source", "source_path", "lineage_path",
        "authenticated_source_sha256", "authenticated_lineage_sha256",
    }
    with pytest.raises(prefix.PrefixConstructionError, match="source"):
        prefix.construct_production_prefix_bytes(
            io.BytesIO(_source()),
            source_path=prefix.PRODUCTION_SOURCE_PANEL,
            lineage_path=prefix.PRODUCTION_SOURCE_LINEAGE,
            authenticated_source_sha256=prefix.SOURCE_PANEL_SHA256,
            authenticated_lineage_sha256=prefix.LINEAGE_SHA256,
        )


def test_dormant_script_delegates_only_to_binding_consumer(monkeypatch) -> None:
    called = False

    def consume() -> None:
        nonlocal called
        called = True
        raise prefix.PrefixConstructionError("synthetic dormant")

    monkeypatch.setattr(build_script, "consume_completed_execution_binding", consume)
    with pytest.raises(prefix.PrefixConstructionError, match="synthetic dormant"):
        build_script.main([])
    assert called
    with pytest.raises(prefix.PrefixConstructionError, match="no caller overrides"):
        build_script.main(["--source", "/tmp/private"])


def test_legacy_production_consumer_name_is_binding_only_and_dormant(monkeypatch) -> None:
    import inspect

    parameters = set(inspect.signature(prefix.execute_authorized_production_prefix).parameters)
    assert parameters == set()
    opened = False

    def forbidden_open(*args, **kwargs):
        nonlocal opened
        opened = True
        raise AssertionError("dormant consumer must not open a descriptor")

    monkeypatch.setattr(prefix, "_read_nofollow_regular", forbidden_open)
    with pytest.raises(prefix.PrefixConstructionError, match="binding is not authorized"):
        prefix.execute_authorized_production_prefix()
    assert prefix.PRODUCTION_EXECUTION_AUTHORIZATION_SHA256 is None
    assert not opened


def _synthetic_execution_binding() -> bytes:
    return prefix.build_execution_binding_bytes(
        implementation_hashes={path: "c" * 64 for path in prefix.IMPLEMENTATION_PATHS},
        runtime_identity_sha256="d" * 64,
        reviewed_at_utc="2026-08-13T12:34:56.123456Z",
    )


def test_execution_binding_schema_is_exact_and_bound_to_v13_acceptance() -> None:
    raw = _synthetic_execution_binding()
    value = prefix.validate_execution_binding_bytes(
        raw, expected_sha256=hashlib.sha256(raw).hexdigest()
    )
    assert set(value) == prefix._EXECUTION_BINDING_KEYS
    assert (
        value["construction_authority_sha256"]
        == prefix.V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256
        == "58be4c74104c5c5b0c85043598229ba3c0bca777c7a38b99b07d37df3481f549"
    )
    assert raw == prefix.canonical_json(value)


@pytest.mark.parametrize(
    ("field", "mutation", "message"),
    [
        ("artifact", "wrong", "fixed identity"),
        ("schema_version", "2.0", "fixed identity"),
        ("construction_authority_sha256", "0" * 64, "fixed identity"),
        ("runtime_identity_sha256", "x" * 64, "runtime identity"),
        ("reviewed_at_utc", "2026-08-13", "timestamp"),
        ("implementation_hashes", {}, "implementation hash schema"),
    ],
)
def test_execution_binding_field_mutations_fail_closed(
    field: str, mutation: object, message: str,
) -> None:
    value = json.loads(_synthetic_execution_binding())
    value[field] = mutation
    with pytest.raises(prefix.PrefixConstructionError, match=message):
        prefix.validate_execution_binding_bytes(prefix.canonical_json(value))


@pytest.mark.parametrize("mutation", ["missing", "extra", "path", "hash"])
def test_execution_binding_implementation_mutations_fail_closed(mutation: str) -> None:
    value = json.loads(_synthetic_execution_binding())
    hashes = value["implementation_hashes"]
    first = sorted(hashes)[0]
    if mutation == "missing":
        del hashes[first]
    elif mutation == "extra":
        hashes["extra.py"] = "e" * 64
    elif mutation == "path":
        hashes["mutated.py"] = hashes.pop(first)
    else:
        hashes[first] = "not-a-sha"
    with pytest.raises(prefix.PrefixConstructionError, match="implementation"):
        prefix.validate_execution_binding_bytes(prefix.canonical_json(value))


def test_execution_binding_rejects_noncanonical_unknown_and_wrong_completed_hash() -> None:
    raw = _synthetic_execution_binding()
    value = json.loads(raw)
    value["unknown"] = False
    with pytest.raises(prefix.PrefixConstructionError, match="schema"):
        prefix.validate_execution_binding_bytes(prefix.canonical_json(value))
    with pytest.raises(prefix.PrefixConstructionError, match="canonical"):
        prefix.validate_execution_binding_bytes(raw[:-1] + b" \n")
    with pytest.raises(prefix.PrefixConstructionError, match="completed.*hash"):
        prefix.validate_execution_binding_bytes(raw, expected_sha256="0" * 64)


def _install_synthetic_binding(monkeypatch, root: pathlib.Path, raw: bytes) -> pathlib.Path:
    root.mkdir(mode=0o700)
    final = root / "pmo1-phase-b-prefix-execution-binding-v1.json"
    pending = root / ".pmo1-phase-b-prefix-execution-binding-v1.json.pending"
    final.write_bytes(raw)
    final.chmod(0o600)
    monkeypatch.setattr(prefix, "PRODUCTION_STATE_ROOT", root)
    monkeypatch.setattr(prefix, "EXECUTION_BINDING_PATH", final)
    monkeypatch.setattr(prefix, "EXECUTION_BINDING_PENDING_PATH", pending)
    monkeypatch.setattr(
        prefix, "COMPLETED_EXECUTION_BINDING_SHA256", hashlib.sha256(raw).hexdigest()
    )
    return final


def test_binding_only_consumer_has_no_arguments_or_execution_surface(
    tmp_path: pathlib.Path, monkeypatch,
) -> None:
    import inspect

    raw = _synthetic_execution_binding()
    _install_synthetic_binding(monkeypatch, tmp_path / "binding", raw)
    assert not inspect.signature(prefix.consume_completed_execution_binding).parameters
    source = inspect.getsource(prefix.consume_completed_execution_binding)
    for forbidden in ("source", "private", "state(", "authorization_sha256", "launch("):
        assert forbidden not in source
    with pytest.raises(prefix.PrefixConstructionError, match="execution remains not authorized"):
        prefix.consume_completed_execution_binding()


@pytest.mark.parametrize("attack", ["mode", "final_symlink", "intermediate_symlink", "bytes", "path"])
def test_binding_only_consumer_rejects_path_mode_hash_and_symlink_attacks(
    tmp_path: pathlib.Path, monkeypatch, attack: str,
) -> None:
    raw = _synthetic_execution_binding()
    final = _install_synthetic_binding(monkeypatch, tmp_path / "binding", raw)
    if attack == "mode":
        final.chmod(0o644)
    elif attack == "final_symlink":
        target = tmp_path / "target.json"
        target.write_bytes(raw)
        target.chmod(0o600)
        final.unlink()
        final.symlink_to(target)
    elif attack == "intermediate_symlink":
        real = tmp_path / "real"
        real.mkdir(mode=0o700)
        target = real / final.name
        target.write_bytes(raw)
        target.chmod(0o600)
        linked = tmp_path / "linked"
        linked.symlink_to(real, target_is_directory=True)
        monkeypatch.setattr(prefix, "PRODUCTION_STATE_ROOT", linked)
        monkeypatch.setattr(prefix, "EXECUTION_BINDING_PATH", linked / final.name)
        monkeypatch.setattr(prefix, "EXECUTION_BINDING_PENDING_PATH", linked / f".{final.name}.pending")
    elif attack == "bytes":
        final.write_bytes(raw + b"x")
    else:
        monkeypatch.setattr(prefix, "EXECUTION_BINDING_PATH", tmp_path / "other.json")
    with pytest.raises(prefix.PrefixConstructionError):
        prefix.consume_completed_execution_binding()


def test_binding_publication_is_dormant_and_creates_no_artifact(
    tmp_path: pathlib.Path, monkeypatch,
) -> None:
    root = tmp_path / "binding"
    root.mkdir(mode=0o700)
    final = root / "pmo1-phase-b-prefix-execution-binding-v1.json"
    pending = root / ".pmo1-phase-b-prefix-execution-binding-v1.json.pending"
    monkeypatch.setattr(prefix, "PRODUCTION_STATE_ROOT", root)
    monkeypatch.setattr(prefix, "EXECUTION_BINDING_PATH", final)
    monkeypatch.setattr(prefix, "EXECUTION_BINDING_PENDING_PATH", pending)
    assert prefix.EXECUTION_BINDING_PUBLICATION_AUTHORIZATION_SHA256 is None
    with pytest.raises(prefix.PrefixConstructionError, match="publication is not authorized"):
        prefix.publish_execution_binding_bytes(
            _synthetic_execution_binding(), authorization_sha256="e" * 64
        )
    assert not final.exists() and not pending.exists()


def test_exact_publication_helper_is_durable_and_rejects_collision_or_residue(
    tmp_path: pathlib.Path,
) -> None:
    pending = tmp_path / ".binding.pending"
    final = tmp_path / "binding.json"
    raw = _synthetic_execution_binding()
    prefix._publish_exact_file(pending, final, raw, mode=0o600)
    assert final.read_bytes() == raw
    assert (final.stat().st_mode & 0o777) == 0o600
    assert not pending.exists()
    with pytest.raises(prefix.PrefixConstructionError, match="collision or residue"):
        prefix._publish_exact_file(pending, final, raw, mode=0o600)

    second_pending = tmp_path / ".second.pending"
    second_final = tmp_path / "second.json"
    second_pending.write_bytes(b"residue")
    second_pending.chmod(0o600)
    with pytest.raises(prefix.PrefixConstructionError, match="collision or residue"):
        prefix._publish_exact_file(second_pending, second_final, raw, mode=0o600)
    assert not second_final.exists()


def test_nofollow_descriptor_consumer_rejects_final_and_intermediate_symlinks(
    tmp_path: pathlib.Path,
) -> None:
    regular = tmp_path / "regular.txt"
    regular.write_bytes(b"synthetic-lineage\n")
    assert prefix._read_nofollow_regular(regular, maximum_bytes=1024) == b"synthetic-lineage\n"

    final_link = tmp_path / "final-link"
    final_link.symlink_to(regular)
    with pytest.raises(prefix.PrefixConstructionError, match="no-follow open"):
        prefix._open_nofollow_regular(final_link)

    real_directory = tmp_path / "real-directory"
    real_directory.mkdir()
    nested = real_directory / "nested.txt"
    nested.write_bytes(b"synthetic\n")
    directory_link = tmp_path / "directory-link"
    directory_link.symlink_to(real_directory, target_is_directory=True)
    with pytest.raises(prefix.PrefixConstructionError, match="no-follow open"):
        prefix._open_nofollow_regular(directory_link / "nested.txt")


def _consume_at_state_000(root: pathlib.Path, raw: bytes) -> None:
    launcher = _launcher(
        root, raw,
        fault=lambda point: (_ for _ in ()).throw(RuntimeError("consumed"))
        if point == "after_state_000" else None,
    )
    with pytest.raises(RuntimeError, match="consumed"):
        launcher.launch("b" * 64, lambda: io.BytesIO(raw))


def test_every_failure_publication_boundary_has_exact_terminal_recovery(
    tmp_path: pathlib.Path,
) -> None:
    raw = _source()
    record_root = tmp_path / "record-failure"
    _consume_at_state_000(record_root, raw)
    observed: list[str] = []
    recorder = _launcher_existing(record_root, raw, fault=observed.append)
    recorder.publish_failure("STATE_MISMATCH", "RECOVERY")
    boundaries = tuple(dict.fromkeys(observed))
    assert any("failure-receipt" in point for point in boundaries)
    assert any("state-900" in point for point in boundaries)
    assert any(point.startswith("after_file_fsync:") for point in boundaries)
    assert any(point.startswith("after_link:") for point in boundaries)
    assert any(point.startswith("after_pending_unlink:") for point in boundaries)

    for index, boundary in enumerate(boundaries):
        root = tmp_path / f"failure-boundary-{index:03d}"
        _consume_at_state_000(root, raw)
        fired = False

        def fault(point: str, target: str = boundary) -> None:
            nonlocal fired
            if point == target and not fired:
                fired = True
                raise RuntimeError("failure publication crash")

        launcher = _launcher_existing(root, raw, fault=fault)
        with pytest.raises(RuntimeError, match="failure publication crash"):
            launcher.publish_failure("STATE_MISMATCH", "RECOVERY")
        assert fired

        recovered = _launcher_existing(root, raw)
        assert recovered.recover() == "PUBLIC_FAILED"
        assert recovered.recover() == "PUBLIC_FAILED"
        failure = json.loads(recovered.layout.failure_final.read_bytes())
        assert failure["error_class"] == "STATE_MISMATCH"
        assert failure["failed_stage"] == "RECOVERY"
        assert failure["error_message_sha256"] == hashlib.sha256(
            b"STATE_MISMATCH:RECOVERY"
        ).hexdigest()
        state900 = json.loads(recovered.layout.state("900").read_bytes())
        assert state900["embedded_public_artifact"] == failure
        assert state900["output_hashes"] == {
            "failure_receipt_bytes": len(recovered.layout.failure_final.read_bytes()),
            "failure_receipt_sha256": hashlib.sha256(
                recovered.layout.failure_final.read_bytes()
            ).hexdigest(),
        }
        assert not recovered.layout.failure_pending.exists()
        assert not recovered.layout.state_pending("900").exists()


@pytest.mark.parametrize("torn_artifact", ["failure_receipt", "state_900"])
def test_every_torn_failure_repair_boundary_recovers_without_exception(
    tmp_path: pathlib.Path, torn_artifact: str,
) -> None:
    raw = _source()

    def prepare(root: pathlib.Path) -> prefix.PrefixLauncher:
        _consume_at_state_000(root, raw)
        launcher = _launcher_existing(root, raw)
        if torn_artifact == "failure_receipt":
            launcher.layout.failure_pending.write_bytes(b"")
            launcher.layout.failure_pending.chmod(0o644)
        else:
            launcher.publish_failure("STATE_MISMATCH", "RECOVERY")
            launcher.layout.state("900").unlink()
            launcher.layout.state_pending("900").write_bytes(b"")
            launcher.layout.state_pending("900").chmod(0o600)
        return launcher

    record_root = tmp_path / f"record-{torn_artifact}"
    prepare(record_root)
    observed: list[str] = []
    assert _launcher_existing(record_root, raw, fault=observed.append).recover() == "PUBLIC_FAILED"
    boundaries = tuple(dict.fromkeys(observed))
    assert any(point.startswith("before_repair_unlink:") for point in boundaries)
    assert any(point.startswith("after_repair_parent_fsync:") for point in boundaries)

    for index, boundary in enumerate(boundaries):
        root = tmp_path / f"{torn_artifact}-repair-{index:03d}"
        prepare(root)
        fired = False

        def fault(point: str, target: str = boundary) -> None:
            nonlocal fired
            if point == target and not fired:
                fired = True
                raise RuntimeError("repair crash")

        with pytest.raises(RuntimeError, match="repair crash"):
            _launcher_existing(root, raw, fault=fault).recover()
        assert fired
        recovered = _launcher_existing(root, raw)
        assert recovered.recover() == "PUBLIC_FAILED"
        assert recovered.recover() == "PUBLIC_FAILED"
        assert not recovered.layout.failure_pending.exists()
        assert not recovered.layout.state_pending("900").exists()


def test_launcher_rejects_open_implementation_map_and_timestamp(tmp_path: pathlib.Path) -> None:
    raw = _source()
    options = dict(
        layout=_layout(tmp_path), required_authorization_sha256="b" * 64,
        expected_source_sha256=hashlib.sha256(raw).hexdigest(), lineage_sha256="a" * 64,
        variant_ids=("v1", "v2"), runtime_identity_sha256="e" * 64,
        created_at_utc="2026-08-12T12:00:00.000000Z",
        prefix_first_month="2023-08", prefix_last_month="2023-09", source_last_month="2023-11",
    )
    with pytest.raises(prefix.PrefixConstructionError, match="implementation hashes"):
        prefix.PrefixLauncher(implementation_hashes={"unexpected": "c" * 64}, **options)
    options["created_at_utc"] = "2026-08-12T12:00:00Z"
    with pytest.raises(prefix.PrefixConstructionError, match="timestamp"):
        prefix.PrefixLauncher(
            implementation_hashes={path: "c" * 64 for path in prefix.IMPLEMENTATION_PATHS}, **options
        )


@pytest.mark.parametrize("ordinal", ["000", "010", "020", "030", "040"])
def test_every_ordinal_rejects_unknown_output_hash_key(tmp_path: pathlib.Path, ordinal: str) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw)
    launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    state_path = launcher.layout.state(ordinal)
    value = json.loads(state_path.read_bytes())
    value["output_hashes"]["unexpected"] = "0" * 64
    state_path.write_bytes(prefix.canonical_json(value))
    with pytest.raises(prefix.PrefixConstructionError, match="ordinal-specific"):
        _launcher_existing(tmp_path, raw).recover()


@pytest.mark.parametrize(
    ("ordinal", "key", "bad_value"),
    [
        ("010", "private_ledger_pending_bytes", True),
        ("020", "private_manifest_bytes", 0),
        ("030", "public_receipt_pending_sha256", "A" * 64),
        ("040", "public_receipt_bytes", -1),
    ],
)
def test_ordinal_specific_types_fail_closed(
    tmp_path: pathlib.Path, ordinal: str, key: str, bad_value: object,
) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw)
    launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    state_path = launcher.layout.state(ordinal)
    value = json.loads(state_path.read_bytes())
    value["output_hashes"][key] = bad_value
    state_path.write_bytes(prefix.canonical_json(value))
    with pytest.raises(prefix.PrefixConstructionError):
        _launcher_existing(tmp_path, raw).recover()


def test_state_010_to_020_cross_hash_mismatch_is_rejected(tmp_path: pathlib.Path) -> None:
    raw = _source()
    launcher = _launcher(
        tmp_path, raw,
        fault=lambda point: (_ for _ in ()).throw(RuntimeError("stop")) if point == "after_state_020" else None,
    )
    with pytest.raises(RuntimeError, match="stop"):
        launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    state020 = launcher.layout.state("020")
    value = json.loads(state020.read_bytes())
    value["output_hashes"]["private_ledger_sha256"] = "0" * 64
    state020.write_bytes(prefix.canonical_json(value))
    recovered = _launcher_existing(tmp_path, raw)
    assert recovered.recover() == "PUBLIC_FAILED"
    assert json.loads(recovered.layout.failure_final.read_bytes())["error_class"] == "STATE_MISMATCH"


@pytest.mark.parametrize("artifact", ["panel", "manifest", "receipt"])
def test_complete_state_reauthenticates_all_final_artifacts(
    tmp_path: pathlib.Path, artifact: str,
) -> None:
    raw = _source()
    launcher = _launcher(tmp_path, raw)
    launcher.launch("b" * 64, lambda: io.BytesIO(raw))
    target = {
        "panel": launcher.layout.panel_final,
        "manifest": launcher.layout.manifest_final,
        "receipt": launcher.layout.receipt_final,
    }[artifact]
    target.write_bytes(target.read_bytes() + b"tamper")
    with pytest.raises(prefix.PrefixConstructionError, match=artifact):
        _launcher_existing(tmp_path, raw).recover()


def test_durable_state_000_pending_is_consumed_and_never_retryable(tmp_path: pathlib.Path) -> None:
    raw = _source()
    pending_name = ".pmo1-phase-b-prefix-v1.state-000.json.pending"

    for index, crash_point in enumerate(
        (f"after_create:{pending_name}", f"after_payload_write:{pending_name}", f"after_file_fsync:{pending_name}")
    ):
        root = tmp_path / str(index)

        def fault(point: str, target: str = crash_point) -> None:
            if point == target:
                raise RuntimeError("synthetic crash")

        launcher = _launcher(root, raw, fault=fault)
        with pytest.raises(RuntimeError, match="synthetic crash"):
            launcher.launch("b" * 64, lambda: io.BytesIO(raw))
        recovered = _launcher_existing(root, raw)
        expected = "CONSUMED_CORRUPT" if crash_point.startswith("after_create:") else "PUBLIC_FAILED"
        assert recovered.recover() == expected
        if expected == "CONSUMED_CORRUPT":
            _assert_consumed_corrupt_terminal(recovered)
        opened = False

        def source_factory():
            nonlocal opened
            opened = True
            return io.BytesIO(raw)

        with pytest.raises(prefix.PrefixConstructionError, match="collision"):
            recovered.launch("b" * 64, source_factory)
        assert not opened


def _prepare_torn_state_000(root: pathlib.Path, raw: bytes, *, final: bool = False) -> prefix.PrefixLauncher:
    launcher = _launcher(root, raw)
    path = launcher.layout.state("000") if final else launcher.layout.state_pending("000")
    path.write_bytes(b"")
    path.chmod(0o600)
    return launcher


def _assert_consumed_corrupt_terminal(launcher: prefix.PrefixLauncher) -> None:
    receipt_raw = launcher.layout.consumed_corrupt_final.read_bytes()
    receipt = json.loads(receipt_raw)
    state_raw = launcher.layout.state("990").read_bytes()
    state = json.loads(state_raw)
    assert set(receipt) == prefix._CONSUMED_CORRUPT_RECEIPT_KEYS
    assert receipt["artifact"] == "PMO1_phase_B_prefix_v1_consumed_corrupt_receipt"
    assert receipt["status"] == "consumed_corrupt"
    assert receipt["authority"] == prefix.AUTHORITY
    assert receipt["disposition"] == "torn_state_000_irrevocably_consumed_no_retry"
    assert receipt["torn_state_000_bytes"] == 0
    assert receipt["torn_state_000_sha256"] == hashlib.sha256(b"").hexdigest()
    assert state["ordinal"] == "990" and state["state"] == "CONSUMED_CORRUPT"
    assert state["created_at_utc"] == prefix.STATE_990_CREATED_AT_UTC
    assert state["embedded_public_artifact"] == receipt
    assert state["predecessor_path"] == receipt["torn_state_000_path"]
    assert state["predecessor_sha256"] == receipt["torn_state_000_sha256"]
    assert state["output_hashes"] == {
        "consumed_corrupt_receipt_bytes": len(receipt_raw),
        "consumed_corrupt_receipt_sha256": hashlib.sha256(receipt_raw).hexdigest(),
        "torn_state_000_bytes": 0,
        "torn_state_000_sha256": hashlib.sha256(b"").hexdigest(),
    }
    assert (launcher.layout.consumed_corrupt_final.stat().st_mode & 0o777) == 0o644
    assert (launcher.layout.state("990").stat().st_mode & 0o777) == 0o600
    assert not launcher.layout.consumed_corrupt_pending.exists()
    assert not launcher.layout.state_pending("990").exists()


@pytest.mark.parametrize("final", [False, True])
def test_torn_state_000_has_authenticated_terminal_artifact(
    tmp_path: pathlib.Path, final: bool,
) -> None:
    raw = _source()
    launcher = _prepare_torn_state_000(tmp_path, raw, final=final)
    assert launcher.recover() == "CONSUMED_CORRUPT"
    assert launcher.recover() == "CONSUMED_CORRUPT"
    _assert_consumed_corrupt_terminal(launcher)


def test_every_consumed_corrupt_publication_boundary_authenticates_terminal(
    tmp_path: pathlib.Path,
) -> None:
    raw = _source()
    record = _prepare_torn_state_000(tmp_path / "record", raw)
    observed: list[str] = []
    record.fault = observed.append
    assert record.recover() == "CONSUMED_CORRUPT"
    boundaries = tuple(dict.fromkeys(observed))
    assert any("consumed-corrupt-receipt" in point for point in boundaries)
    assert any("state-990" in point for point in boundaries)
    assert any(point.startswith("after_file_fsync:") for point in boundaries)
    assert any(point.startswith("after_link:") for point in boundaries)
    assert any(point.startswith("after_pending_unlink:") for point in boundaries)

    for index, boundary in enumerate(boundaries):
        root = tmp_path / f"consumed-corrupt-boundary-{index:03d}"
        launcher = _prepare_torn_state_000(root, raw)
        fired = False

        def fault(point: str, target: str = boundary) -> None:
            nonlocal fired
            if point == target and not fired:
                fired = True
                raise RuntimeError("consumed-corrupt publication crash")

        launcher.fault = fault
        with pytest.raises(RuntimeError, match="consumed-corrupt publication crash"):
            launcher.recover()
        assert fired
        recovered = _launcher_existing(root, raw)
        assert recovered.recover() == "CONSUMED_CORRUPT"
        assert recovered.recover() == "CONSUMED_CORRUPT"
        _assert_consumed_corrupt_terminal(recovered)


@pytest.mark.parametrize("mutation", ["receipt_bytes", "state_hash", "evidence", "receipt_mode", "state_mode"])
def test_consumed_corrupt_terminal_mutations_fail_authentication(
    tmp_path: pathlib.Path, mutation: str,
) -> None:
    raw = _source()
    launcher = _prepare_torn_state_000(tmp_path, raw)
    assert launcher.recover() == "CONSUMED_CORRUPT"
    if mutation == "receipt_bytes":
        launcher.layout.consumed_corrupt_final.write_bytes(b"{}\n")
    elif mutation == "state_hash":
        state = json.loads(launcher.layout.state("990").read_bytes())
        state["output_hashes"]["consumed_corrupt_receipt_sha256"] = "0" * 64
        launcher.layout.state("990").write_bytes(prefix.canonical_json(state))
    elif mutation == "evidence":
        launcher.layout.state_pending("000").write_bytes(b"mutated")
    elif mutation == "receipt_mode":
        launcher.layout.consumed_corrupt_final.chmod(0o600)
    else:
        launcher.layout.state("990").chmod(0o644)
    with pytest.raises(prefix.PrefixConstructionError):
        launcher.recover()


def _state990_expected(
    launcher: prefix.PrefixLauncher,
) -> tuple[bytes, bytes]:
    evidence = launcher.layout.state_pending("000")
    if not evidence.exists():
        evidence = launcher.layout.state("000")
    torn = evidence.read_bytes()
    receipt = launcher._consumed_corrupt_receipt(evidence, torn)
    state = launcher._consumed_corrupt_state(evidence, torn, receipt)
    return receipt, state


@pytest.mark.parametrize("artifact", ["receipt", "state"])
def test_state990_accepts_every_exact_proper_prefix_length(
    tmp_path: pathlib.Path, artifact: str,
) -> None:
    raw = _source()
    probe = _prepare_torn_state_000(tmp_path / f"{artifact}-probe", raw)
    probe_receipt, probe_state = _state990_expected(probe)
    maximum = len(probe_receipt if artifact == "receipt" else probe_state)
    for length in range(maximum):
        launcher = _prepare_torn_state_000(tmp_path / f"{artifact}-{length:04d}", raw)
        receipt, state = _state990_expected(launcher)
        expected = receipt if artifact == "receipt" else state
        if length >= len(expected):
            continue
        pending = (
            launcher.layout.consumed_corrupt_pending
            if artifact == "receipt"
            else launcher.layout.state_pending("990")
        )
        pending.write_bytes(expected[:length])
        pending.chmod(0o644 if artifact == "receipt" else 0o600)
        assert launcher.recover() == "CONSUMED_CORRUPT"
        _assert_consumed_corrupt_terminal(launcher)


@pytest.mark.parametrize("artifact", ["receipt", "state"])
@pytest.mark.parametrize(
    "mutation", ["bit_flip", "divergent_prefix", "suffix", "same_length", "overlong", "canonical"],
)
def test_state990_rejects_every_non_prefix_pending_class(
    tmp_path: pathlib.Path, artifact: str, mutation: str,
) -> None:
    raw = _source()
    launcher = _prepare_torn_state_000(tmp_path, raw)
    receipt, state = _state990_expected(launcher)
    expected = receipt if artifact == "receipt" else state
    if mutation == "bit_flip":
        candidate = bytes([expected[0] ^ 1]) + expected[1:8]
    elif mutation == "divergent_prefix":
        candidate = expected[:8] + bytes([expected[8] ^ 1])
    elif mutation == "suffix":
        candidate = expected[:8] + b"suffix"
    elif mutation == "same_length":
        candidate = expected[:-1] + bytes([expected[-1] ^ 1])
    elif mutation == "overlong":
        candidate = expected + b"x"
    else:
        candidate = prefix.canonical_json({"alternate": True})
    pending = (
        launcher.layout.consumed_corrupt_pending
        if artifact == "receipt"
        else launcher.layout.state_pending("990")
    )
    pending.write_bytes(candidate)
    pending.chmod(0o644 if artifact == "receipt" else 0o600)
    with pytest.raises(prefix.PrefixConstructionError, match="pending conflict"):
        launcher.recover()


@pytest.mark.parametrize("artifact", ["receipt", "state"])
def test_state990_matching_final_removes_only_matching_pending(
    tmp_path: pathlib.Path, artifact: str,
) -> None:
    raw = _source()
    launcher = _prepare_torn_state_000(tmp_path, raw)
    assert launcher.recover() == "CONSUMED_CORRUPT"
    final = (
        launcher.layout.consumed_corrupt_final
        if artifact == "receipt"
        else launcher.layout.state("990")
    )
    pending = (
        launcher.layout.consumed_corrupt_pending
        if artifact == "receipt"
        else launcher.layout.state_pending("990")
    )
    pending.write_bytes(final.read_bytes())
    pending.chmod(0o644 if artifact == "receipt" else 0o600)
    assert launcher.recover() == "CONSUMED_CORRUPT"
    assert not pending.exists()
    pending.write_bytes(final.read_bytes()[:-1])
    pending.chmod(0o644 if artifact == "receipt" else 0o600)
    with pytest.raises(prefix.PrefixConstructionError, match="pending conflict"):
        launcher.recover()


@pytest.mark.parametrize("artifact", ["receipt", "state"])
@pytest.mark.parametrize(
    "boundary", ["after_repair_unlink", "after_repair_parent_fsync"],
)
def test_state990_proper_prefix_repair_crashes_recover_exactly(
    tmp_path: pathlib.Path, artifact: str, boundary: str,
) -> None:
    raw = _source()
    launcher = _prepare_torn_state_000(tmp_path, raw)
    receipt, state = _state990_expected(launcher)
    expected = receipt if artifact == "receipt" else state
    pending = (
        launcher.layout.consumed_corrupt_pending
        if artifact == "receipt"
        else launcher.layout.state_pending("990")
    )
    pending.write_bytes(expected[: max(1, len(expected) // 2)])
    pending.chmod(0o644 if artifact == "receipt" else 0o600)

    def fault(point: str) -> None:
        if point == f"{boundary}:{pending.name}":
            raise RuntimeError("repair crash")

    launcher.fault = fault
    with pytest.raises(RuntimeError, match="repair crash"):
        launcher.recover()
    recovered = _launcher_existing(tmp_path, raw)
    assert recovered.recover() == "CONSUMED_CORRUPT"
    _assert_consumed_corrupt_terminal(recovered)


def test_state990_wrong_fixed_timestamp_and_later_state_coexistence_fail(
    tmp_path: pathlib.Path,
) -> None:
    raw = _source()
    launcher = _prepare_torn_state_000(tmp_path / "timestamp", raw)
    assert launcher.recover() == "CONSUMED_CORRUPT"
    state_path = launcher.layout.state("990")
    value = json.loads(state_path.read_bytes())
    value["created_at_utc"] = "2026-08-13T00:00:00.000000Z"
    state_path.write_bytes(prefix.canonical_json(value))
    with pytest.raises(prefix.PrefixConstructionError, match="timestamp|collision"):
        launcher.recover()

    coexist = _prepare_torn_state_000(tmp_path / "coexist", raw)
    assert coexist.recover() == "CONSUMED_CORRUPT"
    coexist.layout.state("010").write_bytes(b"synthetic coexistence")
    coexist.layout.state("010").chmod(0o600)
    with pytest.raises(prefix.PrefixConstructionError, match="coexists"):
        coexist.recover()


def test_every_success_publication_boundary_recovers_deterministically(tmp_path: pathlib.Path) -> None:
    raw = _source()
    observed: list[str] = []
    recorder = _launcher(tmp_path / "record", raw, fault=observed.append)
    recorder.launch("b" * 64, lambda: io.BytesIO(raw))
    boundaries = tuple(dict.fromkeys(observed))
    assert any(point.startswith("after_file_fsync:") for point in boundaries)
    assert any(point.startswith("after_link:") for point in boundaries)
    assert any(point.startswith("after_pending_unlink:") for point in boundaries)

    for index, boundary in enumerate(boundaries):
        root = tmp_path / f"boundary-{index:03d}"
        fired = False

        def fault(point: str, target: str = boundary) -> None:
            nonlocal fired
            if point == target and not fired:
                fired = True
                raise RuntimeError("boundary crash")

        launcher = _launcher(root, raw, fault=fault)
        with pytest.raises(RuntimeError, match="boundary crash"):
            launcher.launch("b" * 64, lambda: io.BytesIO(raw))
        assert fired
        recovered = _launcher_existing(root, raw)
        status = recovered.recover()
        if boundary.startswith("before_create:.pmo1-phase-b-prefix-v1.state-000"):
            assert status == "FRESH"
            continue
        assert status in {"PUBLIC_COMPLETE", "PUBLIC_FAILED", "CONSUMED_CORRUPT"}
        opened = False

        def source_factory():
            nonlocal opened
            opened = True
            return io.BytesIO(raw)

        with pytest.raises(prefix.PrefixConstructionError, match="collision"):
            recovered.launch("b" * 64, source_factory)
        assert not opened
