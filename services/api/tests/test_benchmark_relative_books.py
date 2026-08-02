# tests/test_benchmark_relative_books.py
"""Guards for benchmark-relative books.

THE DEFECT THESE EXIST TO PREVENT. A long-only equity book's ABSOLUTE return is market beta —
`qv_active:v1` measured standalone shows market beta 1.011, R² 0.835, FF5+MOM alpha −0.02% at
t −0.01. `book_public_record` summed `weight * realized_365d` for every book_type identically, so
when the first long-only anchor matured (~2027-07) it would have published the market's return as the
strategy's. Found 2026-08-02, before any such anchor settled, so nothing wrong was ever published.

These guards are the reason it cannot come back.
"""
from __future__ import annotations

import json

import pytest

from app.evals import forward_ledger as fl

pytestmark = pytest.mark.unit


def test_long_only_books_are_registered_as_benchmark_relative():
    """The registry is what the read path consults; an unregistered long-only book publishes beta."""
    for bt in ("qv_active_lo", "qv_calib_lo"):
        assert fl.is_benchmark_relative(bt), f"{bt} not registered — its published number is beta"
    assert not fl.is_benchmark_relative("qv_factor"), "L/S book wrongly marked benchmark-relative"


def test_benchmark_is_equal_weight_within_then_across_sectors():
    """Must reproduce the construction the RESEARCH number was measured against.

    The backtested active return used equal weight within each qualifying sector, then equal weight
    across sectors. If the forward benchmark differs, the forward track and the published research
    figure stop meaning the same thing while both still look like 'active return'.
    """
    scores = {}
    sectors = {}
    for i in range(20):
        scores[f"A{i}"] = 1.0; sectors[f"A{i}"] = "ALPHA"
    for i in range(40):                       # twice as many names
        scores[f"B{i}"] = 1.0; sectors[f"B{i}"] = "BETA"
    bw = fl.sector_matched_benchmark(scores, sectors)

    assert abs(sum(bw.values()) - 1.0) < 1e-12, "benchmark does not sum to 1"
    a_tot = sum(v for k, v in bw.items() if k.startswith("A"))
    b_tot = sum(v for k, v in bw.items() if k.startswith("B"))
    assert abs(a_tot - 0.5) < 1e-12 and abs(b_tot - 0.5) < 1e-12, (
        f"sectors not equally weighted: ALPHA {a_tot:.4f}, BETA {b_tot:.4f} — a size-weighted "
        "benchmark would let sector composition drive the 'active' return")
    # within a sector, every name equal
    assert len({round(v, 12) for k, v in bw.items() if k.startswith("A")}) == 1


def test_thin_sectors_are_excluded_from_the_benchmark():
    """The book's own construction skips sectors under 12 names; the benchmark must match.

    A benchmark spanning sectors the book cannot hold is not a fair comparison in either direction.
    """
    scores, sectors = {}, {}
    for i in range(20):
        scores[f"BIG{i}"] = 1.0; sectors[f"BIG{i}"] = "BIG"
    for i in range(5):
        scores[f"TINY{i}"] = 1.0; sectors[f"TINY{i}"] = "TINY"
    bw = fl.sector_matched_benchmark(scores, sectors)
    assert not any(k.startswith("TINY") for k in bw), "thin sector entered the benchmark"
    assert abs(sum(bw.values()) - 1.0) < 1e-12


def test_public_record_refuses_absolute_return_for_a_benchmark_relative_book():
    """With no benchmark stored, the published return must be WITHHELD, not silently absolute.

    Refusing is the safe direction: a missing number is visibly missing, whereas an absolute
    long-only return looks exactly like a strategy return and would be read as one.
    """
    import inspect
    src = inspect.getsource(fl.book_public_record)
    assert "is_benchmark_relative" in src, "read path does not consult the registry"
    assert "benchmark_missing" in src, "no refusal path when the benchmark is absent"
    # and the refusal must set the return to None rather than leaving the absolute figure in place
    assert 'r["book_ret"] = None' in src, "missing benchmark does not blank the published return"


def test_benchmark_rows_are_not_published_as_their_own_book(tmp_path, monkeypatch):
    """BEHAVIOURAL, not a source grep. Otherwise the market's return appears under its own heading.

    The first version asserted `"endswith(BENCH_SUFFIX)" in source` — but that string also occurs in
    the dict comprehension that COLLECTS the benchmark, so deleting the filter line left the test
    green. A source-text assertion cannot tell which of two identical-looking uses is the one doing
    the work. This one runs the function and looks at what it actually returns.
    """
    from sqlalchemy import create_engine, text
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path}/bench.db")
    run_migrations(engine=eng)
    monkeypatch.setattr(fl, "get_engine", lambda: eng)
    monkeypatch.setattr(fl, "settle_book", lambda **kw: {"ok": True})

    with eng.connect() as c:
        fl._ensure_book_table(c)
        rows = []
        # book: +10% on every name; benchmark: +4%. Active must read +6%, never +10%.
        for i in range(5):
            rows.append({"a": "2020-01-02", "mv": "t:v1", "bt": "qv_active_lo",
                         "s": f"S{i}", "w": 0.2, "r": 0.10})
            rows.append({"a": "2020-01-02", "mv": "t:v1", "bt": "qv_active_lo__bench",
                         "s": f"S{i}", "w": 0.2, "r": 0.04})
        c.execute(text("INSERT INTO paper_book_positions"
                       "(anchor_date,model_version,book_type,symbol,region,weight,realized_365d) "
                       "VALUES(:a,:mv,:bt,:s,'us',:w,:r)"), rows)
        c.commit()

    out = fl.book_public_record(model_version="t:v1")
    published = json.dumps(out)
    assert "__bench" not in published, "benchmark row set published as its own book"

    # and the surviving book must report the ACTIVE return
    def _find(o):
        if isinstance(o, dict):
            if o.get("book_type") == "qv_active_lo":
                return o
            for v in o.values():
                f = _find(v)
                if f:
                    return f
        if isinstance(o, list):
            for v in o:
                f = _find(v)
                if f:
                    return f
        return None
    blk = _find(out)
    assert blk is not None, f"qv_active_lo missing from the record: {published[:400]}"
    got = json.dumps(blk)
    assert "0.1" not in got.replace("0.10000000000000001", ""), (
        f"absolute (beta) return appears in the published block: {got[:300]}")
