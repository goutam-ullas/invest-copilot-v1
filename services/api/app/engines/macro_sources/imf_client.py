# app/engines/macro_sources/imf_client.py
"""IMF COFER ingest (Dalio-engine Phase 0) — reserve-currency shares.

The reserve-currency lifecycle series: share of world allocated FX reserves by
currency (quarterly, 1999+, ~1-quarter publication lag). Pulled from the IMF
SDMX gateway (api.imf.org — the post-2025 portal; legacy SDMX-2.0 clients are
dead). Key space verified live:
  COUNTRY=G001 (world) . INDICATOR=AFXRA (allocated reserves) .
  FXR_CURRENCY=CI_{CCY} . TYPE_OF_TRANSFORMATION=SHRO_PT (% share) . FREQ=Q

Persists to `macro_country_series` as region='world', source='imf_cofer',
series_id='cofer_share_{ccy}' via the shared scoped upsert.
"""
from __future__ import annotations

import csv
import io
import logging
import os

import requests

from ...db import get_engine
from .bis_client import MACRO_COUNTRY_INGEST_ENABLED, _persist_series

log = logging.getLogger(__name__)

IMF_SDMX_BASE = "https://api.imf.org/external/sdmx/2.1/data"
IMF_REQUEST_TIMEOUT = float(os.getenv("IMF_REQUEST_TIMEOUT", "90.0"))

COFER_CURRENCIES: tuple[str, ...] = tuple(
    c.strip().upper()
    for c in os.getenv("MACRO_COFER_CURRENCIES", "USD,EUR,JPY,GBP,CNY,CHF,AUD,CAD").split(",")
    if c.strip()
)
_COFER_LAG_DAYS = 95  # Q4 data lands ~end of following March


def fetch_cofer_shares(currencies: tuple[str, ...] | None = None) -> list[dict]:
    """[{ref_area: 'CI_USD', period: '2025-Q4', value: 57.8}] — quarterly % shares. Never raises."""
    ccys = currencies or COFER_CURRENCIES
    key = f"G001.AFXRA.{'+'.join('CI_' + c for c in ccys)}.SHRO_PT.Q"
    url = f"{IMF_SDMX_BASE}/IMF.STA,COFER/{key}"
    try:
        resp = requests.get(url, headers={"Accept": "text/csv"}, timeout=IMF_REQUEST_TIMEOUT)
        resp.raise_for_status()
        out: list[dict] = []
        for row in csv.DictReader(io.StringIO(resp.text)):
            ccy = (row.get("FXR_CURRENCY") or "").strip()
            period = (row.get("TIME_PERIOD") or "").strip()
            raw = (row.get("OBS_VALUE") or "").strip()
            if not ccy.startswith("CI_") or not period or raw in ("", "NaN"):
                continue
            try:
                out.append({"ref_area": ccy, "period": period, "value": float(raw)})
            except ValueError:
                continue
        return out
    except Exception as e:
        log.warning("imf_client: COFER fetch failed: %s", e)
        return []


def run_cofer_ingest() -> dict:
    """Batch entry point. Never raises."""
    if not MACRO_COUNTRY_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written: dict[str, int] = {}
    try:
        obs = fetch_cofer_shares()
        eng = get_engine()
        with eng.connect() as conn:
            by_ccy: dict[str, list[dict]] = {}
            for o in obs:
                by_ccy.setdefault(o["ref_area"], []).append(o)
            for ci_ccy, ccy_obs in by_ccy.items():
                ccy = ci_ccy.removeprefix("CI_").lower()
                normalized = [{"ref_area": "WORLD", "period": o["period"], "value": o["value"]} for o in ccy_obs]
                written[f"cofer_share_{ccy}"] = _persist_series(
                    conn,
                    source="imf_cofer",
                    series_id=f"cofer_share_{ccy}",
                    lag_days=_COFER_LAG_DAYS,
                    obs=normalized,
                    source_ref="imf:COFER",
                )
            conn.commit()
        return {"ok": True, "rows_written": sum(written.values()), "series": written}
    except Exception as e:
        log.exception("imf_client: run_cofer_ingest failed: %s", e)
        return {"ok": False, "error": str(e), "series": written}
