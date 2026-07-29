"""Backfill CFTC managed-money / leveraged-funds positioning (disaggregated commodities + TFF financials)
into cot_managed_money. Runs on the Fly worker. Idempotent."""
import sys, io, zipfile, csv, urllib.request
try: from app.db import get_engine
except ImportError: sys.path.insert(0,"/app"); from app.db import get_engine
from sqlalchemy import text

def colmap(header):
    idx={}
    for i,h in enumerate(header):
        hl=h.lower().strip().strip('"').replace(" ","_")   # normalize to underscore form
        if "market_and_exchange_names" in hl: idx["market"]=i
        elif "yyyy-mm-dd" in hl: idx["date"]=i
        elif "open_interest_all" in hl and "pct" not in hl and "change" not in hl: idx["oi"]=i
        # raw managed-money (disagg) / leveraged-funds (TFF) POSITION columns (exclude change/pct/traders/spread)
        elif ("m_money" in hl or "lev_money" in hl) and "positions_long_all" in hl: idx["long"]=i
        elif ("m_money" in hl or "lev_money" in hl) and "positions_short_all" in hl: idx["short"]=i
    return idx

def num(x):
    try: return float(str(x).strip().replace(",","")) if str(x).strip() not in ("",".") else None
    except: return None

def run():
    eng=get_engine()
    with eng.connect() as conn:
        conn.execute(text("""CREATE TABLE IF NOT EXISTS cot_managed_money (
            market_name TEXT NOT NULL, report_date TEXT NOT NULL, open_interest DOUBLE PRECISION,
            mm_long DOUBLE PRECISION, mm_short DOUBLE PRECISION, src TEXT,
            PRIMARY KEY (market_name, report_date))"""))
        conn.commit()
        total=0
        for src,tmpl in [("disagg","https://www.cftc.gov/files/dea/history/fut_disagg_txt_%d.zip"),
                         ("tff","https://www.cftc.gov/files/dea/history/fut_fin_txt_%d.zip")]:
            for yr in range(2010,2027):
                try:
                    req=urllib.request.Request(tmpl%yr,headers={"User-Agent":"research/1.0"})
                    z=zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(req,timeout=90).read()))
                    raw=z.read(z.namelist()[0]).decode("latin-1",errors="replace")
                except Exception as e:
                    print(f"{src} {yr}: DL FAIL {str(e)[:50]}",flush=True); continue
                rows=list(csv.reader(io.StringIO(raw))); idx=colmap(rows[0])
                if not all(k in idx for k in ("market","date","oi","long","short")):
                    print(f"{src} {yr}: hdr missing {[k for k in ('market','date','oi','long','short') if k not in idx]}",flush=True); continue
                batch=[]
                for r in rows[1:]:
                    if len(r)<=max(idx.values()): continue
                    m=r[idx["market"]].strip(); d=r[idx["date"]].strip()[:10]
                    if m and d: batch.append({"m":m,"d":d,"oi":num(r[idx["oi"]]),"l":num(r[idx["long"]]),"s":num(r[idx["short"]]),"src":src})
                for i in range(0,len(batch),1000):
                    conn.execute(text("INSERT INTO cot_managed_money (market_name,report_date,open_interest,mm_long,mm_short,src) "
                        "VALUES (:m,:d,:oi,:l,:s,:src) ON CONFLICT (market_name,report_date) DO NOTHING"),batch[i:i+1000])
                conn.commit(); total+=len(batch)
                if yr%5==0: print(f"{src} {yr}: cum {total}",flush=True)
        r=conn.execute(text("SELECT count(*),count(distinct market_name),min(report_date),max(report_date) FROM cot_managed_money")).fetchone()
        print(f"DONE cot_managed_money rows={r[0]} markets={r[1]} range={r[2]}..{r[3]}",flush=True)

run()
