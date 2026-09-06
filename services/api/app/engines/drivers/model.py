"""The arithmetic of a driver structure, and the identity check that admits it.

A STRUCTURE is:
    {
      "archetype": "volume_price",
      "segments": [
         {"id": "data_center", "label": "Data Center", "weight": 0.88,
          "source": "company_segments",
          "drivers": [{"id": "dc_units_growth", ...}, {"id": "dc_asp_growth", ...}],
          "growth_expr": "(1 + dc_units_growth) * (1 + dc_asp_growth) - 1"},
         ...
      ],
      "margin_drivers": [{"id": "gross_margin", ...}, {"id": "opex_ratio", ...}],
      "margin_expr": "gross_margin - opex_ratio",
      "constants": {}                       # names the expressions may use
    }

Two layers, checked separately because the data checks them separately:
  * the SEGMENT layer -- total growth = sum(weight_i x segment growth_i) --
    is checkable against `company_segments` for the last three fiscal years;
  * each segment's DECOMPOSITION into drivers (units x price ...) is checkable
    only when KPI observations for those drivers exist (Phase 2). Until then
    it is recorded as unverified, per segment, by name -- not silently passed.

Expressions are evaluated by a whitelisted AST walker: numbers, names,
+ - * / **, unary minus, parentheses, and min/max/abs. Nothing else parses.
A division by zero or a missing name yields None for that year, never an
exception into the caller.
"""
from __future__ import annotations

import ast
import logging
import math
import operator
from typing import Any

log = logging.getLogger(__name__)

IDENTITY_TOLERANCE = 0.02      # revenue level, relative, per fiscal year
IDENTITY_YEARS = 3
PARTITION_TOLERANCE = 0.05     # segment sum vs consolidated revenue
DEFAULT_HORIZON = 5

# ---------------------------------------------------------------------------
# Safe expressions
# ---------------------------------------------------------------------------
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow}
_UN = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"min": min, "max": max, "abs": abs}


class ExpressionError(ValueError):
    pass


def validate_expr(expr: str, allowed_names: set[str]) -> list[str]:
    """Parse and check an expression. Returns the names it uses. Raises
    ExpressionError with a reason a reviewer can read."""
    if not isinstance(expr, str) or not expr.strip():
        raise ExpressionError("empty expression")
    if len(expr) > 400:
        raise ExpressionError("expression longer than 400 characters")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as e:
        raise ExpressionError(f"syntax: {e.msg}") from None
    names: list[str] = []

    def walk(n: ast.AST) -> None:
        if isinstance(n, ast.Expression):
            walk(n.body)
        elif isinstance(n, ast.Constant):
            if not isinstance(n.value, (int, float)) or isinstance(n.value, bool):
                raise ExpressionError(f"constant {n.value!r} is not a number")
        elif isinstance(n, ast.Name):
            if n.id not in allowed_names:
                raise ExpressionError(f"unknown name {n.id!r}")
            names.append(n.id)
        elif isinstance(n, ast.BinOp):
            if type(n.op) not in _BIN:
                raise ExpressionError(f"operator {type(n.op).__name__} not allowed")
            walk(n.left); walk(n.right)
        elif isinstance(n, ast.UnaryOp):
            if type(n.op) not in _UN:
                raise ExpressionError(f"unary {type(n.op).__name__} not allowed")
            walk(n.operand)
        elif isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name) or n.func.id not in _FUNCS or n.keywords:
                raise ExpressionError("only min(), max(), abs() may be called")
            for a in n.args:
                walk(a)
        else:
            raise ExpressionError(f"{type(n).__name__} not allowed")
    walk(tree)
    return names


