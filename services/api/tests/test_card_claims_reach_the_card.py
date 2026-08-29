"""build_card must actually deliver the typed claims it advertises.

The regression this guards: build_card called fetch_claims(sym, region, conn=conn)
while fetch_claims' signature is (symbol, region, *, tier). Every call raised
TypeError, the surrounding `except Exception` swallowed it at log.debug, and
card["claims"] was [] for every symbol on every run -- including with 362 rows
sitting in evidence_claims. Nothing failed and nothing was logged above debug.

Parsed with `ast`, not string-split: the first version of this test extracted the
call with src.split("fetch_claims(")[1].split(")")[0], which truncates at the
closing paren of `symbol.upper()` and therefore never saw the trailing kwarg. It
passed against the mutated source and guarded nothing.
"""
from __future__ import annotations

import ast
import inspect
import textwrap

from app.engines.expectations import expectations_card
from app.engines.expectations.claim_typer import fetch_claims


def _fetch_claims_calls() -> list[ast.Call]:
    src = textwrap.dedent(inspect.getsource(expectations_card.build_card))
    tree = ast.parse(src)
    return [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and getattr(n.func, "id", getattr(n.func, "attr", None)) == "fetch_claims"
    ]


def test_build_card_calls_fetch_claims_compatibly():
    calls = _fetch_claims_calls()
    assert calls, "build_card no longer fetches claims at all"
    sig = inspect.signature(fetch_claims)
    for call in calls:
        kwargs = {kw.arg: None for kw in call.keywords if kw.arg}
        # Bind the call's real shape against the real signature.
        sig.bind(*["X"] * len(call.args), **kwargs)


def test_the_old_broken_form_would_be_caught():
    """Mutation guard: the pre-fix call shape must fail to bind, so a green
    result above means something."""
    sig = inspect.signature(fetch_claims)
    try:
        sig.bind("MSFT", "us", conn=object())
    except TypeError:
        return
    raise AssertionError("fetch_claims now accepts conn=; this test guards nothing")
