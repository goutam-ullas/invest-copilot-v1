"""Every LLM-spending entry point must install the usage ledger.

The ledger is a startup monkeypatch installed by main.py. Anything invoked as a
standalone `python -m` bypasses it — so llm_usage read ZERO through a batch that
was really spending ~$0.10/symbol across 4 LLM seats. A spend check against that
table reported "nothing spent" while the meter was unplugged, which is worse than
having no meter at all: it produces confident wrong answers.

The sweep below is DISCOVERED, not enumerated. The first version of this file
parametrized over a hand-written one-element list containing the script that had
just been fixed — which reads like a sweep and covers nothing:
`run_lead_analyst_batch.py`, the Opus agentic loop and the most expensive call in
the stack, sat right next to it unmetered. So the list is derived by scanning for
spend signatures, and a new spending script fails this suite until it is wired.
"""
from __future__ import annotations

import ast
import pathlib
import re

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"

# Call signatures that mean this file drives a paid LLM call, directly or via an
# engine entry point that does. Deliberately broad — a false positive costs one
# line of wiring, a false negative costs an unmetered run.
_SPEND_CALLS = re.compile(
    r"\b(run_lead_analyst|run_symbol|_call_claude|_call_openai|"
    r"generate_final_narrative|run_expectations|anthropic\.)")

_INSTALLERS = ("ensure_tracking_for_standalone_run", "install_llm_usage_tracking")


def _standalone_spenders() -> list[pathlib.Path]:
    """Scripts that are their own entry point AND make paid LLM calls."""
    out = []
    for p in sorted(SCRIPTS.glob("*.py")):
        try:
            src = p.read_text()
        except Exception:
            continue
        if '__name__ == "__main__"' not in src and "__name__ == '__main__'" not in src:
            continue
        if _SPEND_CALLS.search(src):
            out.append(p)
    return out


def test_the_sweep_actually_finds_scripts():
    """A discovery sweep that silently matches nothing passes every assertion
    below it. This is the guard against that."""
    found = _standalone_spenders()
    assert len(found) >= 5, f"discovery is broken; found only {[p.name for p in found]}"
    names = {p.name for p in found}
    assert "run_expectations_batch.py" in names
    assert "run_lead_analyst_batch.py" in names, (
        "the LA batch is the most expensive path in the stack and must be swept")


@pytest.mark.parametrize("path", _standalone_spenders(), ids=lambda p: p.name)
def test_every_standalone_spender_installs_the_usage_ledger(path):
    src = path.read_text()
    assert any(i in src for i in _INSTALLERS), (
        f"{path.name} is a standalone entry point that spends on LLM calls but "
        f"never installs the usage ledger, so its cost is invisible to llm_usage")


@pytest.mark.parametrize("path", _standalone_spenders(), ids=lambda p: p.name)
def test_the_install_is_reachable_from_the_entry_point(path):
    """Importing the helper is not enough — it has to actually be CALLED. Parsed
    rather than grepped, because a mention inside a docstring or a dead branch
    would satisfy a substring check."""
    tree = ast.parse(path.read_text())
    called = {
        n.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert called & set(_INSTALLERS), (
        f"{path.name} imports the installer but never calls it")


# ---------------------------------------------------------------------------
# The helper's own contract — behaviour, not source text
# ---------------------------------------------------------------------------

def test_tracking_failure_does_not_block_the_run(monkeypatch, capsys):
    """Observability must not be able to stop a paid job it only watches. Tested
    by making the install RAISE, rather than by grepping for a try/except near the
    call site — a window grep passes if the try wraps something else entirely."""
    from app.integrations import llm_usage

    def _boom():
        raise RuntimeError("ledger table missing")

    monkeypatch.setattr(llm_usage, "install_llm_usage_tracking", _boom)
    assert llm_usage.ensure_tracking_for_standalone_run("test") is False
    assert "UNAVAILABLE" in capsys.readouterr().out


def test_the_run_says_whether_tracking_is_on(monkeypatch, capsys):
    """Silent installation is how this went unnoticed. A zero in llm_usage cannot
    be read correctly without knowing whether the meter was attached, so both
    outcomes have to be stated."""
    from app.integrations import llm_usage

    monkeypatch.setattr(llm_usage, "install_llm_usage_tracking", lambda: True)
    assert llm_usage.ensure_tracking_for_standalone_run("batch") is True
    assert "installed (batch): True" in capsys.readouterr().out

    monkeypatch.setattr(llm_usage, "install_llm_usage_tracking", lambda: False)
    assert llm_usage.ensure_tracking_for_standalone_run() is False
    out = capsys.readouterr().out
    assert "False" in out and "UNRECORDED" in out


def test_the_known_provider_gap_is_documented():
    """The patch wraps the Anthropic SDK only, so a run using the OpenAI
    cross-family seat under-reports rather than reading zero. A partial meter that
    does not say it is partial is the same class of bug as no meter at all."""
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    doc = (ensure_tracking_for_standalone_run.__doc__ or "").lower()
    assert "openai" in doc and "anthropic" in doc
