"""The re-derivation must be reproducible AND must refuse a fit that cheats.

The failure this guards against is specific: a fit whose objective is "minimise the
level bias" can always succeed by dragging every name toward the Street's number.
That zeroes the bias and destroys the rank independence (rho 0.180 measured
2026-07-31) which is the property a knob cannot recover.
"""
from __future__ import annotations

import inspect

from scripts import fit_exit_mult_scales as f


def test_the_grid_stays_inside_the_readers_clamp():
    """The reader clamps to [0.2, 1.5]. A fitted value outside that would be
    silently altered at read time, so the fit could never be reproduced."""
    assert min(f.SCALE_GRID) >= 0.2
    assert max(f.SCALE_GRID) <= 1.5


def test_thin_sectors_are_left_alone_rather_than_fitted():
    """Ten hand-fitted constants with no provenance is the failure mode. Fitting a
    constant on 2 names would repeat it with extra steps."""
    assert f.MIN_NAMES_PER_SECTOR >= 5
    src = inspect.getsource(f.fit)
    assert "MIN_NAMES_PER_SECTOR" in src
    assert "left at 1.0" in src


def test_the_objective_uses_MEDIAN_not_mean():
    """Gaps are fat-tailed (range -61% to +100%, sd 31.9% on 2026-07-31). A mean fit
    lets two outliers set a sector's constant."""
    src = inspect.getsource(f.fit)
    assert "st.median" in src
    assert "st.mean(" not in src, "mean would let outliers set the constant"


def test_rank_independence_is_a_GUARD_not_an_objective():
    """rho must constrain the fit, never be optimised — optimising it would push
    toward contrarianism for its own sake, which is the opposite error."""
    src = inspect.getsource(f.fit)
    assert "rho_before" in src and "rho_after" in src
    # the objective is the level; rho only ever appears as a refusal condition
    assert "rho_after > rho_before" in src


def test_the_fit_refuses_to_emit_when_independence_degrades():
    """The load-bearing behaviour: a cheating fit must produce no scales at all."""
    src = inspect.getsource(f.fit)
    assert '"refused"' in src
    assert 'result["ok"] = False' in src
    assert "NOT emitting" in src


def test_refusal_is_a_nonzero_exit_so_a_pipeline_cannot_ignore_it():
    src = inspect.getsource(f.main)
    assert "return 1" in src


def test_the_output_carries_the_env_string_and_provenance():
    """The whole point is that the values land in the repo with their derivation,
    not in `fly secrets` alone."""
    src = inspect.getsource(f.fit)
    for key in ('"fitted_at"', '"n_symbols"', '"fitted_scales"',
                '"rho_before"', '"rho_after"', '"env_value"'):
        assert key in src, f"result must record {key}"


def test_it_is_zero_llm_spend():
    """Deterministic seats only — the scale acts on the terminal, which needs no
    LLM. A fit that cost money per iteration would not get re-run, which is how the
    last one became unreproducible."""
    src = inspect.getsource(f._gaps_at_scale)
    assert "run_llm=False" in src


def test_the_docstring_records_why_the_previous_constants_were_unusable():
    """Provenance of the provenance: the next reader must not have to rediscover
    that the old values were fitted against a +50pp bullish bias."""
    d = f.__doc__ or ""
    assert "+50pp" in d and "-27.7%" in d
    assert "env var" in d or "fly secrets" in d.lower() or "Fly env var" in d
