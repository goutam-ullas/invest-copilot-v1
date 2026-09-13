"""The margin a company steers by, and the bridge to the margin the kernel
prices (register 76, 2026-09-13).

The structure's margin expression yields ONE stated margin: GAAP operating
margin as filed (the default), the company's non-GAAP operating margin, its
adjusted EBITDA margin, or a plain EBITDA margin. The kernel prices cash: an
EBITDA margin with stock compensation still a cost (the kernel already carries
the net dilution that pays for it; adding it back as well would drop the cost
twice). So every stated basis is bridged with the filer's own reconciliation
ratios, held at their last fiscal-year level:

  operating_margin           + D&A
  non_gaap_operating_margin  + D&A - amortization - SBC - restructuring
  adjusted_ebitda_margin     - SBC - restructuring
  ebitda_margin              (as is)

A point of the stated margin is a point of the kernel's margin; the bridge is
additive, so a driver's trend and the bar keep their meaning. The basis is
detected from the company's latest earnings release (the metric it reconciles
to) and recorded on the structure as `margin_basis`.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from . import model as M
from .observations import _CONCEPTS, _facts, d_and_a_series, xbrl_series

log = logging.getLogger(__name__)

BASES = ("operating_margin", "non_gaap_operating_margin", "adjusted_ebitda_margin", "ebitda_margin")
LABELS = {"operating_margin": "GAAP operating margin", "non_gaap_operating_margin": "Non-GAAP operating margin",
          "adjusted_ebitda_margin": "Adjusted EBITDA margin", "ebitda_margin": "EBITDA margin"}
STATED = {"non_gaap_operating_margin": "non-GAAP operating margin", "adjusted_ebitda_margin": "adjusted EBITDA margin",
          "ebitda_margin": "EBITDA margin", "operating_margin": "operating margin"}
_RELEASE_PATTERNS = (
    (re.compile(r"adjusted ebitda", re.I), "adjusted_ebitda_margin"),
    (re.compile(r"non-?gaap operating (income|margin)", re.I), "non_gaap_operating_margin"),
)


def normalise(basis: Any) -> str:
    b = str(basis or "").strip().lower()
    return b if b in BASES else "operating_margin"


def basis_of(structure: dict) -> str:
    """The structure's stated basis: the field when set, else the single margin
    driver's id when it names a basis, else GAAP operating margin."""
    b = normalise(structure.get("margin_basis"))
    if structure.get("margin_basis"):
        return b
    mids = [d.get("id") for d in structure.get("margin_drivers") or []]
    if len(mids) == 1 and mids[0] in BASES:
        return mids[0]
    return "operating_margin"


def bridge_ratios(symbol: str, conn) -> dict[str, Any]:
    """The reconciliation items as ratios of revenue at the last fiscal year:
    d_and_a, amortization, sbc, restructuring. Missing items are zero with the
    source saying so."""
    out: dict[str, Any] = {"d_and_a": 0.0, "amortization": 0.0, "sbc": 0.0, "restructuring": 0.0, "fy": None, "source": {}}
    try:
        rev = xbrl_series(symbol, conn, "revenue")["annual"]
        if not rev:
            return out
        fy = max(rev)
        r = float(rev[fy]["value"])
        if r <= 0:
            return out
        out["fy"] = fy
        for key, series in (("d_and_a", d_and_a_series(symbol, conn)), ("amortization", xbrl_series(symbol, conn, "amortization")),
                            ("sbc", xbrl_series(symbol, conn, "sbc")), ("restructuring", xbrl_series(symbol, conn, "restructuring"))):
            f = series["annual"].get(fy)
            if f:
                out[key] = round(abs(float(f["value"])) / r, 5)
                out["source"][key] = f.get("concept")
            else:
                out["source"][key] = "not tagged; zero"
    except Exception as e:
        log.warning("bridge_ratios(%s): %s", symbol, e)
    return out


def to_kernel(value: float | None, basis: str, ratios: dict) -> float | None:
    """The stated margin -> the cash EBITDA margin the kernel prices."""
    if value is None:
        return None
    b = normalise(basis)
    da, am, sbc, rs = (float(ratios.get(k) or 0.0) for k in ("d_and_a", "amortization", "sbc", "restructuring"))
    if b == "operating_margin":
        return float(value) + da
    if b == "non_gaap_operating_margin":
        return float(value) + da - am - sbc - rs
    if b == "adjusted_ebitda_margin":
        return float(value) - sbc - rs
    return float(value)


def bridge_path(path: list, basis: str, ratios: dict) -> list:
    return [to_kernel(x, basis, ratios) if x is not None else None for x in path]


