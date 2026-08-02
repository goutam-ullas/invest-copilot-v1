# tests/test_edgar_event_crawl.py
"""4A regression gate: the generalised crawler must not change merger_crawl's behaviour.

Plan v2 states it plainly — `merger_crawl` becomes the generalised crawler's first caller and must
reproduce the existing 5,335-deal set EXACTLY. If it does not, the generalisation changed behaviour
and every downstream result built on that table becomes uninterpretable.

Re-crawling to prove that would cost ~$30 and hours, so the equivalence is proven where it can be
proven cheaply and completely: the DETERMINISTIC helpers, on real filing-shaped input, byte-for-byte.
The LLM call itself is a pure function of (window, schema, prompt) — so if the window is identical and
the spec carries the same schema and prompt, the call is the same call.
"""
from __future__ import annotations

import pytest

from app.evals import edgar_event_crawl as gen
from app.evals import merger_crawl as mc

pytestmark = pytest.mark.unit


def _filing(body_kw: str = "per share") -> str:
    """A filing-shaped document: SGML header, cover text, then keyword hits deep in the body."""
    header = "<SEC-HEADER>ACCESSION 0001-23-456\nCONFORMED PERIOD 20240101\n</SEC-HEADER>"
    cover = "<html><body><p>" + ("COVER SUMMARY TEXT. " * 200) + "</p>"
    filler = "<div>" + ("irrelevant boilerplate " * 4000) + "</div>"
    hits = "".join(f"<p>consideration of $25.00 {body_kw} in cash to holders. </p>"
                   + ("padding " * 300) for _ in range(6))
    return header + cover + filler + hits + "</body></html>"


def _pre_port_window():
    """The ORIGINAL `_extraction_window`, reconstructed from git history (commit be73cce8~1).

    Comparing `merger_crawl._extraction_window` against `gen.extraction_window` is VACUOUS now that
    the former delegates to the latter — it asserts gen(x) == gen(x). The regression that matters is
    against the implementation that actually produced the 5,335-deal set, so it is reconstructed here
    and run side by side.
    """
    import re as _re
    _TAG = _re.compile(r"<[^>]+>")
    _WS = _re.compile(r"\s+")
    MAXC = 8000

    def _w(raw_txt: str, kws) -> str:
        h = raw_txt.find("</SEC-HEADER>")
        body = raw_txt[h + 13:] if h != -1 else raw_txt
        low = body.lower()
        slices = [body[:3500]]
        used = 3500
        seen = set()
        for kw in kws:
            pos = 0
            for _ in range(4):
                i = low.find(kw, pos)
                if i == -1 or used >= MAXC:
                    break
                st = max(0, i - 450)
                if st not in seen:
                    slices.append(body[st:i + 450])
                    seen.add(st)
                    used += 900
                pos = i + 1
            if used >= MAXC:
                break
        txt = _WS.sub(" ", _TAG.sub(" ", " ... ".join(slices)))
        return txt[:MAXC]
    return _w


def test_generalised_window_reproduces_the_PRE_PORT_implementation():
    """THE 4A REGRESSION GATE. The window IS the cost ceiling and the model's entire input, so a
    one-character change is a different prompt — and every one of the 5,335 existing deals was
    extracted through the pre-port implementation.

    Compared against a reconstruction of that original, NOT against the module that now delegates to
    the code under test, which would assert nothing.
    """
    ref = _pre_port_window()
    for label, raw in (("standard", _filing()),
                       ("no header", _filing().replace("</SEC-HEADER>", "")),
                       ("no keyword hits", _filing(body_kw="zzzz")),
                       ("tiny", "<SEC-HEADER>x</SEC-HEADER>short body")):
        a = ref(raw, mc._KW_LITERALS)
        b = gen.extraction_window(raw, mc._KW_LITERALS)
        assert a == b, (f"{label}: generalised window diverged from the pre-port implementation "
                        f"(len {len(a)} vs {len(b)})")
        c = mc._extraction_window(raw)
        assert a == c, f"{label}: merger_crawl's own path diverged from the pre-port implementation"


def test_window_is_capped_regardless_of_document_size():
    """A SPAC 424B4 runs to hundreds of pages. An uncapped window would be the whole cost of Phase 4.

    The fixture is DENSE and tag-free on purpose. The first version used sparse, heavily-tagged text
    whose length fell below the cap anyway once tags and whitespace collapsed — so deleting the final
    `[:max_chars]` slice changed nothing and the test passed with the cost ceiling REMOVED. The
    loop's internal `used` counter only bounds the slices it appends; it can overshoot by a slice,
    and the final truncation is what actually guarantees the ceiling.
    """
    dense = "pershareincashconsideration" + "Q" * 4000        # no tags, no whitespace to collapse
    huge = "<SEC-HEADER>x</SEC-HEADER>" + dense * 400
    assert len(huge) > 100 * gen.EXTRACT_MAX_CHARS, "fixture is not large enough to test the cap"

    # a SMALL explicit cap makes the truncation the only thing that can enforce the bound
    for cap in (1200, 4000, gen.EXTRACT_MAX_CHARS):
        w = gen.extraction_window(huge, mc._KW_LITERALS, max_chars=cap)
        assert len(w) <= cap, f"window {len(w)} exceeded the {cap}-char cap — the cost ceiling is gone"

    # and it must bind: the untruncated assembly is genuinely longer than the cap
    w_small = gen.extraction_window(huge, mc._KW_LITERALS, max_chars=1200)
    assert len(w_small) == 1200, (
        f"cap did not bind (got {len(w_small)}) — this fixture cannot detect a removed ceiling")


def test_bool_and_clean_coercion_match():
    """'false' is a truthy STRING in Python — the single most expensive coercion bug available here,
    since it would silently accept every rejected filing as a valid event."""
    for v in (True, False, "true", "false", "TRUE", "False", "yes", "1", "0", None, ""):
        assert gen.as_bool(v) == mc._as_bool(v), v
    assert gen.as_bool("false") is False
    for v in (None, "", "  ", "<UNKNOWN>", "unknown", "null", "N/A", "none", "Acme Corp"):
        assert gen.clean(v) == mc._clean(v), v


def test_log_table_name_preserves_merger_crawls_history():
    """A spec named 'merger' must resolve to the EXISTING `merger_crawl_log`.

    If it resolved anywhere else the resume history is orphaned, the next run re-processes all 8,153
    filings, and the crawl silently costs ~$30 again while appearing to work perfectly.
    """
    spec = gen.EventSpec(name="merger", forms=set(), keywords=(), schema={},
                         system_prompt="", writer=lambda *a: "ok")
    assert gen.log_table(spec) == "merger_crawl_log"


def test_spec_carries_every_form_specific_knob():
    """If a knob is missing from EventSpec it will be hardcoded in the engine, and the next event type
    inherits merger semantics silently."""
    fields = set(gen.EventSpec.__dataclass_fields__)
    for required in ("forms", "keywords", "schema", "system_prompt", "writer",
                     "dedupe_window_days", "require_price_history"):
        assert required in fields, f"EventSpec cannot express `{required}`"
