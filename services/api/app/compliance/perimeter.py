"""The advice perimeter — the boundary every client-facing payload crosses.

The cross-border NRI product computes tax and measures positions. It never
recommends a security. That distinction is what keeps it outside the advice
perimeter in four jurisdictions at once: SEBI's investment-advice definition
(whose offshore-client exemption does not reach NRIs), MiFID II's personal
recommendation on a specific instrument, the UK's RAO Article 53, and the
US Advisers Act — the broadest of the four, whose publisher's exclusion
survives only while output stays genuinely impersonal.

The fund research programme already stamps every artifact with an authority
block (`allocation: false, orders: false, trades: false`) and refuses to let a
research result imply a portfolio action. This module is the same discipline
applied at runtime to anything a user can see.

Design notes:

- A directive alone is not a recommendation. "You should file Form 8621" is a
  compliance statement and must pass. What is prohibited is directive framing
  attached to a *securities transaction* — buy, sell, switch, allocate,
  rebalance, divest. The patterns below require both halves, so the guard is
  neither inert nor firing on legitimate tax language.
- Structural keys are refused outright. A field literally named
  `recommendation` or `target_allocation` is a design error, not a wording
  problem, and no amount of careful prose downstream repairs it.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterator

log = logging.getLogger(__name__)


AUTHORITY: dict[str, bool] = {
    "advice": False,
    "recommendation": False,
    "personal_recommendation": False,
    "discretionary_authority": False,
    "execution": False,
    "computation_only": True,
}

# Field names that must never appear in a client-facing payload. These describe
# an output shape that is a recommendation regardless of how it is worded.
PROHIBITED_KEYS: frozenset[str] = frozenset(
    {
        "recommendation",
        "recommendations",
        "recommended_action",
        "suggested_action",
        "suggested_trade",
        "advice",
        "personal_recommendation",
        "target_allocation",
        "target_weights",
        "model_portfolio",
        "buy_list",
        "sell_list",
        "trade_list",
        "order",
        "orders",
    }
)

# Directive framing. Matched only in combination with a transaction verb below.
_DIRECTIVE = r"(?:you\s+should|you\s+ought\s+to|you\s+need\s+to|we\s+recommend|" \
             r"we\s+advise|we\s+suggest|our\s+recommendation\s+is|" \
             r"you\s+must|consider|recommended\s+that\s+you|advised\s+to)"

# Securities-transaction verbs. Deliberately excludes tax and filing verbs
# (file, report, disclose, elect), which are legitimate and must pass.
_TRANSACTION = r"(?:buy|buying|purchase|purchasing|sell|selling|switch|switching|" \
               r"invest|investing|divest|divesting|allocate|allocating|" \
               r"reallocate|rebalance|rebalancing|liquidate|liquidating|" \
               r"exit|exiting|trim|trimming|add\s+to|move\s+into|move\s+out\s+of)"

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "directive_transaction",
        re.compile(rf"\b{_DIRECTIVE}\b[^.!?;]{{0,60}}?\b{_TRANSACTION}\b", re.IGNORECASE),
    ),
    (
        "imperative_transaction",
        # Sentence-initial or bulleted imperative: "Sell your HDFC fund.",
        # "- Move into a QEF-electing fund". The determiner requirement keeps
        # the rule off unrelated prose ("Exit interviews", "trim the hedge"),
        # and must admit "a"/"an" because several transaction verbs already
        # carry their own preposition ("move into a ...").
        re.compile(
            rf"(?:^|[.!?]\s+|\n\s*[-*]\s*)\s*{_TRANSACTION}\b\s+"
            rf"(?:your|the|these|those|a|an|into|out\s+of)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "best_option_framing",
        re.compile(
            r"\b(?:the\s+best|your\s+best|optimal|ideal)\s+"
            r"(?:option|choice|portfolio|allocation|fund|investment)\s+"
            r"(?:is|would\s+be|for\s+you)",
            re.IGNORECASE,
        ),
    ),
)


class PerimeterViolation(Exception):
    """Raised when a payload would cross the advice perimeter.

    This is a programming error, not a user error. It means a code path is
    about to hand a person something that reads as a personal recommendation.
    """

    def __init__(self, findings: list[Finding]) -> None:
        self.findings = findings
        detail = "; ".join(f"{f.rule} at {f.path}: {f.excerpt!r}" for f in findings)
        super().__init__(f"advice perimeter violated — {detail}")


class Finding:
    """One perimeter breach: which rule, where in the payload, and the text."""

    __slots__ = ("rule", "path", "excerpt")

    def __init__(self, rule: str, path: str, excerpt: str) -> None:
        self.rule = rule
        self.path = path
        self.excerpt = excerpt

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Finding(rule={self.rule!r}, path={self.path!r}, excerpt={self.excerpt!r})"

    def as_dict(self) -> dict[str, str]:
        return {"rule": self.rule, "path": self.path, "excerpt": self.excerpt}


def _walk(node: Any, path: str = "$") -> Iterator[tuple[str, Any]]:
    """Yield every (path, value) pair in a nested payload."""
    yield path, node
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            yield from _walk(value, f"{path}[{index}]")


def scan(payload: Any) -> list[Finding]:
    """Return every perimeter breach in ``payload``. Never raises.

    Use this for logging, tests and diagnostics. Use
    :func:`assert_no_recommendation` on the actual response path.
    """
    findings: list[Finding] = []
    try:
        for path, node in _walk(payload):
            if isinstance(node, dict):
                for key in node:
                    if isinstance(key, str) and key.strip().lower() in PROHIBITED_KEYS:
                        findings.append(
                            Finding("prohibited_key", f"{path}.{key}", key)
                        )
            elif isinstance(node, str):
                for rule, pattern in _PATTERNS:
                    match = pattern.search(node)
                    if match:
                        findings.append(
                            Finding(rule, path, match.group(0).strip())
                        )
    except Exception as exc:  # pragma: no cover - defensive
        # A scanner failure must never be read as "clean". Surface it as a
        # finding so the caller refuses the payload rather than shipping it.
        log.exception("perimeter scan failed: %s", exc)
        findings.append(Finding("scanner_error", "$", str(exc)))
    return findings


def assert_no_recommendation(payload: Any) -> None:
    """Raise :class:`PerimeterViolation` if ``payload`` crosses the perimeter."""
    findings = scan(payload)
    if findings:
        raise PerimeterViolation(findings)


def with_authority(payload: dict[str, Any]) -> dict[str, Any]:
    """Attach the authority block after checking the payload.

    Every client-facing route returns through this function, so the check and
    the disclosure cannot drift apart: a payload that carries the authority
    block has, by construction, been scanned.
    """
    assert_no_recommendation(payload)
    out = dict(payload)
    out["authority"] = dict(AUTHORITY)
    return out
