"""Validation helpers for Program A's era-available implementation chain."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable, Mapping, Sequence


@dataclass(frozen=True)
class EraInstrument:
    sleeve: str
    instrument_id: str
    available_from: date
    evidence_grade: str
    return_convention: str


ALLOWED_GRADES = {"EXACT_PRODUCT", "ERA_INVESTABLE", "RESEARCH_PROXY"}


def validate_chain(chain: Sequence[EraInstrument]) -> None:
    if not chain:
        raise ValueError("implementation chain cannot be empty")
    sleeve = chain[0].sleeve
    if any(item.sleeve != sleeve for item in chain):
        raise ValueError("one chain may contain only one sleeve")
    if any(item.evidence_grade not in ALLOWED_GRADES for item in chain):
        raise ValueError("unknown evidence grade")
    dates = [item.available_from for item in chain]
    if dates != sorted(dates) or len(dates) != len(set(dates)):
        raise ValueError("availability dates must be unique and ascending")
    if len({item.instrument_id for item in chain}) != len(chain):
        raise ValueError("instrument ids must be unique")


def instrument_at(chain: Sequence[EraInstrument], as_of: date) -> EraInstrument:
    validate_chain(chain)
    eligible = [item for item in chain if item.available_from <= as_of]
    if not eligible:
        raise ValueError(f"no era-available instrument for {chain[0].sleeve} at {as_of}")
    return eligible[-1]


def audit_origins(
    origins: Iterable[int], chains: Mapping[str, Sequence[EraInstrument]]
) -> list[dict[str, object]]:
    years = tuple(origins)
    if len(years) != len(set(years)):
        raise ValueError("origins must be unique")
    if not chains:
        raise ValueError("at least one sleeve chain is required")
    rows: list[dict[str, object]] = []
    for year in years:
        as_of = date(year, 1, 1)
        selected = {sleeve: instrument_at(chain, as_of) for sleeve, chain in chains.items()}
        rows.append(
            {
                "origin": year,
                "complete": len(selected) == len(chains),
                "instruments": {key: value.instrument_id for key, value in selected.items()},
                "minimum_grade": min(
                    (value.evidence_grade for value in selected.values()),
                    key=("RESEARCH_PROXY", "ERA_INVESTABLE", "EXACT_PRODUCT").index,
                ),
            }
        )
    return rows


__all__ = ("ALLOWED_GRADES", "EraInstrument", "audit_origins", "instrument_at", "validate_chain")