def describe(basis: str, ratios: dict) -> str:
    b = normalise(basis)
    da, am, sbc, rs = (float(ratios.get(k) or 0.0) for k in ("d_and_a", "amortization", "sbc", "restructuring"))
    fy = str(ratios.get("fy") or "")[:4]
    if b == "operating_margin":
        return f"{LABELS[b]} plus D&A of {da:.1%} of revenue (FY{fy}) is the cash margin the model prices"
    if b == "non_gaap_operating_margin":
        return (f"{LABELS[b]} plus depreciation of {max(0.0, da - am):.1%} of revenue, less stock compensation of {sbc:.1%}"
                + (f" and restructuring of {rs:.1%}" if rs else "") + f" (FY{fy}) is the cash margin the model prices; stock compensation stays a cost")
    if b == "adjusted_ebitda_margin":
        return (f"{LABELS[b]} less stock compensation of {sbc:.1%} of revenue" + (f" and restructuring of {rs:.1%}" if rs else "")
                + f" (FY{fy}) is the cash margin the model prices; stock compensation stays a cost")
    return f"{LABELS[b]} is the cash margin the model prices"


def detect_basis(symbol: str, conn, region: str = "us") -> tuple[str, str]:
    """The metric the company reconciles to in its latest earnings release:
    'Adjusted EBITDA' (UBER), 'non-GAAP operating income' (AVGO, NVDA), else
    GAAP. Returns (basis, why)."""
    try:
        from .press_releases import cached_docs
        docs = cached_docs(conn, symbol, region=region, limit=2)
    except Exception as e:
        return "operating_margin", f"no release cached ({str(e)[:60]})"
    if not docs:
        return "operating_margin", "no release cached"
    txt = " ".join(str(d.get("content") or "") for d in docs)
    hits = {b: len(rx.findall(txt)) for rx, b in _RELEASE_PATTERNS}
    best = max(hits, key=lambda b: hits[b]) if any(hits.values()) else None
    if best and hits[best] >= 3:
        return best, f"the release names {STATED[best]} {hits[best]} times"
    return "operating_margin", "the release reconciles to no adjusted margin"


def with_basis(structure: dict, basis: str) -> dict:
    """The structure with its margin line on `basis`: one margin driver whose
    id is the basis (history from the XBRL facts), margin_expr that id, the
    replaced driver ids recorded so tags carry across the rename."""
    b = normalise(basis)
    st = dict(structure)
    old = [d.get("id") for d in st.get("margin_drivers") or []]
    st["margin_drivers"] = [{"id": b, "label": LABELS[b], "unit": "ratio", "kind": "rate", "history_source": "xbrl",
                             "stated_as": STATED[b], "replaces": [o for o in old if o != b]}]
    st["margin_expr"] = b
    st["margin_basis"] = b
    return st


def apply_basis(symbol: str, conn, region: str = "us", *, basis: str | None = None, by: str = "margin_basis") -> dict[str, Any]:
    """Store a new ACTIVE version of the serving structure on the detected (or
    given) basis. Deterministic, no spend. Never raises."""
    from .store import latest_structure, set_status, store_structure
    from .tagging import carry_forward_tags
    try:
        cur = latest_structure(conn, symbol, region)
        if not cur:
            return {"ok": False, "reason": "no structure"}
        st = cur["structure"]
        b, why = (normalise(basis), "given") if basis else detect_basis(symbol, conn, region)
        if basis_of(st) == b and st.get("margin_basis") == b:
            return {"ok": True, "unchanged": True, "basis": b, "why": why, "version": cur["version"]}
        if len(st.get("margin_drivers") or []) > 1 and b != "operating_margin":
            # the author decomposed the margin (gross margin and a cost ratio: NVDA,
            # MSFT, AAPL); that decomposition is what the company steers by and
            # stays GAAP, bridged with D&A like any operating margin
            return {"ok": True, "unchanged": True, "basis": "operating_margin", "why": f"decomposed margin kept ({why})", "version": cur["version"]}
        new = with_basis(st, b)
        v = store_structure(conn, symbol, region, new, status="draft", identity=cur.get("identity"),
                            authored_by=by, reason=f"margin basis {b}: {why}")
        try:
            ids = {d["id"] for d in M.all_drivers(new)}
            renamed = {o: b for o in (new["margin_drivers"][0].get("replaces") or [])}
            carry_forward_tags(conn, symbol, region, v, ids, renamed=renamed)
        except Exception as e:
            log.warning("apply_basis tags %s: %s", symbol, e)
        if cur.get("status") == "active":
            set_status(conn, symbol, region, v, "active", cur.get("reviewed_by"))
        return {"ok": True, "basis": b, "why": why, "version": v, "from_version": cur["version"], "replaced": new["margin_drivers"][0].get("replaces")}
    except Exception as e:
        log.warning("apply_basis(%s): %s", symbol, e)
        return {"ok": False, "reason": str(e)[:200]}
