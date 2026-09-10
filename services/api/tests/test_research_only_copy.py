"""Research-only posture (trust pass week two, 2026-09-10): the portfolio
review states figures and consequences, never an instruction. The engine
had emitted 'Trim X to 10%', 'Consider consolidating', 'Shifting 10-20% to
bond ETFs (e.g. BND, AGG)'. This guard reads the user-facing strings in the
source and refuses imperatives and ticker suggestions."""
from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "app" / "engines" / "portfolio_review.py"
MEMO = Path(__file__).resolve().parents[1] / "app" / "engines" / "memo_export.py"

# An instruction opens the sentence with a verb and a lowercase object
# ("Trim NVDA to", "Consider consolidating"); "Direct + ETF exposure" is a noun.
IMPERATIVE = re.compile(r'"(Trim|Reduce|Add|Consider|Review|Shift|Shifting|Direct|Sell|Buy|Rebalance|Switch|Switching|Move|Pick) (?![+&/])[a-z{][^"]*"')
TICKER_SUGGESTION = re.compile(r"\(e\.g\.\s*[A-Z]{2,5}")


def _user_strings(text: str) -> list[str]:
    out = []
    for key in ("description", "if_act", "if_ignore", "tradeoff", "title"):
        for m in re.finditer(rf'"{key}":\s*\(?\s*((?:f?"[^"]*"\s*)+)', text):
            out.append(m.group(1))
    return out


def test_review_strings_state_figures_not_instructions():
    text = SRC.read_text()
    bad = [s for s in _user_strings(text) if IMPERATIVE.search(s.replace('f"', '"'))]
    assert not bad, bad[:5]
    assert not TICKER_SUGGESTION.search(text), "a vendor ticker offered as a suggestion"
    assert "Suggested actions" not in MEMO.read_text()
    assert "Scenarios, with the figures" in MEMO.read_text()
