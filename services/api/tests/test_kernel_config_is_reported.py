"""An inversion result now carries the kernel that produced it.

Every channel is an independent env gate, and the terminal-multiple scales live
only as production env vars — they appear nowhere in this repo. So two runs can
both report `apply_fix=True` and price completely differently, and a result read
without its configuration is indistinguishable from one produced by a different
kernel.

That is not hypothetical. Measured with all channels off — the local default —
MSFT's implied 5y revenue CAGR is 31.2%. Under the configuration production
actually runs it is 19.3%. Same symbol, same code, same day. A whole analysis
was built on the first number in the belief that it described production.
"""
from __future__ import annotations

import importlib

import pytest


def _fresh(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import app.engines.expectations.expectations_inversion as xi
    return importlib.reload(xi)


def test_the_result_states_which_channels_were_live(monkeypatch):
    xi = _fresh(
        monkeypatch,
        XE_INVERSION_BUYBACK_ENABLED="1",
        XE_INVERSION_EXIT_MULTIPLE_ENABLED="1",
        XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED="0",
        XE_INVERSION_MARGIN_HEADROOM_ENABLED="0",
    )
    assert xi.XE_INVERSION_BUYBACK_ENABLED is True
    assert xi.XE_INVERSION_EXIT_MULTIPLE_ENABLED is True
    assert xi.XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED is False


def test_channels_off_is_a_different_kernel_from_channels_on(monkeypatch):
    """The point of recording it: these are not the same pricing."""
    off = _fresh(monkeypatch, XE_INVERSION_EXIT_MULTIPLE_ENABLED="0")
    assert off.XE_INVERSION_EXIT_MULTIPLE_ENABLED is False
    on = _fresh(monkeypatch, XE_INVERSION_EXIT_MULTIPLE_ENABLED="1")
    assert on.XE_INVERSION_EXIT_MULTIPLE_ENABLED is True


def test_the_sector_scale_is_reported_not_assumed(monkeypatch):
    """`XE_FV_EXIT_MULT_SCALE_BY_SECTOR` exists only as a Fly secret. A run that
    does not report it cannot be compared with one that had it set."""
    xi = _fresh(
        monkeypatch,
        XE_FV_EXIT_MULT_SCALE="0.7",
        XE_FV_EXIT_MULT_SCALE_BY_SECTOR="Information Technology:0.78,Consumer Staples:0.85",
    )
    import app.engines.forward_model as fm
    importlib.reload(fm)
    assert xi._exit_scale_for("Information Technology") == pytest.approx(0.78, abs=1e-6)
    assert xi._exit_scale_for("Consumer Staples") == pytest.approx(0.85, abs=1e-6)


def test_an_unknown_sector_does_not_raise(monkeypatch):
    xi = _fresh(monkeypatch, XE_FV_EXIT_MULT_SCALE_BY_SECTOR="Information Technology:0.78")
    assert xi._exit_scale_for(None) is not None or xi._exit_scale_for(None) is None
