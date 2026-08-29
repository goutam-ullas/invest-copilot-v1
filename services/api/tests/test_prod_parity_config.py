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


def test_parity_covers_every_dcf_flag_the_code_reads():
    """The parity file was built after five config divergences produced four
    wrong conclusions — and it shipped without a single one of the seven DCF v2
    flags, all of which are set in production.

    The cost: ten narrations generated locally served to zero users, because the
    cache key is card_id and prod computed a different card. The difference
    traced to WACC — 0.11364510753203218 in prod against a flat 0.1158 locally,
    because DCF_AFTER_TAX_WACC_ENABLED was on there and off here. Every local
    measurement before 2026-08-29 ran a different DCF kernel than production.

    A flag the code reads but the parity file omits is a divergence waiting to
    happen, so this asserts coverage rather than listing today's seven.
    """
    import re

    app = Path(__file__).resolve().parents[1] / "app"
    read: set[str] = set()
    for py in app.rglob("*.py"):
        try:
            src = py.read_text()
        except Exception:
            continue
        # Two read paths, and scanning only the first is why an earlier version
        # of this guard passed while DCF_MIDYEAR_DISCOUNTING_ENABLED was absent:
        #   os.getenv("DCF_X")            — direct
        #   DCF_X: bool = ...             — a Settings field in config.py
        read |= set(re.findall(r'getenv\(\s*["\'](DCF_[A-Z0-9_]+)["\']', src))
        # forward_model reads the v2 family through a helper:
        #     DCF_MIDYEAR_DISCOUNTING_ENABLED = _v2_flag("DCF_MIDYEAR_...")
        read |= set(re.findall(r'_v2_flag\(\s*["\'](DCF_[A-Z0-9_]+)["\']', src))
        read |= set(re.findall(r"^\s{4}(DCF_[A-Z0-9_]+)\s*:", src, re.M))
    assert len(read) >= 7, (
        f"expected the DCF v2 family plus extras, found {sorted(read)} — the "
        f"scan is broken, not the config")

    parity = (Path(__file__).resolve().parents[1]
              / "config" / "prod-parity.env").read_text()
    declared = set(re.findall(r"^(DCF_[A-Z0-9_]+)=", parity, re.M))
    missing = sorted(read - declared)
    assert not missing, (
        f"the code reads {missing} but prod-parity.env does not set them, so a "
        f"local run silently uses a different DCF kernel than production")


def test_the_kernel_digest_covers_the_dcf_family():
    """kernel_id exists so a stored result is interpretable — two runs must not
    share an id and price differently. It digested the inversion channels and
    the exit-multiple scales but not the DCF v2 flags, which move WACC and
    everything downstream of it."""
    import os
    from app.engines.expectations.expectations_inversion import kernel_config, kernel_id

    cfg = kernel_config("Technology")
    assert "dcf_v2" in cfg, "kernel_config omits the DCF family"

    before = kernel_id("Technology")
    prev = os.environ.get("DCF_AFTER_TAX_WACC_ENABLED")
    try:
        os.environ["DCF_AFTER_TAX_WACC_ENABLED"] = "0" if prev == "1" else "1"
        assert kernel_id("Technology") != before, (
            "flipping a DCF flag left kernel_id unchanged — the digest does not "
            "identify the kernel that priced the row")
    finally:
        if prev is None:
            os.environ.pop("DCF_AFTER_TAX_WACC_ENABLED", None)
        else:
            os.environ["DCF_AFTER_TAX_WACC_ENABLED"] = prev
