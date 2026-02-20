from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class AnalystContext:
    symbol: str
    region: str | None = None
    run_ts: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EvidencePacket:
    symbol: str
    items: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class FactSignals:
    symbol: str
    values: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ValuationOutput:
    symbol: str
    fair_value_low: float | None = None
    fair_value_high: float | None = None
    values: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RankingResult:
    symbol: str
    score: float
    action: str
    reason: str
    payload: dict[str, Any] = field(default_factory=dict)
