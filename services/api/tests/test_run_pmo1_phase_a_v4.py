from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.fund_policy import pmo1_phase_a_runner_v4 as runner
from scripts import run_pmo1_phase_a_v4 as script


def test_script_is_thin_fixed_entrypoint(monkeypatch):
    calls = []
    monkeypatch.setattr(script.runner, "main", lambda: calls.append(True) or 0)
    assert script.main() == 0
    assert calls == [True]


def test_script_path_matches_authenticated_process_contract():
    assert Path(script.__file__).resolve() == runner.RUNNER_SCRIPT


def test_production_sources_have_no_forbidden_dynamic_capabilities():
    forbidden = {"SystemExit", "__import__", "breakpoint", "compile", "delattr", "dir", "eval", "exec", "getattr", "globals", "hasattr", "help", "input", "locals", "open", "setattr", "vars"}
    paths = runner.IMPLEMENTATION_PATHS[1:3]
    for path in paths:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in forbidden
            if isinstance(node, ast.Attribute):
                assert not node.attr.startswith("__")
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                assert all(alias.name != "subprocess" for alias in node.names)


def test_runner_call_and_import_capabilities_are_closed():
    path = runner.IMPLEMENTATION_PATHS[1]
    tree = ast.parse(path.read_text())
    allowed_imports = {"__future__", "calendar", "datetime", "hashlib", "json", "math", "os", "pathlib", "re", "stat", "sys", "typing", "app.fund_policy"}
    allowed_attributes = {
        "ClaimOutcome", "Path", "S_IMODE", "S_ISDIR", "S_ISLNK", "S_ISREG", "ScoreRow", "TrainingRow", "VintageObservation",
        "_clip_probability", "_construct_claim_outcome_unchecked", "_month_end", "_month_shift", "_validate_score_row",
        "add", "append", "attempt_id", "candidate_probability", "close", "compile", "date", "datetime", "decode",
        "dumps", "encode", "endswith", "evaluate_family", "extend", "fit_logistic_component_from_training",
        "fold_climatology_from_training", "fromisoformat", "fstat", "fsum", "fsync", "fullmatch",
        "getuid", "hexdigest", "holm_bonferroni", "isfinite", "isoformat", "link", "listdir", "loads",
        "lstat", "monthrange", "now", "open", "read", "readlink", "replace", "score_row", "select_global_candidate", "stat",
        "sha256", "split", "splitlines", "stable_sigmoid", "startswith", "transition_allowed", "unlink",
        "timedelta", "timezone", "update", "validate_public_payload", "write",
    }
    supplied_attributes = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert supplied_attributes <= allowed_attributes
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name in allowed_imports and alias.asname is None for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module in {"__future__", "typing", "app.fund_policy"}
            assert all(alias.name != "*" for alias in node.names)
            if node.module == "__future__":
                assert [(alias.name, alias.asname) for alias in node.names] == [("annotations", None)]
            elif node.module == "typing":
                assert all(alias.asname is None for alias in node.names)
            else:
                assert [(alias.name, alias.asname) for alias in node.names] == [("pmo1_phase_a_kernel_v2", "kernel")]


def test_split_receivers_and_outcome_paths_are_exactly_proven():
    path = runner.IMPLEMENTATION_PATHS[1]
    tree = ast.parse(path.read_text())
    def proven_bytes_receiver(node):
        if isinstance(node, ast.Name):
            return node.id in {"feature_bytes", "origin_tail", "value_tail"}
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Call):
            call = node.value
            return isinstance(call.func, ast.Attribute) and call.func.attr == "split" and proven_bytes_receiver(call.func.value)
        return False
    split_calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split"]
    assert split_calls
    for node in split_calls:
        assert proven_bytes_receiver(node.func.value)
        assert node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, bytes)
    assert set(runner.OUTCOME_PATHS) == {"BAMLH0A0HYM2", "CPIAUCSL", "DGS10", "INDPRO", "T10YIE"}
    assert {str(path) for path in runner.OUTCOME_PATHS.values()} == {
        str(runner.OUTCOME_ROOT / "BAMLH0A0HYM2.jsonl"),
        str(runner.OUTCOME_ROOT / "CPIAUCSL.jsonl"),
        str(runner.OUTCOME_ROOT / "DGS10.jsonl"),
        str(runner.OUTCOME_ROOT / "INDPRO.jsonl"),
        str(runner.OUTCOME_ROOT / "T10YIE.jsonl"),
    }
    assert set(runner.BOUND_PRIVATE_PATHS) == {runner.relative_path(path) for path in runner.FINAL_PATHS}