def evaluate(expr: str, env: dict[str, float | None]) -> float | None:
    """Evaluate a validated expression. None when any input is None, on
    division by zero, or on a non-finite result."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def ev(n: ast.AST):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            v = env.get(n.id)
            if v is None:
                raise KeyError(n.id)
            return float(v)
        if isinstance(n, ast.BinOp):
            return _BIN[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp):
            return _UN[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call):
            return float(_FUNCS[n.func.id](*[ev(a) for a in n.args]))
        raise ExpressionError(type(n).__name__)
    try:
        out = ev(tree)
    except (KeyError, ZeroDivisionError, OverflowError, ValueError, TypeError, ExpressionError):
        return None
    if isinstance(out, complex) or not math.isfinite(out):
        return None
    return float(out)


# ---------------------------------------------------------------------------
# Structure helpers
# ---------------------------------------------------------------------------
def all_drivers(structure: dict) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for seg in structure.get("segments") or []:
        for d in seg.get("drivers") or []:
            if d.get("id") not in seen:
                seen.add(d["id"]); out.append(dict(d, segment=seg.get("id")))
    for d in structure.get("margin_drivers") or []:
        if d.get("id") not in seen:
            seen.add(d["id"]); out.append(dict(d, segment=None))
    return out


def validate_structure(structure: dict) -> list[str]:
    """Every problem a reviewer would need to see, as sentences. Empty = valid."""
    problems: list[str] = []
    segs = structure.get("segments") or []
    if not segs:
        problems.append("no segments")
    consts = set((structure.get("constants") or {}).keys())
    ids: set[str] = set()
    for seg in segs:
        sid = seg.get("id")
        if not sid or not isinstance(sid, str):
            problems.append("a segment has no id"); continue
        w = seg.get("weight")
        if not isinstance(w, (int, float)) or w < 0 or w > 1.5:
            problems.append(f"segment {sid}: weight {w!r} is not a fraction")
        local = {d.get("id") for d in (seg.get("drivers") or []) if isinstance(d, dict)}
        if not local:
            problems.append(f"segment {sid}: no drivers")
        for d in seg.get("drivers") or []:
            did = d.get("id") if isinstance(d, dict) else None
            if not did or not str(did).isidentifier():
                problems.append(f"segment {sid}: driver id {did!r} is not an identifier")
            elif did in ids and d.get("shared") is not True:
                problems.append(f"driver {did} appears in more than one segment without shared=true")
            ids.add(str(did))
        try:
            validate_expr(seg.get("growth_expr") or "", local | consts)
        except ExpressionError as e:
            problems.append(f"segment {sid}: growth_expr: {e}")
    mids = set()
    for d in structure.get("margin_drivers") or []:
        did = d.get("id") if isinstance(d, dict) else None
        if not did or not str(did).isidentifier():
            problems.append(f"margin driver id {did!r} is not an identifier")
        mids.add(str(did))
    try:
        validate_expr(structure.get("margin_expr") or "", mids | consts)
    except ExpressionError as e:
        problems.append(f"margin_expr: {e}")
    wsum = sum(float(s.get("weight") or 0) for s in segs if isinstance(s.get("weight"), (int, float)))
    if segs and abs(wsum - 1.0) > PARTITION_TOLERANCE:
        problems.append(f"segment weights sum to {wsum:.3f}, not 1")
    # The budget counts what a person must hold in mind. A segment's own
    # growth carrier (<seg>_growth) beside stated lines is the remainder of
    # the segment, not a new quantity, so it does not count.
    carriers = {f"{sg.get('id')}_growth" for sg in segs if len(sg.get("drivers") or []) > 1}
    n = len([d for d in all_drivers(structure) if d["id"] not in carriers])
    if n > 10:
        problems.append(f"{n} drivers; the vocabulary must stay small (<= 10)")
    return problems


def project_paths(structure: dict, driver_paths: dict[str, list[float | None]],
                  horizon: int = DEFAULT_HORIZON) -> dict[str, list[float | None]]:
    """Driver paths (per forecast year) -> the DCF's growth and margin paths.
    Segment weights are held at the structure's (last reported) shares; a
    missing driver value makes that year None, which the DCF treats as
    'use your own default' -- the fallback is explicit, not a silent zero."""
    consts = {k: float(v) for k, v in (structure.get("constants") or {}).items()}
    growth: list[float | None] = []
    margin: list[float | None] = []
    segs = structure.get("segments") or []
    for t in range(horizon):
        env = dict(consts)
        for did, path in driver_paths.items():
            env[did] = path[t] if t < len(path) else (path[-1] if path else None)
        g_total = 0.0
        ok = True
        for seg in segs:
            g = evaluate(seg.get("growth_expr") or "", env)
            if g is None:
                ok = False; break
            g_total += float(seg.get("weight") or 0.0) * g
        growth.append(g_total if ok and segs else None)
        margin.append(evaluate(structure.get("margin_expr") or "", env))
    return {"growth_path": growth, "margin_path": margin}


# ---------------------------------------------------------------------------
# Segment partition: the finest non-overlapping cut that sums to revenue
# ---------------------------------------------------------------------------
def _canon_seg(name: str) -> str:
    return " ".join(str(name).replace("[member]", "").replace("[Member]", "").split()).strip().lower()


def partition_candidates(latest: list[dict], total_revenue: float | None,
                         tolerance: float = PARTITION_TOLERANCE, pool: list[dict] | None = None) -> list[list[dict]]:
    """Every subset of the reported segments whose revenues sum to the total
    within `tolerance`, best first: more segments (the finest cut), then the
    closest sum. See `choose_partition` for why a subset must also be checked
    against earlier periods before it is trusted."""
    ranked = _rank_partitions(latest, total_revenue, tolerance, pool=pool)
    return [subset for _, subset in ranked]


def choose_partition(latest: list[dict], total_revenue: float | None,
                     tolerance: float = PARTITION_TOLERANCE) -> list[dict]:
    """`company_segments` mixes cuts (reportable segments beside product
    disaggregation, a parent beside its children, `[member]` duplicates). Pick
    the subset of segments whose revenues sum to the consolidated total within
    `tolerance`, preferring MORE segments (the finest cut) and, on ties, the
    closest sum. Returns [] when nothing sums -- the caller falls back to one
    'total' segment rather than to a cut that double-counts."""
    ranked = _rank_partitions(latest, total_revenue, tolerance)
    return ranked[0][1] if ranked else []


def _clean_rows(latest: list[dict]) -> list[dict]:
    rows: list[dict] = []
    seen: dict[str, dict] = {}
    for r in latest:
        nm = _canon_seg(r.get("name") or "")
        rev = r.get("revenue")
        if not nm or not isinstance(rev, (int, float)) or rev <= 0:
            continue
        if nm in seen:
            continue
        seen[nm] = {"name": str(r.get("name")), "canon": nm, "revenue": float(rev), "source": r.get("source") or ""}
        rows.append(seen[nm])
    # identical revenue under two names is the same segment twice
    dedup: list[dict] = []
    for r in rows:
        if any(abs(r["revenue"] - d["revenue"]) <= 1e-6 * max(r["revenue"], d["revenue"]) for d in dedup):
            continue
        dedup.append(r)
    return dedup


def _rank_partitions(latest: list[dict], total_revenue: float | None,
                     tolerance: float, pool: list[dict] | None = None) -> list[tuple[tuple[int, float], list[dict]]]:
    if not total_revenue or total_revenue <= 0:
        return []
    rows = _clean_rows(latest)[:12]
    # composition is detected over EVERY row of the period, not only the rows
    # that persist across the window: Microsoft's M365 line does not persist
    # back to FY2024 (it was "Office"), and without it Productivity's children
    # were invisible and a five-line coincidence passed three years running
    children = _composed_of(rows, _clean_rows(pool) if pool else rows)
    ranked: list[tuple[tuple[int, float], list[dict]]] = []
    n = len(rows)
    for mask in range(1, 1 << n):
        # A row may not share a partition with rows it is composed of. The table
        # holds several cuts of the same revenue (FMP's product lines beside the
        # 10-K note's reportable segments); a parent beside its own children is a
        # double count that can still sum: Microsoft's Productivity + Intelligent
        # Cloud + LinkedIn + Windows + Dynamics + Enterprise Services did, three
        # years running. A parent beside ANOTHER parent's children is a real cut
        # (Alphabet: Google Services from the note, Google Cloud from FMP).
        if any(mask >> i & 1 and any(mask >> j & 1 for j in children.get(i, ())) for i in range(n)):
            continue
        subset = [rows[i] for i in range(n) if mask >> i & 1]
        s = sum(r["revenue"] for r in subset)
        err = abs(s - total_revenue) / total_revenue
        if err <= tolerance:
            ranked.append(((len(subset), -err), subset))
    ranked.sort(key=lambda kv: kv[0], reverse=True)
    return ranked


COMPOSITION_TOLERANCE = 0.02


def _composed_of(rows: list[dict], pool: list[dict]) -> dict[int, set[int]]:
    """For each candidate row, the candidate rows from OTHER sources that
    compose it: a subset of other-source rows in `pool` (the period's full
    row set) whose revenues sum to the row within COMPOSITION_TOLERANCE.
    Sources are the cuts the table mixes (fmp product lines, the 10-K note's
    segments); rows without a source are one cut and never compose each other."""
    out: dict[int, set[int]] = {}
    idx = {r["canon"]: i for i, r in enumerate(rows)}
    for i, r in enumerate(rows):
        src = r.get("source") or ""
        if not src:
            continue
        others = [q for q in pool if q["canon"] != r["canon"] and (q.get("source") or "") != src]
        if not others:
            continue
        target = r["revenue"]
        kids: set[int] = set()
        m = min(len(others), 14)
        others = sorted(others, key=lambda q: -q["revenue"])[:m]
        for mask in range(1, 1 << m):
            picked = [others[k] for k in range(m) if mask >> k & 1]
            s = sum(q["revenue"] for q in picked)
            if abs(s - target) / target <= COMPOSITION_TOLERANCE:
                kids.update(idx[q["canon"]] for q in picked if q["canon"] in idx)
        if kids:
            out[i] = kids
    return out


def _sums_in_every_period(subset: list[dict], hist: dict[str, list[dict]], aligned: dict[str, str],
                          rev: dict[str, float], fys: list[str], tolerance: float) -> bool:
    """A cut that only sums in the latest year is usually a parent line beside
    its own children that happened to add up (MSFT: Intelligent Cloud next to
    Server products, with the renamed Office line missing). It must sum in
    every year it will be checked against."""
    canon = {r["canon"] for r in subset}
    for fy in fys:
        by_name: dict[str, float] = {}
        for r in hist.get(aligned.get(fy, ""), []) or []:
            c = _canon_seg(r.get("name") or "")
            if c in canon and c not in by_name and isinstance(r.get("revenue"), (int, float)):
                by_name[c] = float(r["revenue"])      # a '[member]' duplicate counts once
        if len(by_name) < len(canon):
            return False
        s = sum(by_name.values())
        total = rev.get(fy)
        if not total or abs(s - total) / total > tolerance:
            return False
    return True


# ---------------------------------------------------------------------------
# The identity check
# ---------------------------------------------------------------------------
def identity_check(structure: dict, reported: dict[str, dict[str, float | None]],
                   revenue_by_fy: dict[str, float], segment_revenue_by_fy: dict[str, dict[str, float]] | None = None,
                   years: int = IDENTITY_YEARS, tolerance: float = IDENTITY_TOLERANCE) -> dict[str, Any]:
    """Does the structure reproduce what the company reported?

    `reported`: {driver_id: {fy: value}} for whatever drivers have observations.
    `revenue_by_fy`: {fy: consolidated revenue}. `segment_revenue_by_fy`:
    {fy: {segment_id: revenue}} from company_segments, aligned to the
    structure's segment ids.

    Segment layer: for each of the last `years` FYs, implied revenue =
    prev revenue x (1 + sum(w_{i,prev} x g_i)) with g_i the reported segment
    growth and w the prior-year share; passes when every year's relative error
    <= tolerance. Single-segment structures pass by construction and say so.

    Decomposition: per segment with a multi-driver growth_expr, if every
    driver has a reported value for a year, compare the expression to the
    reported segment growth; else 'unverified' naming the missing drivers.
    """
    fys = sorted(revenue_by_fy)
    if len(fys) < 2:
        return {"ok": False, "reason": "fewer than two fiscal years of revenue", "layer": "segment"}
    segs = structure.get("segments") or []
    seg_ids = [s.get("id") for s in segs]
    checks: list[dict] = []
    max_err = 0.0
    seg_rev = segment_revenue_by_fy or {}
    single = len(segs) == 1
    for i in range(1, len(fys)):
        if i <= len(fys) - 1 - years:
            continue
        fy_prev, fy = fys[i - 1], fys[i]
        rev_prev, rev = revenue_by_fy[fy_prev], revenue_by_fy[fy]
        if not rev_prev or not rev:
            continue
        if single:
            implied = rev  # one segment: its growth IS the total's growth
        else:
            prev = seg_rev.get(fy_prev) or {}
            cur = seg_rev.get(fy) or {}
            if not all(sid in prev and sid in cur for sid in seg_ids):
                checks.append({"fy": fy, "error": None, "note": "segment revenue missing for a year"})
                continue
            g_total = sum((prev[sid] / rev_prev) * (cur[sid] / prev[sid] - 1.0) for sid in seg_ids if prev[sid])
            implied = rev_prev * (1.0 + g_total)
        err = abs(implied - rev) / rev
        max_err = max(max_err, err)
        checks.append({"fy": fy, "implied": implied, "reported": rev, "error": round(err, 4)})
    valid = [c for c in checks if c.get("error") is not None]
    if not valid:
        return {"ok": False, "reason": "no fiscal year could be checked", "layer": "segment", "checks": checks}
    ok = max_err <= tolerance
    # decomposition, per segment
    decomposition: list[dict] = []
    for seg in segs:
        drivers = [d.get("id") for d in (seg.get("drivers") or [])]
        if len(drivers) <= 1 and (seg.get("growth_expr") or "").strip() in drivers:
            decomposition.append({"segment": seg.get("id"), "status": "identity", "note": "growth is the driver itself"})
            continue
        missing = [d for d in drivers if d not in reported or not reported[d]]
        if missing:
            decomposition.append({"segment": seg.get("id"), "status": "unverified",
                                  "note": f"needs observations for {', '.join(missing)}"})
            continue
        errs = []
        for fy in fys[1:]:
            env = {d: reported[d].get(fy) for d in drivers}
            env.update({k: float(v) for k, v in (structure.get("constants") or {}).items()})
            g = evaluate(seg.get("growth_expr") or "", env)
            prev = (seg_rev.get(fys[fys.index(fy) - 1]) or {}).get(seg.get("id"))
            cur = (seg_rev.get(fy) or {}).get(seg.get("id"))
            if g is None or not prev or not cur:
                continue
            errs.append(abs((prev * (1 + g)) - cur) / cur)
        if not errs:
            decomposition.append({"segment": seg.get("id"), "status": "unverified", "note": "no overlapping years"})
        else:
            decomposition.append({"segment": seg.get("id"), "status": "ok" if max(errs) <= tolerance else "fail",
                                  "max_error": round(max(errs), 4)})
    return {"ok": ok, "layer": "segment", "max_error": round(max_err, 4), "tolerance": tolerance,
            "years_checked": len(valid), "single_segment": single, "checks": checks,
            "decomposition": decomposition,
            "reason": None if ok else f"segment layer misses reported revenue by {max_err:.1%} (> {tolerance:.0%})"}


# ---------------------------------------------------------------------------
# Reported inputs from the data spine
# ---------------------------------------------------------------------------
def revenue_by_fy(symbol: str, conn) -> dict[str, float]:
    """{fiscal-year period_end: consolidated revenue} from XBRL, FY only."""
    try:
        from ..forward_model import _fetch_concept, _CONCEPT_MAP
        series = _fetch_concept(symbol, conn, _CONCEPT_MAP["revenue"], fp="FY", limit=8)
        return {str(pe): float(v) for pe, v in series if v}
    except Exception as e:
        log.warning("revenue_by_fy(%s): %s", symbol, e)
        return {}


def operating_margin_by_fy(symbol: str, conn) -> dict[str, float]:
    try:
        from ..forward_model import _fetch_concept, _CONCEPT_MAP
        rev = dict(_fetch_concept(symbol, conn, _CONCEPT_MAP["revenue"], fp="FY", limit=8))
        oi = dict(_fetch_concept(symbol, conn, _CONCEPT_MAP["operating_income"], fp="FY", limit=8))
        return {str(pe): float(oi[pe]) / float(rev[pe]) for pe in rev if pe in oi and rev[pe]}
    except Exception as e:
        log.warning("operating_margin_by_fy(%s): %s", symbol, e)
        return {}


def segment_history(symbol: str, conn, n_periods: int = 6) -> dict[str, list[dict]]:
    try:
        from ..segment_engine import get_segment_history_multi_period
        return get_segment_history_multi_period(symbol, conn, n_periods=n_periods) or {}
    except Exception as e:
        log.warning("segment_history(%s): %s", symbol, e)
        return {}


RENAME_BAND = (0.75, 1.35)


def reconcile_renames(hist: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """A line that vanishes in one period while a new name appears at the same
    scale is a rename, not a re-cut: FMP's Microsoft table says "Gaming"
    through FY2025 and "XBOX" in FY2026 at 93% of the prior value, and without
    this the cut persisted across no years at all. One-to-one only, and only
    within RENAME_BAND of the prior period's value; a real re-segmentation
    (Office -> Microsoft 365 Commercial at 1.6x) is left alone. The later
    rows take the earlier name and record `renamed_from`."""
    pes = sorted(hist or {})
    out = {pe: [dict(r) for r in (hist.get(pe) or [])] for pe in pes}
    lo, hi = RENAME_BAND
    for prev, cur in zip(pes, pes[1:]):
        def _by_name(rows):
            return {_canon_seg(r.get("name") or ""): r for r in rows
                    if isinstance(r.get("revenue"), (int, float)) and r["revenue"] > 0 and str(r.get("name") or "").strip()}
        p_rows, c_rows = _by_name(out[prev]), _by_name(out[cur])
        gone = [n for n in p_rows if n not in c_rows]
        new = [n for n in c_rows if n not in p_rows]
        for g in gone:
            pv = float(p_rows[g]["revenue"])
            cands = [n for n in new if lo <= float(c_rows[n]["revenue"]) / pv <= hi]
            if len(cands) != 1:
                continue
            n = cands[0]
            back = [g2 for g2 in gone if lo <= float(c_rows[n]["revenue"]) / float(p_rows[g2]["revenue"]) <= hi]
            if back != [g]:
                continue
            row = c_rows[n]
            row["renamed_from"] = row.get("name")
            row["name"] = p_rows[g].get("name")
            new.remove(n)
    return out


def _align_fy(period_end: str, revenue_fys: list[str]) -> str | None:
    """Segment periods and XBRL FY period_ends usually coincide; when a filer's
    segment period is a few days off, snap to the nearest FY within 45 days."""
    from datetime import date
    try:
        d = date.fromisoformat(str(period_end)[:10])
    except Exception:
        return None
    best, best_gap = None, 46
    for fy in revenue_fys:
        try:
            gap = abs((date.fromisoformat(str(fy)[:10]) - d).days)
        except Exception:
            continue
        if gap < best_gap:
            best, best_gap = fy, gap
    return best


def segment_layer_from_data(symbol: str, conn) -> dict[str, Any]:
    """The company's segment layer as the data can support it: the finest
    non-overlapping partition of the latest FY, with prior-year shares and
    per-FY segment revenue aligned to the XBRL fiscal years. Returns
    {"segments": [...], "segment_revenue_by_fy": {...}, "revenue_by_fy": {...},
    "note": str}; segments is [] when no partition sums to revenue."""
    rev = revenue_by_fy(symbol, conn)
    hist = reconcile_renames(segment_history(symbol, conn))
    if not rev:
        return {"segments": [], "segment_revenue_by_fy": {}, "revenue_by_fy": {}, "note": "no XBRL revenue"}
    fys = sorted(rev)
    latest_fy = fys[-1]
    # latest segment period aligned to the latest FY
    aligned: dict[str, str] = {}
    for pe in hist:
        fy = _align_fy(pe, fys)
        if fy and fy not in aligned:
            aligned[fy] = pe
    if latest_fy not in aligned:
        return {"segments": [], "segment_revenue_by_fy": {}, "revenue_by_fy": rev,
                "note": "no segment period aligned to the latest fiscal year"}
    # The cut must PERSIST across the years the identity check will use. Filers
    # rename and re-cut segments (MSFT's Office -> Microsoft 365, GOOGL's
    # YouTube ads -> YouTube advertising revenue), and a partition that only
    # exists in the latest year cannot be checked against any earlier one.
    # Prefer the finest cut present in the last IDENTITY_YEARS+1 aligned
    # periods, then fewer, and report how many years that leaves to check.
    aligned_fys = [fy for fy in fys if fy in aligned]
    part: list[dict] = []
    window_used = 0
    for window in range(min(IDENTITY_YEARS + 1, len(aligned_fys)), 1, -1):
        recent = aligned_fys[-window:]
        present = None
        for fy in recent:
            names = {_canon_seg(r.get("name") or "") for r in (hist.get(aligned[fy]) or [])
                     if isinstance(r.get("revenue"), (int, float)) and r["revenue"] > 0}
            present = names if present is None else (present & names)
        latest_rows = [r for r in hist[aligned[latest_fy]] if _canon_seg(r.get("name") or "") in (present or set())]
        # Screen at the partition tolerance, but VALIDATE across years at the
        # identity tolerance: a cut that sums within 5% every year and 2% in
        # none of them will only be rejected downstream (MSFT's mixed cut sat at
        # 3.9% in every year while the three reportable segments sat at 0%).
        for cand in partition_candidates(latest_rows, rev[latest_fy], pool=hist[aligned[latest_fy]]):
            if _sums_in_every_period(cand, hist, aligned, rev, recent, IDENTITY_TOLERANCE):
                part = cand
                break
        if part:
            window_used = window
            break
    if not part:
        return {"segments": [], "segment_revenue_by_fy": {}, "revenue_by_fy": rev,
                "note": "no subset of reported segments sums to consolidated revenue within 5% "
                        "in a cut that persists across at least two fiscal years"}
    ids = {r["canon"]: _slug(r["name"]) for r in part}
    seg_rev: dict[str, dict[str, float]] = {}
    for fy, pe in aligned.items():
        row = {}
        for r in hist.get(pe) or []:
            c = _canon_seg(r.get("name") or "")
            if c in ids and isinstance(r.get("revenue"), (int, float)):
                row[ids[c]] = float(r["revenue"])
        seg_rev[fy] = row
    total_latest = sum(r["revenue"] for r in part)
    segments = [{"id": ids[r["canon"]], "label": r["name"], "weight": round(r["revenue"] / total_latest, 4),
                 "source": "company_segments", "latest_revenue": r["revenue"]} for r in part]
    return {"segments": segments, "segment_revenue_by_fy": seg_rev, "revenue_by_fy": rev,
            "years_checkable": max(0, window_used - 1),
            "note": f"{len(segments)} segments sum to {total_latest / rev[latest_fy]:.1%} of FY{latest_fy[:4]} "
                    f"revenue and persist across {window_used} fiscal years ({window_used - 1} checkable)"}


def _slug(name: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9]+", "_", _canon_seg(name)).strip("_")
    if not s or s[0].isdigit():
        s = "seg_" + s
    return s[:40]


def reported_segment_growth(seg_layer: dict) -> dict[str, dict[str, float]]:
    """{segment_id + '_growth': {fy: growth}} -- the fallback's own drivers."""
    out: dict[str, dict[str, float]] = {}
    sr = seg_layer.get("segment_revenue_by_fy") or {}
    fys = sorted(sr)
    for seg in seg_layer.get("segments") or []:
        sid = seg["id"]
        series = {}
        for i in range(1, len(fys)):
            a, b = sr[fys[i - 1]].get(sid), sr[fys[i]].get(sid)
            if a and b:
                series[fys[i]] = b / a - 1.0
        out[f"{sid}_growth"] = series
    return out


