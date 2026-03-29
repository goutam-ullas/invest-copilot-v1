from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AdvisorIntent:
    kind: str
    confidence: float = 0.0


@dataclass
class AdvisorAnswer:
    text: str
    citations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