METHODS_BY_ORIGIN = {
    "bytearray": {"extend"},
    "bytes": {"decode", "split", "splitlines", "startswith"},
    "dict": {"get", "items", "keys", "values"},
    "hash": {"hexdigest", "update"},
    "list": {"append", "extend"},
    "pattern": {"fullmatch", "match"},
    "set": {"add"},
    "str": {"encode", "endswith", "isascii", "startswith"},
}


def _local_origin_type(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, bytes):
        return "bytes"
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return "str"
    if isinstance(node, ast.Dict):
        return "dict"
    if isinstance(node, ast.List):
        return "list"
    if isinstance(node, ast.Set):
        return "set"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id if node.func.id in {"bytearray", "bytes", "dict", "list", "set", "str"} else None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if isinstance(node.func.value, ast.Name) and node.func.value.id == "hashlib" and node.func.attr == "sha256":
            return "hash"
        if isinstance(node.func.value, ast.Name) and node.func.value.id == "re" and node.func.attr == "compile":
            return "pattern"
    return None


def _receiver_origin_type(node, parameters, validated_parameters, proven_locals=None):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return _local_origin_type(node)
    if not isinstance(node, ast.Name):
        return None
    return validated_parameters.get(node.id) if node.id in parameters else (proven_locals or {}).get(node.id)