# ---------------------------------------------------------------------------
# The fallback structure: equivalent to today's model
# ---------------------------------------------------------------------------
def fallback_structure(symbol: str, conn) -> tuple[dict, dict, str]:
    """(structure, identity, reason). Segments x growth when the data
    supports a partition, else one 'total' segment; margin = operating
    margin. This is what every symbol serves until Seam A authors more."""
    layer = segment_layer_from_data(symbol, conn)
    rev = layer.get("revenue_by_fy") or {}
    margin_hist = operating_margin_by_fy(symbol, conn)
    margin_driver = {"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
                     "history_source": "xbrl"}
    if layer.get("segments"):
        segs = []
        for s in layer["segments"]:
            did = f"{s['id']}_growth"
            segs.append({"id": s["id"], "label": s["label"], "weight": s["weight"], "source": "company_segments",
                         "drivers": [{"id": did, "label": f"{s['label']} revenue growth", "unit": "pct",
                                      "kind": "growth", "history_source": "company_segments"}],
                         "growth_expr": did})
        structure = {"archetype": "general_segments", "segments": segs, "margin_drivers": [margin_driver],
                     "margin_expr": "operating_margin", "constants": {}}
        reported = reported_segment_growth(layer)
        reported["operating_margin"] = margin_hist
        identity = identity_check(structure, reported, rev, layer.get("segment_revenue_by_fy"))
        reason = "fallback: segments x growth (" + str(layer.get("note")) + ")"
        if not identity.get("ok"):
            # the partition looked right in the latest year but not across years:
            # degrade to the single segment rather than serve a cut that fails
            structure, identity, reason2 = _total_structure(rev, margin_hist, margin_driver)
            reason = reason + "; segment layer failed identity -> " + reason2
        return structure, identity, reason
    structure, identity, reason = _total_structure(rev, margin_hist, margin_driver)
    return structure, identity, "fallback: " + reason + " (" + str(layer.get("note")) + ")"


def _total_structure(rev: dict[str, float], margin_hist: dict[str, float], margin_driver: dict) -> tuple[dict, dict, str]:
    structure = {"archetype": "general_total",
                 "segments": [{"id": "total", "label": "Total revenue", "weight": 1.0, "source": "xbrl",
                               "drivers": [{"id": "revenue_growth", "label": "Revenue growth", "unit": "pct",
                                            "kind": "growth", "history_source": "xbrl"}],
                               "growth_expr": "revenue_growth"}],
                 "margin_drivers": [margin_driver], "margin_expr": "operating_margin", "constants": {}}
    fys = sorted(rev)
    growth = {fys[i]: rev[fys[i]] / rev[fys[i - 1]] - 1 for i in range(1, len(fys)) if rev[fys[i - 1]]}
    identity = identity_check(structure, {"revenue_growth": growth, "operating_margin": margin_hist}, rev)
    return structure, identity, "total revenue x operating margin (today's model)"
