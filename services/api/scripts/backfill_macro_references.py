#!/usr/bin/env python
# scripts/backfill_macro_references.py
"""One-time reference-panel loads for the Dalio-engine template validation.

Datasets -> macro_reference_series:
- jst              Jorda-Schularick-Taylor Macrohistory (18 countries, 1870+, annual).
                   LICENSE: CC BY-NC-SA 4.0 — INTERNAL calibration/validation ONLY;
                   never redistribute to end users. Stored with license tag.
- gpr              Caldara-Iacoviello Geopolitical Risk index (monthly, 1900+).
- epu_us / epu_global  Baker-Bloom-Davis Economic Policy Uncertainty (monthly).

Laeven-Valencia crisis dates: JST's own crisis flags (crisisJST) cover the
validation need for the 18-country panel; L-V can be added later if EM coverage
is needed (its hosting URLs are unstable).

Idempotent: skips a dataset whose rows already exist unless --refresh.
Usage:  PYTHONPATH=. python scripts/backfill_macro_references.py [--only jst] [--refresh]
"""
from __future__ import annotations

import argparse
import io
import logging
import sys
from datetime import datetime, timezone

import requests
from sqlalchemy import text

sys.path.insert(0, ".")
from app.db import get_engine  # noqa: E402

log = logging.getLogger("backfill_macro_references")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

TIMEOUT = 180

# JST release candidates, newest first (their download paths shift between releases).
JST_URLS = (
    "https://data.macrohistory.net/JST/JSTdatasetR6.dta",
    "https://data.macrohistory.net/JST/JSTdatasetR5.dta",
    "https://www.macrohistory.net/app/download/9834512469/JSTdatasetR6.dta",
)
# Curated JST columns -> series ids (annual; date = Dec 31 of the year).
JST_SERIES = {
    "tloans": "total_loans_lcu",
    "gdp": "gdp_lcu",
    "cpi": "cpi_index",
    "stir": "short_rate_pct",
    "ltrate": "long_rate_pct",
    "debtgdp": "public_debt_pgdp",
    "money": "broad_money_lcu",
    "hpnom": "house_price_index",
    "eq_tr": "equity_total_return",
    "bond_tr": "bond_total_return",
    "bill_rate": "bill_rate_pct",
    "crisisJST": "crisis_flag",
    "rgdppc": "real_gdp_per_capita",
    "ca": "current_account_lcu",
    "narrowm": "narrow_money_lcu",
}

GPR_URLS = ("https://www.matteoiacoviello.com/gpr_files/data_gpr_export.xls",)
EPU_SOURCES = (
    ("epu_us", "https://www.policyuncertainty.com/media/US_Policy_Uncertainty_Data.xlsx"),
    ("epu_global", "https://www.policyuncertainty.com/media/Global_Policy_Uncertainty_Data.xlsx"),
)


def _existing(conn, dataset: str) -> int:
    return conn.execute(
        text("SELECT count(*) FROM macro_reference_series WHERE dataset=:d"), {"d": dataset}
    ).scalar() or 0


def _insert(conn, dataset: str, rows: list[dict], license_tag: str) -> int:
    if not rows:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(text("DELETE FROM macro_reference_series WHERE dataset=:d"), {"d": dataset})
    conn.execute(
        text(
            """
            INSERT INTO macro_reference_series
              (dataset, country, series_id, date, value, license, created_at)
            VALUES (:dataset, :country, :series_id, :date, :value, :license, :now)
            """
        ),
        [{**r, "dataset": dataset, "license": license_tag, "now": now} for r in rows],
    )
    return len(rows)


def _download(urls: tuple[str, ...]) -> bytes | None:
    for url in urls:
        try:
            resp = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": "invest-copilot-research/1.0"})
            if resp.status_code == 200 and len(resp.content) > 10_000:
                log.info("downloaded %s (%d bytes)", url, len(resp.content))
                return resp.content
        except Exception as e:
            log.warning("download %s failed: %s", url, e)
    return None