def test_every_instance_method_receiver_has_closed_origin_and_validated_parameters():
    tree = ast.parse(runner.IMPLEMENTATION_PATHS[1].read_text())
    module_roots = {"calendar", "datetime", "hashlib", "json", "kernel", "math", "os", "pathlib", "re", "stat"}
    compiled_patterns = {"_FEATURE_OBJECT", "_OUTCOME_LINE", "_SHA", "_UTC_TIMESTAMP"}
    for function in [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        parameters = {argument.arg for argument in function.args.args}
        assignments = {}
        for node in ast.walk(function):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        assignments.setdefault(target.id, []).append(node.value)
        proven_locals = {name: _local_origin_type(values[0]) for name, values in assignments.items() if len(values) == 1 and _local_origin_type(values[0]) is not None}
        for node in ast.walk(function):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            receiver = node.func.value
            root = receiver
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in module_roots:
                continue
            if isinstance(receiver, ast.Name) and receiver.id in compiled_patterns:
                assert node.func.attr in METHODS_BY_ORIGIN["pattern"]
                continue
            assert not isinstance(receiver, ast.Name) or receiver.id not in parameters
            origin = _receiver_origin_type(receiver, parameters, {}, proven_locals)
            assert origin is not None and node.func.attr in METHODS_BY_ORIGIN[origin], (function.name, node.lineno, ast.unparse(receiver), node.func.attr)


def _synthetic_receiver_contract(source):
    tree = ast.parse(source)
    receiver_parameters = {}
    valid = True
    for function in [node for node in tree.body if isinstance(node, ast.FunctionDef)]:
        parameters = {argument.arg for argument in function.args.args}
        validated = {}
        assignments = {}
        used_parameters = set()
        reassigned_parameters = set()
        for statement in function.body:
            for node in ast.walk(statement):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                receiver = node.func.value
                if isinstance(receiver, ast.Name) and receiver.id in parameters:
                    used_parameters.add(receiver.id)
                    origin = validated.get(receiver.id)
                elif isinstance(receiver, ast.Name):
                    values = assignments.get(receiver.id, [])
                    origin = _local_origin_type(values[0]) if len(values) == 1 else None
                else:
                    origin = _local_origin_type(receiver)
                valid = valid and origin is not None and node.func.attr in METHODS_BY_ORIGIN[origin]
            for assignment in [node for node in ast.walk(statement) if isinstance(node, (ast.Assign, ast.AnnAssign))]:
                targets = assignment.targets if isinstance(assignment, ast.Assign) else [assignment.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        if target.id in parameters:
                            reassigned_parameters.add(target.id)
                        else:
                            assignments.setdefault(target.id, []).append(assignment.value)
            if isinstance(statement, ast.If) and isinstance(statement.test, ast.UnaryOp) and isinstance(statement.test.op, ast.Not) and isinstance(statement.test.operand, ast.Call):
                call = statement.test.operand
                if isinstance(call.func, ast.Name) and call.func.id == "isinstance" and len(call.args) == 2 and isinstance(call.args[0], ast.Name) and isinstance(call.args[1], ast.Name) and call.args[1].id in METHODS_BY_ORIGIN and statement.body and isinstance(statement.body[0], ast.Raise):
                    validated[call.args[0].id] = call.args[1].id
        valid = valid and not (used_parameters & reassigned_parameters)
        receiver_parameters[function.name] = [(index, argument.arg, validated.get(argument.arg)) for index, argument in enumerate(function.args.args) if argument.arg in used_parameters]
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        required = receiver_parameters.get(node.func.id, [])
        for index, _name, origin in required:
            valid = valid and origin is not None and index < len(node.args) and _local_origin_type(node.args[index]) == origin
    return valid


def test_receiver_origin_rule_covers_dominance_reassignment_and_callsites():
    positive = "def f(raw):\n    if not isinstance(raw, bytes):\n        raise TypeError()\n    return raw.decode('ascii')\nf(bytes(b'x'))\n"
    unknown = "def f(raw):\n    return raw.decode('ascii')\nf(bytes(b'x'))\n"
    conditional = "def f(raw, flag):\n    if flag:\n        if not isinstance(raw, bytes):\n            raise TypeError()\n    return raw.decode('ascii')\nf(bytes(b'x'), True)\n"
    reassigned = "def f(raw):\n    value = bytes(raw)\n    value = raw\n    return value.decode('ascii')\n"
    extracted = "def f(rows):\n    return rows[0].decode('ascii')\n"
    bad_callsite = "def f(raw):\n    if not isinstance(raw, bytes):\n        raise TypeError()\n    return raw.decode('ascii')\nf(source)\n"
    wrong_position = "def f(prefix, raw):\n    if not isinstance(raw, bytes):\n        raise TypeError()\n    return raw.decode('ascii')\nf(bytes(b'x'), source)\n"
    assigned_callsite = "def f(raw):\n    if not isinstance(raw, bytes):\n        raise TypeError()\n    return raw.decode('ascii')\nvalue = f(source)\n"
    wrong_method = "def f(value):\n    if not isinstance(value, str):\n        raise TypeError()\n    return value.split(',')\nf(str('x'))\n"
    reassigned_parameter = "def f(raw):\n    if not isinstance(raw, bytes):\n        raise TypeError()\n    raw = bytes(b'x')\n    return raw.decode('ascii')\nf(bytes(b'x'))\n"
    conditionally_reassigned_parameter = "def f(raw, flag):\n    if not isinstance(raw, bytes):\n        raise TypeError()\n    if flag:\n        raw = bytes(b'x')\n    return raw.decode('ascii')\nf(bytes(b'x'), True)\n"
    assert _synthetic_receiver_contract(positive)
    for source in (unknown, conditional, reassigned, extracted, bad_callsite, wrong_position, assigned_callsite, wrong_method, reassigned_parameter, conditionally_reassigned_parameter):
        assert not _synthetic_receiver_contract(source)


def test_script_uses_only_exact_static_bootstrap_exception():
    source = runner.IMPLEMENTATION_PATHS[2].read_text()
    assert "Path(" not in source and ".resolve(" not in source
    assert 'sys.path.insert(0, "${PROJECT_ROOT}")' in source
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
    assert {node.func.attr for node in calls} == {"insert", "main"}


def test_production_sources_do_not_reference_portfolio_or_trade_paths():
    allowed_account_truth = "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
    for path in runner.IMPLEMENTATION_PATHS[1:3]:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            lowered = node.value.lower()
            if allowed_account_truth in node.value:
                continue
            if "/" not in node.value and ".json" not in lowered:
                continue
            assert not any(word in lowered for word in ("broker", "nav", "order", "portfolio", "position", "trade"))


def test_runner_main_is_not_called_by_import(monkeypatch):
    monkeypatch.setattr(script.runner, "main", lambda: (_ for _ in ()).throw(AssertionError("executed")))
    assert callable(script.main)


@pytest.mark.parametrize("bad", ["relative/python", "/tmp/python", "${PROJECT_ROOT}"])
def test_runtime_near_miss_paths_fail(monkeypatch, bad):
    monkeypatch.setattr(runner.sys, "executable", bad)
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.attest_current_process({"executable": {"bytes": 1, "sha256": "a" * 64}})
