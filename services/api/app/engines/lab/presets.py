"""The researched points, expressed in the lab's own asset vocabulary.

The frontier's six sleeves and the lab's eleven assets are not the same
list, so a "start from Balanced" button needs a stated mapping rather than
a hopeful one. Four sleeves map one-to-one. Two do not, and both
mismatches are recorded here rather than smoothed over:

**Global equity** in the research is one sleeve. In the lab it is one
asset with the same name, so the mapping is exact — but the lab can then
split it into US, ex-US, emerging and small-cap, which the frontier never
studied. That is the point of the lab; it is also why a split mix stops
being the researched point and starts being yours.

**Cash** in the research absorbs anything that is not equity, bonds, gold
or commodities. Here it is a specific overnight-rate instrument.

A preset is a starting point, not a reproduction. Loading one and reading
the lab's numbers gives you the *instruments'* decade, not the frontier's
century — they are different measurements of a similar idea, and the two
should never be quoted as if they were the same figure.
"""

from __future__ import annotations

from ..frontier import spine as frontier_spine

# Sleeve → lab asset. One-to-one where the concepts match.
SLEEVE_TO_ASSET = {
    "global_equity": "global_equity",
    "nominal_bonds": "nominal_bonds",
    "inflation_linked_bonds": "inflation_linked",
    "gold": "gold",
    "broad_commodities": "commodities",
    "cash": "cash",
}

MAPPING_NOTE = (
    "A preset is a starting point, not a reproduction. The lab measures these "
    "weights against the instruments' decade; the frontier measured them "
    "against a century of country data and a modern sleeve run. Similar idea, "
    "different measurement — never quote one figure for the other."
)


def preset_weights(point: str) -> dict:
    """One researched point as lab asset weights. ok/False, never raises."""
    loaded = frontier_spine.get_point(point)
    if not loaded.get("ok"):
        return loaded
    entry = loaded["point"]
    weights = {
        SLEEVE_TO_ASSET[sleeve]: round(float(weight), 6)
        for sleeve, weight in entry["sleeves"].items()
        if weight > 1e-6 and sleeve in SLEEVE_TO_ASSET
    }
    return {
        "ok": True,
        "point": entry["point"],
        "name": entry.get("name"),
        "gist": entry.get("gist"),
        "weights": weights,
        "mapping_note": MAPPING_NOTE,
    }


def all_presets() -> dict:
    spine = frontier_spine.get_spine()
    if not spine.get("ok"):
        return spine
    return {
        "ok": True,
        "presets": [
            p for p in (preset_weights(entry["point"]) for entry in spine["points"])
            if p.get("ok")
        ],
        "mapping_note": MAPPING_NOTE,
    }