def load_jst(conn, refresh: bool) -> int:
    if not refresh and _existing(conn, "jst"):
        log.info("jst: rows exist, skipping (use --refresh)")
        return 0
    import pandas as pd

    blob = _download(JST_URLS)
    if blob is None:
        log.error("jst: all download candidates failed")
        return 0
    df = pd.read_stata(io.BytesIO(blob))
    rows: list[dict] = []
    for col, series_id in JST_SERIES.items():
        if col not in df.columns:
            log.warning("jst: column %s absent in this release", col)
            continue
        sub = df[["year", "iso", col]].dropna()
        for year, iso, val in sub.itertuples(index=False):
            try:
                rows.append(
                    {
                        "country": str(iso).lower(),
                        "series_id": series_id,
                        "date": f"{int(year)}-12-31",
                        "value": float(val),
                    }
                )
            except (TypeError, ValueError):
                continue
    n = _insert(conn, "jst", rows, "CC BY-NC-SA 4.0 — internal research only, no redistribution")
    log.info("jst: wrote %d rows (%d series)", n, len({r['series_id'] for r in rows}))
    return n


def load_gpr(conn, refresh: bool) -> int:
    if not refresh and _existing(conn, "gpr"):
        log.info("gpr: rows exist, skipping")
        return 0
    import pandas as pd

    blob = _download(GPR_URLS)
    if blob is None:
        log.error("gpr: download failed")
        return 0
    try:
        df = pd.read_excel(io.BytesIO(blob))
    except Exception as e:
        log.error("gpr: excel parse failed (%s) — may need xlrd for legacy .xls", e)
        return 0
    date_col = next((c for c in df.columns if str(c).lower() in ("month", "date")), None)
    if date_col is None:
        log.error("gpr: no date column among %s", list(df.columns)[:10])
        return 0
    rows: list[dict] = []
    keep = [c for c in df.columns if str(c).upper().startswith(("GPR", "GPRH"))]
    for _, r in df.iterrows():
        try:
            d = pd.Timestamp(r[date_col]).date().isoformat()
        except Exception:
            continue
        for c in keep:
            val = r[c]
            if pd.isna(val):
                continue
            rows.append({"country": "world", "series_id": str(c).lower(), "date": d, "value": float(val)})
    n = _insert(conn, "gpr", rows, "free with attribution (Caldara-Iacoviello)")
    log.info("gpr: wrote %d rows (%d series)", n, len(keep))
    return n


def load_epu(conn, refresh: bool) -> int:
    import pandas as pd

    total = 0
    for dataset, url in EPU_SOURCES:
        if not refresh and _existing(conn, dataset):
            log.info("%s: rows exist, skipping", dataset)
            continue
        blob = _download((url,))
        if blob is None:
            continue
        try:
            df = pd.read_excel(io.BytesIO(blob))
        except Exception as e:
            log.error("%s: excel parse failed: %s", dataset, e)
            continue
        cols = {str(c).strip().lower(): c for c in df.columns}
        if "year" not in cols or "month" not in cols:
            log.error("%s: unexpected columns %s", dataset, list(df.columns)[:8])
            continue
        value_cols = [c for c in df.columns if c not in (cols["year"], cols["month"])]
        rows: list[dict] = []
        for _, r in df.iterrows():
            try:
                year, month = int(r[cols["year"]]), int(r[cols["month"]])
            except (TypeError, ValueError):
                continue
            d = f"{year:04d}-{month:02d}-01"
            for c in value_cols:
                val = r[c]
                if pd.isna(val):
                    continue
                try:
                    rows.append(
                        {
                            "country": "us" if dataset == "epu_us" else "world",
                            "series_id": str(c).strip().lower().replace(" ", "_")[:60],
                            "date": d,
                            "value": float(val),
                        }
                    )
                except (TypeError, ValueError):
                    continue
        total += _insert(conn, dataset, rows, "free download (policyuncertainty.com)")
        log.info("%s: wrote %d rows", dataset, len(rows))
    return total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["jst", "gpr", "epu"], default=None)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    eng = get_engine()
    loaders = {"jst": load_jst, "gpr": load_gpr, "epu": load_epu}
    with eng.connect() as conn:
        for name, fn in loaders.items():
            if args.only and name != args.only:
                continue
            fn(conn, args.refresh)
        conn.commit()
    with eng.connect() as conn:
        for ds in ("jst", "gpr", "epu_us", "epu_global"):
            log.info("final count %s: %d", ds, _existing(conn, ds))


if __name__ == "__main__":
    main()
