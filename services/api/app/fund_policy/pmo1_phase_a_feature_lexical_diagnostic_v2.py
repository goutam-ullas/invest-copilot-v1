"""Value-blind lexical diagnostic for the consumed PMO1 Phase A v2 attempt."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import stat
from collections import Counter
from typing import Mapping


class PMO1FeatureLexicalDiagnosticError(RuntimeError):
    pass


FIELDS = (
    "component_identity_hash", "module_id", "origin", "reference_period",
    "status", "value",
)
TOKEN_TYPES = ("ARRAY", "FALSE", "NULL", "NUMBER", "OBJECT", "STRING", "TRUE")
PREDICATES = (
    "top_level_array_and_object_boundaries_valid", "exact_field_set",
    "exact_current_field_order", "duplicate_field_names_absent",
    "intertoken_whitespace_absent", "module_id_is_allowed_string_lexeme",
    "origin_is_ISO_date_string_lexeme",
    "reference_period_is_null_or_two_ISO_date_string_lexemes",
    "status_is_AVAILABLE_or_ABSTAIN_string_lexeme",
    "value_is_null_or_canonical_decimal_string_lexeme",
    "component_identity_hash_is_null_or_lowercase_SHA256_string_lexeme",
    "current_full_object_regex_matches",
)
PUNCTUATION_CLASSES = ("CURRENT_EXACT", "OTHER", "VALID_JSON_WITH_OPTIONAL_ASCII_WHITESPACE")
MAX_INPUT_BYTES = 33_554_432
MAX_OBJECTS = 2_000
MAX_OBJECT_BYTES = 16_384
MAX_DEPTH = 4

_FIELD_BYTES = {name.encode("ascii"): name for name in FIELDS}
_STRING = rb'"(?:[\x20-\x21\x23-\x5b\x5d-\x7e]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"'
_CURRENT_OBJECT = re.compile(
    rb'\{"component_identity_hash":(?:null|"[0-9a-f]{64}"),'
    rb'"module_id":"(?:M_growth_INDPRO|M_inflation_CPI|M_credit_HYOAS|M_real_yield)",'
    rb'"origin":"[0-9]{4}-[0-9]{2}-[0-9]{2}",'
    rb'"reference_period":(?:null|\[[1-9][0-9]{0,3},(?:[1-9]|1[0-2])\]),'
    rb'"status":"(?:ABSTAIN|AVAILABLE)",'
    rb'"value":(?:null|"(?:0|-?[1-9][0-9]*(?:\.[0-9]*[1-9])?|-?0\.[0-9]*[1-9])")\}'
)
_MODULE = re.compile(rb'"(?:M_growth_INDPRO|M_inflation_CPI|M_credit_HYOAS|M_real_yield)"')
_DATE = re.compile(rb'"[0-9]{4}-[0-9]{2}-[0-9]{2}"')
_REFERENCE = re.compile(rb'(?:null|\[' + _DATE.pattern + rb',' + _DATE.pattern + rb'\])')
_STATUS = re.compile(rb'"(?:AVAILABLE|ABSTAIN)"')
_DECIMAL = re.compile(rb'(?:null|"(?:0|-?[1-9][0-9]*(?:\.[0-9]*[1-9])?|-?0\.[0-9]*[1-9])")')
_HASH = re.compile(rb'(?:null|"[0-9a-f]{64}")')
_NUMBER = re.compile(rb'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')
_HEX = frozenset(b"0123456789abcdefABCDEF")


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _skip_ws(raw: bytes, index: int) -> int:
    while index < len(raw) and raw[index] in b" \t\r\n":
        index += 1
    return index


def _quoted_end(raw: bytes, index: int) -> int:
    if index >= len(raw) or raw[index] != 34:
        raise PMO1FeatureLexicalDiagnosticError("string boundary differs")
    index += 1
    while index < len(raw):
        byte = raw[index]
        if byte == 92:
            if index + 1 >= len(raw):
                raise PMO1FeatureLexicalDiagnosticError("string escape is incomplete")
            escaped = raw[index + 1]
            if escaped in b'"\\/bfnrt':
                index += 2
                continue
            if escaped != 117 or index + 5 >= len(raw) or any(item not in _HEX for item in raw[index + 2:index + 6]):
                raise PMO1FeatureLexicalDiagnosticError("string escape differs")
            index += 6
            continue
        if byte == 34:
            return index + 1
        if byte < 0x20:
            raise PMO1FeatureLexicalDiagnosticError("string control differs")
        index += 1
    raise PMO1FeatureLexicalDiagnosticError("string is incomplete")


def _value_end(raw: bytes, index: int, depth: int = 0) -> int:
    index = _skip_ws(raw, index)
    if index >= len(raw):
        raise PMO1FeatureLexicalDiagnosticError("value is absent")
    if raw[index] == 34:
        return _quoted_end(raw, index)
    if raw[index] in (91, 123):
        if depth >= MAX_DEPTH:
            raise PMO1FeatureLexicalDiagnosticError("value depth exceeds limit")
        opening = raw[index]
        closing = 93 if opening == 91 else 125
        index = _skip_ws(raw, index + 1)
        if index < len(raw) and raw[index] == closing:
            return index + 1
        while True:
            if opening == 123:
                index = _quoted_end(raw, index)
                index = _skip_ws(raw, index)
                if index >= len(raw) or raw[index] != 58:
                    raise PMO1FeatureLexicalDiagnosticError("nested object colon differs")
                index = _skip_ws(raw, index + 1)
            index = _value_end(raw, index, depth + 1)
            index = _skip_ws(raw, index)
            if index < len(raw) and raw[index] == closing:
                return index + 1
            if index >= len(raw) or raw[index] != 44:
                raise PMO1FeatureLexicalDiagnosticError("nested separator differs")
            index = _skip_ws(raw, index + 1)
    end = index
    while end < len(raw) and raw[end] not in b",]} \t\r\n":
        end += 1
    token = raw[index:end]
    if token not in {b"null", b"true", b"false"} and _NUMBER.fullmatch(token) is None:
        raise PMO1FeatureLexicalDiagnosticError("scalar token differs")
    return end


def _array_objects(raw: bytes) -> list[bytes]:
    if not isinstance(raw, bytes) or len(raw) > MAX_INPUT_BYTES:
        raise PMO1FeatureLexicalDiagnosticError("feature input limit differs")
    try:
        raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise PMO1FeatureLexicalDiagnosticError("feature input must be ASCII") from exc
    index = _skip_ws(raw, 0)
    if index >= len(raw) or raw[index] != 91:
        raise PMO1FeatureLexicalDiagnosticError("top-level array differs")
    index += 1
    objects: list[bytes] = []
    while True:
        index = _skip_ws(raw, index)
        if index < len(raw) and raw[index] == 93:
            index = _skip_ws(raw, index + 1)
            if index != len(raw):
                raise PMO1FeatureLexicalDiagnosticError("top-level trailing bytes differ")
            return objects
        if index >= len(raw) or raw[index] != 123:
            raise PMO1FeatureLexicalDiagnosticError("object boundary differs")
        end = _value_end(raw, index)
        object_raw = raw[index:end]
        if len(object_raw) > MAX_OBJECT_BYTES:
            raise PMO1FeatureLexicalDiagnosticError("object exceeds limit")
        objects.append(object_raw)
        if len(objects) > MAX_OBJECTS:
            raise PMO1FeatureLexicalDiagnosticError("object count exceeds limit")
        index = _skip_ws(raw, end)
        if index < len(raw) and raw[index] == 93:
            continue
        if index >= len(raw) or raw[index] != 44:
            raise PMO1FeatureLexicalDiagnosticError("array separator differs")
        index = _skip_ws(raw, index + 1)
        if index >= len(raw) or raw[index] != 123:
            raise PMO1FeatureLexicalDiagnosticError("object required after array separator")


def _members(raw: bytes) -> tuple[list[str | None], dict[str, bytes], bool, bool]:
    index = _skip_ws(raw, 0)
    if index >= len(raw) or raw[index] != 123:
        raise PMO1FeatureLexicalDiagnosticError("object start differs")
    index += 1
    names: list[str | None] = []
    values: dict[str, bytes] = {}
    duplicate = False
    while True:
        index = _skip_ws(raw, index)
        if index < len(raw) and raw[index] == 125:
            index = _skip_ws(raw, index + 1)
            if index != len(raw):
                raise PMO1FeatureLexicalDiagnosticError("object trailing bytes differ")
            return names, values, duplicate, not any(byte in b" \t\r\n" for byte in raw)
        name_end = _quoted_end(raw, index)
        name_raw = raw[index + 1:name_end - 1]
        name = _FIELD_BYTES.get(name_raw)
        names.append(name)
        index = _skip_ws(raw, name_end)
        if index >= len(raw) or raw[index] != 58:
            raise PMO1FeatureLexicalDiagnosticError("member colon differs")
        start = _skip_ws(raw, index + 1)
        end = _value_end(raw, start)
        if name is not None:
            if name in values:
                duplicate = True
            else:
                values[name] = raw[start:end]
        index = _skip_ws(raw, end)
        if index < len(raw) and raw[index] == 125:
            continue
        if index >= len(raw) or raw[index] != 44:
            raise PMO1FeatureLexicalDiagnosticError("member separator differs")
        index += 1


def _token_type(raw: bytes) -> str:
    if raw.startswith(b'"'):
        return "STRING"
    if raw.startswith(b"["):
        return "ARRAY"
    if raw.startswith(b"{"):
        return "OBJECT"
    if raw == b"null":
        return "NULL"
    if raw == b"true":
        return "TRUE"
    if raw == b"false":
        return "FALSE"
    return "NUMBER"


def diagnose(raw: bytes) -> dict[str, object]:
    objects = _array_objects(raw)
    predicate_counts = {name: {"fail": 0, "pass": 0} for name in PREDICATES}
    type_counts = {field: {token: 0 for token in TOKEN_TYPES} for field in FIELDS}
    punctuation = {name: 0 for name in PUNCTUATION_CLASSES}
    contract_matches = 0
    for object_raw in objects:
        try:
            names, values, duplicate, no_ws = _members(object_raw)
            structural = True
        except PMO1FeatureLexicalDiagnosticError:
            names, values, duplicate, no_ws, structural = [], {}, False, False, False
        checks = {
            "top_level_array_and_object_boundaries_valid": structural,
            "exact_field_set": structural and len(names) == len(FIELDS) and set(names) == set(FIELDS),
            "exact_current_field_order": structural and tuple(names) == FIELDS,
            "duplicate_field_names_absent": structural and not duplicate,
            "intertoken_whitespace_absent": structural and no_ws,
            "module_id_is_allowed_string_lexeme": _MODULE.fullmatch(values.get("module_id", b"")) is not None,
            "origin_is_ISO_date_string_lexeme": _DATE.fullmatch(values.get("origin", b"")) is not None,
            "reference_period_is_null_or_two_ISO_date_string_lexemes": _REFERENCE.fullmatch(values.get("reference_period", b"")) is not None,
            "status_is_AVAILABLE_or_ABSTAIN_string_lexeme": _STATUS.fullmatch(values.get("status", b"")) is not None,
            "value_is_null_or_canonical_decimal_string_lexeme": _DECIMAL.fullmatch(values.get("value", b"")) is not None,
            "component_identity_hash_is_null_or_lowercase_SHA256_string_lexeme": _HASH.fullmatch(values.get("component_identity_hash", b"")) is not None,
            "current_full_object_regex_matches": _CURRENT_OBJECT.fullmatch(object_raw) is not None,
        }
        for name, passed in checks.items():
            predicate_counts[name]["pass" if passed else "fail"] += 1
        contract_matches += int(checks["current_full_object_regex_matches"])
        for field, token in values.items():
            type_counts[field][_token_type(token)] += 1
        if checks["current_full_object_regex_matches"]:
            punctuation["CURRENT_EXACT"] += 1
        elif structural and not no_ws:
            punctuation["VALID_JSON_WITH_OPTIONAL_ASCII_WHITESPACE"] += 1
        else:
            punctuation["OTHER"] += 1
    return {
        "array_object_count": len(objects),
        "objects_matching_current_contract": contract_matches,
        "objects_not_matching_current_contract": len(objects) - contract_matches,
        "per_fixed_field_token_type_counts": type_counts,
        "per_invariant_pass_and_fail_counts": predicate_counts,
        "punctuation_class_counts": punctuation,
    }


def read_bound(path: pathlib.Path, *, mode: int, maximum: int, expected_sha256: str) -> bytes:
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != mode or before.st_nlink != 1 or before.st_size > maximum:
            raise PMO1FeatureLexicalDiagnosticError("bound file identity differs")
        chunks = bytearray()
        while chunk := os.read(descriptor, min(1_048_576, maximum + 1 - len(chunks))):
            chunks.extend(chunk)
            if len(chunks) > maximum:
                raise PMO1FeatureLexicalDiagnosticError("bound file exceeds limit")
        after = os.fstat(descriptor)
        path_after = os.lstat(path)
        identity = lambda value: (value.st_dev, value.st_ino, stat.S_IMODE(value.st_mode), value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
        raw = bytes(chunks)
        if identity(before) != identity(after) or identity(after) != identity(path_after) or sha256(raw) != expected_sha256:
            raise PMO1FeatureLexicalDiagnosticError("bound file authentication differs")
        return raw
    finally:
        os.close(descriptor)


def validate_aggregate(value: Mapping[str, object]) -> None:
    expected = {
        "array_object_count", "objects_matching_current_contract",
        "objects_not_matching_current_contract", "per_fixed_field_token_type_counts",
        "per_invariant_pass_and_fail_counts", "punctuation_class_counts",
    }
    if set(value) != expected:
        raise PMO1FeatureLexicalDiagnosticError("aggregate keys differ")
    count = value["array_object_count"]
    if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= MAX_OBJECTS:
        raise PMO1FeatureLexicalDiagnosticError("aggregate count differs")
    if value["objects_matching_current_contract"] + value["objects_not_matching_current_contract"] != count:
        raise PMO1FeatureLexicalDiagnosticError("aggregate partition differs")
    predicates, types, punctuation = value["per_invariant_pass_and_fail_counts"], value["per_fixed_field_token_type_counts"], value["punctuation_class_counts"]
    if not isinstance(predicates, Mapping) or set(predicates) != set(PREDICATES):
        raise PMO1FeatureLexicalDiagnosticError("predicate aggregate differs")
    if any(set(item) != {"fail", "pass"} or item["fail"] + item["pass"] != count for item in predicates.values()):
        raise PMO1FeatureLexicalDiagnosticError("predicate partition differs")
    if not isinstance(types, Mapping) or set(types) != set(FIELDS) or any(set(item) != set(TOKEN_TYPES) for item in types.values()):
        raise PMO1FeatureLexicalDiagnosticError("type aggregate differs")
    if not isinstance(punctuation, Mapping) or set(punctuation) != set(PUNCTUATION_CLASSES) or sum(punctuation.values()) != count:
        raise PMO1FeatureLexicalDiagnosticError("punctuation aggregate differs")
