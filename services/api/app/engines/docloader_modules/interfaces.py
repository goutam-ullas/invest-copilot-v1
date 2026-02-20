from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Protocol


@dataclass(slots=True)
class DocRef:
    symbol: str
    accession: str
    url: str


@dataclass(slots=True)
class FactRecord:
    symbol: str
    metric: str
    period: str
    value: float | None


class SecClient(Protocol):
    def fetch_recent_filings(self, symbol: str) -> list[DocRef]: ...


class FilingParser(Protocol):
    def parse(self, doc: DocRef) -> dict: ...


class FactsLoader(Protocol):
    def extract(self, symbol: str) -> Iterable[FactRecord]: ...


class DocWriter(Protocol):
    def upsert_docs(self, docs: Iterable[dict]) -> int: ...
    def upsert_facts(self, facts: Iterable[FactRecord]) -> int: ...
