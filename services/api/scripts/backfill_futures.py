"""Backfill front-month continuous futures (free, yfinance) into market_price_daily as '@SYM'. E7/10x-plan 2A."""
import sys; sys.path.insert(0,"/app")
FUT = {"CL=F":"@CL","GC=F":"@GC","SI=F":"@SI","NG=F":"@NG","HG=F":"@HG","ZC=F":"@ZC",
       "ZN=F":"@ZN","ZB=F":"@ZB","ZT=F":"@ZT","6E=F":"@6E","6J=F":"@6J","6B=F":"@6B","ES=F":"@ES","NQ=F":"@NQ",
       # @ZF (5y note) kept for the rates-CURVATURE pod (DV01-neutral @ZT/@ZF/@ZN butterfly). NOTE: the wider COT
       # deepening was tried (14->39 markets) and REJECTED (degraded the pod 0.295->-0.056); those +24 =F legs
       # remain backfilled in prod but are dropped from the maintained refresh here since cot_pod stays at 14.
       "ZF=F":"@ZF"}
from datetime import date
from app.data.market_data import _upsert_history_rows
from app.db import get_engine
from sqlalchemy import text
from scripts.backfill_price_history_deep import _fetch_yf_closes
today=date.today().isoformat()
for yf_sym,store in FUT.items():
    try:
        rows=_fetch_yf_closes(yf_sym,"2005-01-01",today)
        n=_upsert_history_rows(store,"us","yfinance",rows) if rows else 0
        print(f"{yf_sym}->{store}: fetched={len(rows)}",flush=True)
    except Exception as e: print(f"{yf_sym}: ERR {str(e)[:80]}",flush=True)
with get_engine().connect() as c:
    for _,s in FUT.items():
        r=c.execute(text("SELECT count(*),min(ts),max(ts) FROM market_price_daily WHERE symbol=:s AND region='us'"),{"s":s}).fetchone()
        print(f"  {s}: rows={r[0]} {str(r[1])[:10]}..{str(r[2])[:10]}")
