"""Self-contained CFTC COT (legacy futures-only) historical backfill -> cot_positioning. Runs on the Fly worker
(egress + Neon). Idempotent. NEVER trades."""
import sys, io, zipfile, csv, urllib.request
try:
    from app.db import get_engine
except ImportError:
    sys.path.insert(0, "/app"); from app.db import get_engine
from sqlalchemy import text

START_YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
END_YEAR = int(sys.argv[2]) if len(sys.argv) > 2 else 2026

def _colmap(header):
    idx = {}
    for i, h in enumerate(header):
        hl = h.lower().strip().strip('"')
        if "market and exchange names" in hl or "market_and_exchange_names" in hl:
            idx["market"] = i
        elif "yyyy-mm-dd" in hl:
            idx["date"] = i
        elif "open interest (all)" in hl and "%" not in hl and "change" not in hl:
            idx["oi"] = i
        elif "noncommercial positions-long (all)" in hl or "noncomm_positions_long_all" in hl:
            idx["ncl"] = i
        elif "noncommercial positions-short (all)" in hl or "noncomm_positions_short_all" in hl:
            idx["ncs"] = i
        elif ("commercial positions-long (all)" in hl or "comm_positions_long_all" in hl) and "noncomm" not in hl:
            idx["cl"] = i
        elif ("commercial positions-short (all)" in hl or "comm_positions_short_all" in hl) and "noncomm" not in hl:
            idx["cs"] = i
    return idx

def _num(x):
    try:
        return float(str(x).strip().replace(",", "")) if str(x).strip() not in ("", ".") else None
    except Exception:
        return None

def _ensure(conn):
    conn.execute(text("""CREATE TABLE IF NOT EXISTS cot_positioning (
        market_name TEXT NOT NULL, report_date TEXT NOT NULL, open_interest DOUBLE PRECISION,
        noncomm_long DOUBLE PRECISION, noncomm_short DOUBLE PRECISION,
        comm_long DOUBLE PRECISION, comm_short DOUBLE PRECISION,
        PRIMARY KEY (market_name, report_date))"""))
    conn.commit()

def run():
    eng = get_engine()
    with eng.connect() as conn:
        _ensure(conn)
        total = 0
        for yr in range(START_YEAR, END_YEAR + 1):
            url = f"https://www.cftc.gov/files/dea/history/deacot{yr}.zip"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "research/1.0"})
                data = urllib.request.urlopen(req, timeout=90).read()
                z = zipfile.ZipFile(io.BytesIO(data))
                raw = z.read(z.namelist()[0]).decode("latin-1", errors="replace")
            except Exception as e:
                print(f"{yr}: DOWNLOAD FAIL {str(e)[:60]}", flush=True); continue
            rdr = csv.reader(io.StringIO(raw))
            rows = list(rdr)
            idx = _colmap(rows[0])
            need = ("market", "date", "oi", "ncl", "ncs", "cl", "cs")
            if not all(k in idx for k in need):
                print(f"{yr}: HEADER MISSING {[k for k in need if k not in idx]}", flush=True); continue
            batch = []
            for r in rows[1:]:
                if len(r) <= max(idx.values()):
                    continue
                mkt = r[idx["market"]].strip()
                d = r[idx["date"]].strip()[:10]
                if not mkt or not d:
                    continue
                batch.append({"m": mkt, "d": d, "oi": _num(r[idx["oi"]]),
                              "ncl": _num(r[idx["ncl"]]), "ncs": _num(r[idx["ncs"]]),
                              "cl": _num(r[idx["cl"]]), "cs": _num(r[idx["cs"]])})
            for i in range(0, len(batch), 1000):
                conn.execute(text("""INSERT INTO cot_positioning
                    (market_name, report_date, open_interest, noncomm_long, noncomm_short, comm_long, comm_short)
                    VALUES (:m,:d,:oi,:ncl,:ncs,:cl,:cs) ON CONFLICT (market_name, report_date) DO NOTHING"""),
                    batch[i:i+1000])
            conn.commit()
            total += len(batch)
            print(f"{yr}: {len(batch)} rows (cum {total})", flush=True)
        r = conn.execute(text("SELECT count(*), count(distinct market_name), min(report_date), max(report_date) FROM cot_positioning")).fetchone()
        print(f"DONE cot_positioning: rows={r[0]} markets={r[1]} range={r[2]}..{r[3]}", flush=True)

if __name__ == "__main__":
    run()
