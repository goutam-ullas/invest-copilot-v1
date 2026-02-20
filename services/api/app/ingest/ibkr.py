import pandas as pd
from fastapi import HTTPException

def parse_ibkr_trades_csv(df: pd.DataFrame) -> pd.DataFrame:
    """
    Parse IBKR Trades CSV into normalized transactions.
    """

    cols = {c.lower().strip(): c for c in df.columns}

    required = [
        "symbol",
        "date/time",
        "quantity",
        "trade price",
        "buy/sell",
        "currency",
    ]

    for r in required:
        if r not in cols:
            raise HTTPException(status_code=400, detail=f"IBKR CSV missing column: {r}")

    out = pd.DataFrame()

    out["symbol"] = df[cols["symbol"]].astype(str).str.strip()

    out["trade_date"] = pd.to_datetime(
        df[cols["date/time"]], errors="coerce"
    ).dt.date

    if out["trade_date"].isna().any():
        raise HTTPException(status_code=400, detail="Invalid trade dates in IBKR CSV")

    bs = df[cols["buy/sell"]].astype(str).str.upper()
    out["type"] = bs.map({"BUY": "buy", "SELL": "sell"})

    if out["type"].isna().any():
        raise HTTPException(status_code=400, detail="Unknown BUY/SELL values in IBKR CSV")

    out["qty"] = pd.to_numeric(df[cols["quantity"]], errors="coerce").abs()
    out["price"] = pd.to_numeric(df[cols["trade price"]], errors="coerce")

    # Commission is optional
    out["fees"] = 0.0
    if "commission" in cols:
        out["fees"] = pd.to_numeric(df[cols["commission"]], errors="coerce").fillna(0).abs()

    out["currency"] = df[cols["currency"]].astype(str)

    # Optional dedupe ID
    out["external_id"] = None
    for k in ["tradeid", "orderid"]:
        if k in cols:
            out["external_id"] = df[cols[k]].astype(str)
            break

    out["source"] = "ibkr"

    return out
