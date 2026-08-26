"""The Lead Analyst system prompt must be a non-empty string.

Regression: 7ebef29a ("Make the LA prompt describe the behaviour that actually
runs") inserted module-level constants into the middle of
`_build_system_prompt`, which stranded its `return` as unreachable code at the
bottom of a different function. The builder then fell off the end and returned
None, so every run sent `system=[{"type":"text","text":None}]` and the API
rejected it with 400 `system.0.text: Input should be a valid string`.

Nothing caught it: the annotation still said `-> str`, the module imported
cleanly, and the orphaned return parsed fine. Only a live call failed — which
is why this asserts on the returned value, not on the signature.
"""
from __future__ import annotations

import ast
import pathlib

import pytest

from app.engines.lead_analyst import _build_system_prompt, _view_derivation_section


def _prompt(**kw):
    args = dict(sector="Technology", price=491.71, market_cap=3.6e12,
                calibration_context=None, max_iterations=24, framework_hint=None)
    args.update(kw)
    return _build_system_prompt(**args)


def test_returns_a_non_empty_string():
    out = _prompt()
    assert isinstance(out, str), f"system prompt must be str, got {type(out).__name__}"
    assert out.strip(), "system prompt is empty"


def test_no_unresolved_format_placeholders():
    """A missing .format() key would leave a literal '{name}' in the prompt."""
    out = _prompt()
    leftovers = [f for f in ("{today}", "{sector}", "{price}", "{market_cap}",
                             "{calibration_section}", "{tool_sequence_section}",
                             "{view_derivation_section}") if f in out]
    assert not leftovers, f"unsubstituted placeholders: {leftovers}"


def test_company_context_is_actually_interpolated():
    out = _prompt(sector="Technology", price=491.71)
    assert "Technology" in out
    assert "491.71" in out


def test_optional_inputs_do_not_break_it():
    out = _prompt(sector=None, price=None, market_cap=None, calibration_context=None)
    assert isinstance(out, str) and out.strip()
    assert "Unknown" in out and "N/A" in out


def test_view_derivation_section_is_present_and_a_string():
    section = _view_derivation_section()
    assert isinstance(section, str) and section.strip()
    assert section.strip() in _prompt(), "the selected view-derivation section is not spliced into the prompt"


def test_builder_has_a_reachable_return():
    """Guards the exact shape of the regression: the return existing somewhere
    in the file is not the same as it being inside this function."""
    src = pathlib.Path(__file__).resolve().parents[1] / "app" / "engines" / "lead_analyst.py"
    tree = ast.parse(src.read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_build_system_prompt")
    assert [n for n in ast.walk(fn) if isinstance(n, ast.Return)], \
        "_build_system_prompt has no return statement — it falls off the end and yields None"


def test_no_unreachable_code_after_a_return(): 
    """The stranded return sat after both branches of a try/except had already
    returned. Catch that shape anywhere in the module."""
    src = pathlib.Path(__file__).resolve().parents[1] / "app" / "engines" / "lead_analyst.py"
    tree = ast.parse(src.read_text())
    offenders = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        body = fn.body
        for i, stmt in enumerate(body[:-1]):
            if isinstance(stmt, ast.Try):
                handlers_return = stmt.handlers and all(
                    h.body and isinstance(h.body[-1], ast.Return) for h in stmt.handlers)
                try_returns = stmt.body and isinstance(stmt.body[-1], ast.Return)
                if handlers_return and try_returns and not stmt.orelse and not stmt.finalbody:
                    offenders.append(f"{fn.name}:{body[i+1].lineno}")
    assert not offenders, f"unreachable statements after an exhaustive try/except: {offenders}"
