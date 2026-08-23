"""The cross-border diagnostic — the paid layer.

Measures what a client already holds across two jurisdictions and names the
reporting obligations that follow. It never recommends a security; the
compliance perimeter is asserted on every report before it is returned.
"""

from __future__ import annotations

from .exposure import Holding, all_in_cost, concentration, country_exposure, currency_exposure
from .obligations import assess as assess_obligations
from .report import ENGINE_VERSION, build_report

__all__ = [
    "ENGINE_VERSION",
    "Holding",
    "all_in_cost",
    "assess_obligations",
    "build_report",
    "concentration",
    "country_exposure",
    "currency_exposure",
]
