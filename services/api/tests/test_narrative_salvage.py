"""Composer salvage: the dominant validation failure is variant_perception citing
an off-anchor $-figure. Rather than drop the whole rich narrative to the canonical
template (losing primary_risk/why_now → blank "Watch out for" tile), strip the
$-figures from variant and re-validate once."""
import re

from app.engines import narrative_composer as nc


def test_salvage_strips_variant_dollars(monkeypatch):
    def fake_validate(narr, *a, **k):
        if re.search(r"\$\s?\d", narr.get("variant_perception", "")):
            raise nc.NarrativeValidationError("variant_perception cites $72.71 not within anchors")
    monkeypatch.setattr(nc, "_validate_narrative", fake_validate)
    narr = {
        "thesis": "t" * 120,
        "variant_perception": (
            "Consensus underweights the recall-escalation risk and the device "
            "pipeline; fair value near $72.71 vs the Street's cautious framing "
            "across multiple catalysts and a clear margin path."
        ),
        "primary_risk": "Recall escalation could dent margins.",
        "why_now": "Pipeline readout imminent.",
    }
    out = nc._salvage_variant_dollars(
        narr, {}, "BSX", None, None,
        nc.NarrativeValidationError("variant_perception cites $72.71 not within anchors"),
    )
    assert out is not None
    assert "$72.71" not in out["variant_perception"]
    assert out["primary_risk"] == "Recall escalation could dent margins."  # risk field preserved
    assert out["_narrative_salvaged"] == "variant_dollars_stripped"


def test_salvage_skips_non_variant_errors():
    # thesis spot-leak (TOST) is NOT a variant failure → no salvage; falls back.
    out = nc._salvage_variant_dollars(
        {"variant_perception": "x" * 120}, {}, "TOST", None, None,
        nc.NarrativeValidationError("thesis cites $499.00 which is 19x the current price — implausible"),
    )
    assert out is None


def test_salvage_skips_when_stripped_variant_too_short(monkeypatch):
    monkeypatch.setattr(nc, "_validate_narrative", lambda *a, **k: None)
    out = nc._salvage_variant_dollars(
        {"variant_perception": "fair value $66.00"}, {}, "CTSH", None, None,
        nc.NarrativeValidationError("variant_perception cites $66.00 not within anchors"),
    )
    assert out is None  # stripped variant < 100 chars → no clean salvage
