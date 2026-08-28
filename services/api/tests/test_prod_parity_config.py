"""Local runs must use the flags production runs on.

Four conclusions were drawn on 2026-08-28 from local runs that production has
never run: a different scenario pipeline (`LA_SCENARIO_PIPELINE` off locally,
on in prod), different inversion channels, a terminal-multiple scale of 1.0
against prod's 0.7, and half the iteration budget (12 vs 24). Each looked
plausible. One produced a "+6.0pp systematic defect" that is +2.6pp, and
another made five of eight runs falsely time out.
"""
from __future__ import annotations

from pathlib import Path

import pytest

CONFIG = Path(__file__).resolve().parent.parent / "config" / "prod-parity.env"


def _flags() -> dict[str, str]:
    out = {}
    for line in CONFIG.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def test_the_snapshot_exists_and_is_populated():
    assert CONFIG.exists(), "local runs fall back to code defaults without this"
    assert len(_flags()) >= 40


def test_it_carries_no_credentials():
    """It is committed, so a leaked key here would be public."""
    banned = ("key", "secret", "token", "password", "conn_str", "dsn")
    for k, v in _flags().items():
        low = k.lower()
        assert not any(b in low for b in banned), f"{k} looks like a credential"
        assert not v.startswith(("sk-", "pk_", "postgres://", "postgresql://"))


def test_it_pins_the_four_flags_that_produced_wrong_conclusions():
    f = _flags()
    assert f.get("LA_SCENARIO_PIPELINE") == "1"
    assert f.get("XE_INVERSION_EXIT_MULTIPLE_ENABLED") == "1"
    assert f.get("XE_FV_EXIT_MULT_SCALE") == "0.7"
    assert int(f.get("LEAD_ANALYST_MAX_ITERATIONS", "0")) >= 14


@pytest.fixture(autouse=True)
def _restore_env():
    """`apply_prod_parity` mutates os.environ for the whole process, which is
    the point in a script and a hazard in a test session: every test that ran
    after this file inherited production flags.

    It cost one real regression. `test_engine_whatif_off_falls_to_legacy`
    asserts the engine reroute does NOT fire with the flags off, and it passed
    alone and failed in the suite because parity had switched XE_BRIEF_TOOLS on
    several files earlier. Snapshot and restore, so the blast radius of this
    file is this file.
    """
    import os
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


def test_an_explicit_override_still_wins(monkeypatch):
    """Parity is a floor, not a straitjacket — a deliberate experiment must be
    able to vary one flag without editing the file."""
    import os
    from app.core.local_parity import apply_prod_parity

    monkeypatch.setenv("LA_SCENARIO_PIPELINE", "0")          # deliberate override
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    monkeypatch.setenv("LOCAL_PROD_PARITY", "1")
    apply_prod_parity(verbose=False)

    assert os.environ["LA_SCENARIO_PIPELINE"] == "0", "explicit value was overwritten"
    assert os.environ["XE_FV_EXIT_MULT_SCALE"] == "0.7", "absent value was not filled"


def test_parity_can_be_switched_off_deliberately(monkeypatch):
    import os
    from app.core.local_parity import apply_prod_parity
    monkeypatch.setenv("LOCAL_PROD_PARITY", "0")
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    assert apply_prod_parity(verbose=False) == 0
    assert os.getenv("XE_FV_EXIT_MULT_SCALE") is None


def test_every_standalone_entry_point_applies_parity():
    """The loader started inside the batch script, so the frontier measurement
    did not get it and produced a result on a kernel with every repair channel
    off. Any script that builds a kernel has to apply it."""
    from pathlib import Path as P
    root = P(__file__).resolve().parent.parent
    for name in ("run_lead_analyst_batch.py", "xe_frontier_measure.py"):
        src = (root / "scripts" / name).read_text()
        assert "apply_prod_parity" in src, f"{name} does not apply production parity"
