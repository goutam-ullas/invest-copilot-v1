"""Is the ftd_pod TRADABILITY GUARD actually excluding anything?

EXTREME_INTENSITY=0.20 was calibrated against FTD_shares/DOLLAR_volume. After the denominator was
corrected to share volume the constant no longer means what it did, so it had to be re-checked.

THE ANSWER WAS WORSE THAN THE QUESTION. On the OLD scale it excluded 0.0000% of names -- the guard
the module docstring calls "mandatory ... this is how LOWVOL was correctly rejected" was INERT, so
`exclude_extreme=True` was a no-op and the "tradable" book equalled the untradable one. A wrong
denominator gives a wrong number; an inert guard gives FALSE ASSURANCE.

    python scripts/measure_ftd_extreme_threshold.py
"""
import sys, pathlib, statistics as st
sys.path.insert(0, "${PROJECT_ROOT}/services/api")
from dotenv import load_dotenv
load_dotenv("${PROJECT_ROOT}/services/.env")
from app.evals import ftd_pod as fp
from app.db import get_engine
with get_engine().connect() as conn:
    ftd, adv, ret, shv = fp._load(conn)
months = sorted({m for r in ret.values() for m in r})
months = [m for m in months if m >= "2010-01"][::6]
old_ex, new_ex, new_p99 = [], [], []
for t in months:
    o = fp._intensity_at(t, ftd, adv, shv, legacy_dollar_denominator=True)
    n = fp._intensity_at(t, ftd, adv, shv)
    if len(o) < 50 or len(n) < 50: continue
    old_ex.append(sum(1 for v in o.values() if v > fp.EXTREME_INTENSITY)/len(o))
    new_ex.append(sum(1 for v in n.values() if v > fp.EXTREME_INTENSITY)/len(n))
    vs = sorted(n.values()); new_p99.append(vs[int(len(vs)*0.99)])
print(f"months sampled: {len(old_ex)}")
print(f"OLD scale: median fraction excluded by EXTREME_INTENSITY=0.20 : {st.median(old_ex):.4%}")
print(f"NEW scale: median fraction excluded by the SAME 0.20          : {st.median(new_ex):.4%}")
print(f"NEW scale: median p99 intensity                               : {st.median(new_p99):.4f}")
