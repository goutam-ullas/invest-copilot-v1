from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class UniverseSpec:
    region: str
    max_names: int | None = None


@dataclass(slots=True)
class FilterSpec:
    min_market_cap: float | None = None
    min_dollar_volume: float | None = None
    sectors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ScreenDecision:
    symbol: str
    passed: bool
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
