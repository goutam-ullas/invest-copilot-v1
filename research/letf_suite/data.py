"""Data layer: FRED index/rate history + FMP real LETF prices, cached to disk."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache"
CACHE.mkdir(exist_ok=True)
ENV_PATH = ROOT.parents[1] / "services" / ".env"


def _env() -> dict[str, str]:
    env: dict[str, str] = {}
    try:
        for line in ENV_PATH.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except Exception:
        pass
    env.update({k: v for k, v in os.environ.items() if k.endswith("_API_KEY")})
    return env


def _get_json(url: str, timeout: int = 60):
    req = urllib.request.Request(url, headers={"User-Agent": "dawo-research/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fred_series(series_id: str, refresh: bool = False) -> pd.Series:
    """Daily FRED series -> float Series indexed by date (NaN rows dropped)."""
    fp = CACHE / f"fred_{series_id}.csv"
    if fp.exists() and not refresh:
        df = pd.read_csv(fp, parse_dates=["date"])
    else:
        key = _env()["FRED_API_KEY"]
        url = (
            f"https://api.stlouisfed.org/fred/series/observations?series_id={series_id}"
            f"&api_key={key}&file_type=json&observation_start=1900-01-01"
        )
        obs = _get_json(url)["observations"]
        df = pd.DataFrame(obs)[["date", "value"]]
        df["date"] = pd.to_datetime(df["date"])
        df.to_csv(fp, index=False)
    s = pd.to_numeric(df["value"], errors="coerce")
    s.index = pd.DatetimeIndex(df["date"])
    return s.dropna().rename(series_id)


def fmp_prices(symbol: str, refresh: bool = False) -> pd.DataFrame:
    """Dividend+split adjusted daily OHLC from FMP -> DataFrame indexed by date."""
    fp = CACHE / f"fmp_{symbol}.csv"
    if fp.exists() and not refresh:
        df = pd.read_csv(fp, parse_dates=["date"])
    else:
        key = _env()["FMP_API_KEY"]
        url = (
            "https://financialmodelingprep.com/stable/historical-price-eod/dividend-adjusted"
            f"?symbol={symbol}&from=1990-01-01&apikey={key}"
        )
        rows = _get_json(url)
        if isinstance(rows, dict):
            rows = rows.get("historical") or []
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date")
        df.to_csv(fp, index=False)
    df = df.sort_values("date").set_index("date")
    col = "adjClose" if "adjClose" in df.columns else "close"
    out = pd.DataFrame({"close": pd.to_numeric(df[col], errors="coerce")})
    return out.dropna()


def load_all(refresh: bool = False) -> dict:
    return {
        "ndx": fred_series("NASDAQ100", refresh),        # Nasdaq-100 price index, 1986-01-02+
        "comp": fred_series("NASDAQCOM", refresh),       # Nasdaq Composite, 1971-02-05+
        "tbill": fred_series("DTB3", refresh),           # 3M T-bill discount rate, 1954+
        "tqqq": fmp_prices("TQQQ", refresh),             # real, 2010-02-11+
        "sqqq": fmp_prices("SQQQ", refresh),             # real, 2010-02-11+
        "qqq": fmp_prices("QQQ", refresh),               # real, 1999-03-10+
    }


if __name__ == "__main__":
    for name, obj in load_all().items():
        idx = obj.index
        print(f"{name:6s} n={len(obj):6d}  {idx.min().date()} -> {idx.max().date()}")
