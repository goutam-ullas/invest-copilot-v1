"""Render the research report to a self-contained HTML page."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

import charts
import backtest as B
import indicators as I
import strategies as S
import strategies_naive as N
import synth

OUT = Path(__file__).resolve().parent / "out"
imgs, decades = charts.build_all()
full = pd.read_csv(OUT / "results_full_sample.csv").set_index("strategy")
sweep = pd.read_csv(OUT / "robustness_param_sweep.csv").set_index("strategy")
oos = pd.read_csv(OUT / "robustness_is_oos.csv").set_index("strategy")
costs = pd.read_csv(OUT / "robustness_costs.csv").set_index("strategy")
mt = json.load(open(OUT / "robustness_multiple_testing.json"))
meta = json.load(open(OUT / "meta.json"))
cal = meta["calibration"]

_panel = synth.build(verbose=False)
_rf = synth.rf_daily(_panel.index)
_f = I.build_features(_panel["px"], _panel["r_idx"], _panel["r_tqqq"])
CMP = []
for (_k, (_fn, _)), (_k2, (_fn2, _)) in zip(S.REGISTRY.items(), N.REGISTRY.items()):
    _a = B.metrics(B.run(_fn(_f), _panel, _rf), _rf)
    _b = B.metrics(B.run(_fn2(_f), _panel, _rf), _rf)
    CMP.append({"rule": _k, "ns": _b["sharpe"], "es": _a["sharpe"],
                "nd": _b["max_dd"], "ed": _a["max_dd"],
                "nt": _b["turnover_yr"], "et": _a["turnover_yr"]})
_cmp = pd.DataFrame(CMP)
N_SHARPE_UP = int((_cmp.es > _cmp.ns).sum())
N_TURN_DOWN = int((_cmp.et < _cmp.nt).sum())
N_DD_UP = int((_cmp.ed > _cmp.nd + 0.01).sum())

DESC = {
 "S01 MA cross + deadband": ("Momentum", "50/200-day moving-average regime. Flips only once the averages separate by 1%, so it ignores the touch-and-retreat crossings that bleed a 3x book."),
 "S02 ROC asymmetric": ("Momentum", "63-day rate of change with a deliberately lopsided trigger: +2% to go long, &minus;8% to go short. The index drifts up, so a short must clear a higher bar."),
 "S03 Velocity + acceleration": ("Momentum", "Velocity (smoothed log-price slope) sets direction; acceleration vetoes it. Long while the trend moves and is not collapsing; 5-day minimum hold."),
 "S04 Multi-horizon ROC vote": ("Momentum", "ROC over 21/63/126/252 days votes. Exposure equals agreement, and a 2&ndash;2 split pays cash rather than taking a coin-flip 3x bet."),
 "S05 Trend + accel guard": ("Momentum", "Price against the 200-day, with acceleration as a circuit breaker &mdash; steps aside when the trend rolls over instead of waiting for the average to catch up."),
 "S06 Z-score reversion (raw)": ("Reversion", "Buy 1.5&sigma; below the 20-day mean, sell 1.5&sigma; above, exit at 0.5&sigma;. Left deliberately unfiltered as the control case."),
 "S07 ROC(3) shock fade": ("Reversion", "Fades a sharp 3-day move for 3 days, vol-scaled. Dip-buying runs in every regime; fading strength only below the 200-day."),
 "S08 Reversion within trend": ("Reversion", "Reversion that never fights the regime: buy dips above the 200-day, fade rips below it. Exits on mean-touch or a 10-day time stop."),
 "S09 Hybrid trend+reversion": ("Hybrid", "A 0.7 trend core with a 0.3 reversion tilt, vol-scaled. The tilt trims into blow-offs and adds into washouts without ever inverting the trend call."),
 "S10 Vol-targeted trend": ("Hybrid", "Trend direction, exposure sized to a 35% realised-vol target. The only rule that manages variance drag &mdash; the thing that actually kills a daily-reset fund."),
}
ORDER = list(DESC)


def pct(v, d=1):
    return f"{v*100:.{d}f}%"


def mult(v):
    return f"{v:,.0f}&times;" if v >= 1 else (f"{v:.3g}&times;" if v > 1e-6 else f"{v:.1e}&times;")


def dd_class(v):
    return "sev-hi" if v <= -0.95 else ("sev-md" if v <= -0.7 else "sev-lo")


# ---- strategy spec table
spec_rows = "".join(
    f'<tr><td class="id">{n.split()[0]}</td><td class="nm">{n.split(" ",1)[1]}</td>'
    f'<td><span class="tag t-{DESC[n][0].lower()}">{DESC[n][0]}</span></td>'
    f'<td class="desc">{DESC[n][1]}</td></tr>' for n in ORDER)

# ---- full sample table
fs_order = full.sort_values("sharpe", ascending=False).index
fs_rows = ""
for n in fs_order:
    r = full.loc[n]
    bench = r["kind"] == "benchmark"
    fs_rows += (
        f'<tr class="{"bench" if bench else ""}">'
        f'<td class="nm">{n}</td>'
        f'<td class="num">{mult(r["total_x"])}</td>'
        f'<td class="num">{pct(r["cagr"])}</td>'
        f'<td class="num">{pct(r["vol"],0)}</td>'
        f'<td class="num strong">{r["sharpe"]:.2f}</td>'
        f'<td class="num {dd_class(r["max_dd"])}">{pct(r["max_dd"],2)}</td>'
        f'<td class="num">{r["calmar"]:.2f}</td>'
        f'<td class="num">{pct(r["pct_short"],0)}</td>'
        f'<td class="num">{r["turnover_yr"]:.1f}</td></tr>')

# ---- OOS table
oos_rows = ""
for n in oos.sort_values("OOS_sharpe_00_26", ascending=False).index:
    r = oos.loc[n]
    up = r["decay"] > 0
    oos_rows += (
        f'<tr><td class="nm">{n}</td>'
        f'<td class="num">{r["IS_sharpe_71_99"]:.2f}</td>'
        f'<td class="num strong">{r["OOS_sharpe_00_26"]:.2f}</td>'
        f'<td class="num">{pct(r["IS_cagr"])}</td>'
        f'<td class="num">{pct(r["OOS_cagr"])}</td>'
        f'<td class="num {"up" if up else "down"}">{r["decay"]:+.2f}</td></tr>')

# ---- robustness table
rb_rows = ""
for n in ORDER:
    r = sweep.loc[n]
    c = costs.loc[n]
    rb_rows += (
        f'<tr><td class="nm">{n}</td>'
        f'<td class="num">{int(r["n_variants"])}</td>'
        f'<td class="num">{r["sharpe_median"]:.2f}</td>'
        f'<td class="num sub">{r["sharpe_min"]:.2f} &ndash; {r["sharpe_max"]:.2f}</td>'
        f'<td class="num {"up" if r["pct_variants_positive"]>0.9 else ("down" if r["pct_variants_positive"]<0.3 else "")}">'
        f'{pct(r["pct_variants_positive"],0)}</td>'
        f'<td class="num">{pct(c["5bp"])}</td>'
        f'<td class="num">{pct(c["50bp"])}</td></tr>')

# ---- naive vs engineered
cmp_rows = ""
for r in CMP:
    cmp_rows += (
        f'<tr><td class="nm">{r["rule"]}</td>'
        f'<td class="num">{r["ns"]:.2f}</td>'
        f'<td class="num {"up" if r["es"]>r["ns"] else "down"}">{r["es"]:.2f}</td>'
        f'<td class="num">{pct(r["nd"],0)}</td>'
        f'<td class="num {"up" if r["ed"]>r["nd"]+0.01 else ""}">{pct(r["ed"],0)}</td>'
        f'<td class="num">{r["nt"]:.1f}</td>'
        f'<td class="num {"up" if r["et"]<r["nt"] else ""}">{r["et"]:.1f}</td></tr>')

# ---- decade table
dec_rows = ""
for n in decades.index:
    cells = ""
    for c in decades.columns:
        v = decades.loc[n, c]
        if pd.isna(v):
            cells += '<td class="num heat na">&mdash;</td>'
        else:
            k = "h-vhi" if v >= 30 else "h-hi" if v >= 10 else "h-mid" if v >= 0 else "h-lo" if v >= -20 else "h-vlo"
            cells += f'<td class="num heat {k}">{v:.0f}</td>'
    dec_rows += f'<tr><td class="nm">{n}</td>{cells}</tr>'
dec_head = "".join(f"<th>{c}</th>" for c in decades.columns)

HTML = f"""<title>Fifty-Five Years of TQQQ</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:ital,wght@0,400;0,600;1,400&display=swap">
<style>
:root {{
  --bg:#FAFAFB; --surface:#FFFFFF; --surface-2:#F3F5F7;
  --ink:#0F1620; --ink-2:#3C4754; --muted:#6B7684;
  --line:#E3E7EC; --line-strong:#CBD2DA;
  --accent:#1A6FA8; --accent-soft:#E8F1F8;
  --good:#1F7A55; --bad:#B23440; --warn:#B4671E;
  --h-vhi:#BFE3CE; --h-hi:#DCEFE1; --h-mid:#F1F3F0; --h-lo:#F7DEDC; --h-vlo:#EFBCBB;
  --heat-ink:#12181f;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --bg:#0B1016; --surface:#121A23; --surface-2:#18222D;
    --ink:#E7ECF2; --ink-2:#B9C3CE; --muted:#818D9B;
    --line:#212C38; --line-strong:#31404F;
    --accent:#54AEE6; --accent-soft:#12293A;
    --good:#4FC08D; --bad:#E2727C; --warn:#DE9A4C;
    --h-vhi:#1E4D38; --h-hi:#1B3B2E; --h-mid:#222A31; --h-lo:#4A272C; --h-vlo:#6B2F35;
    --heat-ink:#E7ECF2;
  }}
}}
:root[data-theme="dark"] {{
  --bg:#0B1016; --surface:#121A23; --surface-2:#18222D;
  --ink:#E7ECF2; --ink-2:#B9C3CE; --muted:#818D9B;
  --line:#212C38; --line-strong:#31404F;
  --accent:#54AEE6; --accent-soft:#12293A;
  --good:#4FC08D; --bad:#E2727C; --warn:#DE9A4C;
  --h-vhi:#1E4D38; --h-hi:#1B3B2E; --h-mid:#222A31; --h-lo:#4A272C; --h-vlo:#6B2F35;
  --heat-ink:#E7ECF2;
}}
* {{ box-sizing:border-box; }}
body {{
  margin:0; background:var(--bg); color:var(--ink);
  font-family:"IBM Plex Sans",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:16px; line-height:1.65; -webkit-font-smoothing:antialiased;
}}
.wrap {{ max-width:1180px; margin:0 auto; padding:0 28px 96px; }}
.col {{ max-width:70ch; }}
h1,h2,h3 {{ font-family:"IBM Plex Serif",Georgia,serif; text-wrap:balance; }}

/* masthead */
header {{ border-bottom:2px solid var(--ink); padding:56px 0 26px; margin-bottom:38px; }}
.kicker {{ font-family:"IBM Plex Mono",monospace; font-size:11.5px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--accent); margin-bottom:20px; }}
h1 {{ font-size:clamp(38px,6vw,62px); line-height:1.03; margin:0 0 20px; font-weight:600;
  letter-spacing:-.02em; }}
.standfirst {{ font-size:20px; line-height:1.55; color:var(--ink-2); max-width:62ch; margin:0; }}
.byline {{ font-family:"IBM Plex Mono",monospace; font-size:11.5px; color:var(--muted);
  margin-top:28px; display:flex; flex-wrap:wrap; gap:8px 22px; }}

/* verdict panel */
.verdict {{ background:var(--surface); border:1px solid var(--line);
  border-left:3px solid var(--accent); padding:26px 30px; margin:0 0 46px; border-radius:2px; }}
.verdict h2 {{ margin:0 0 14px; font-size:16px; font-family:"IBM Plex Mono",monospace;
  letter-spacing:.1em; text-transform:uppercase; color:var(--accent); font-weight:500; }}
.verdict p {{ margin:0 0 12px; max-width:72ch; }}
.verdict p:last-child {{ margin-bottom:0; }}

section {{ margin:0 0 60px; }}
.eyebrow {{ font-family:"IBM Plex Mono",monospace; font-size:11px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--muted); display:block; margin-bottom:10px; }}
h2.sec {{ font-size:30px; margin:0 0 18px; font-weight:600; letter-spacing:-.01em; }}
h3 {{ font-size:19px; margin:34px 0 10px; font-weight:600; }}
p {{ margin:0 0 16px; }}
strong {{ font-weight:600; }}
em {{ font-style:italic; }}
a {{ color:var(--accent); }}

/* stat strip */
.stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(168px,1fr)); gap:1px;
  background:var(--line); border:1px solid var(--line); margin:26px 0 8px; }}
.stat {{ background:var(--surface); padding:18px 20px; }}
.stat .v {{ font-family:"IBM Plex Mono",monospace; font-size:27px; font-weight:500;
  letter-spacing:-.02em; font-variant-numeric:tabular-nums; line-height:1.15; }}
.stat .l {{ font-size:12px; color:var(--muted); margin-top:6px; line-height:1.4; }}
.stat.neg .v {{ color:var(--bad); }} .stat.pos .v {{ color:var(--good); }}

/* tables */
.scroll {{ overflow-x:auto; margin:22px 0 10px; border:1px solid var(--line);
  background:var(--surface); }}
table {{ border-collapse:collapse; width:100%; font-size:13.5px; min-width:640px; }}
th {{ font-family:"IBM Plex Mono",monospace; font-size:10.5px; letter-spacing:.09em;
  text-transform:uppercase; color:var(--muted); font-weight:500; text-align:left;
  padding:12px 13px; border-bottom:1px solid var(--line-strong); white-space:nowrap;
  background:var(--surface-2); }}
td {{ padding:10px 13px; border-bottom:1px solid var(--line); vertical-align:top; }}
tbody tr:last-child td {{ border-bottom:none; }}
.num {{ font-family:"IBM Plex Mono",monospace; font-variant-numeric:tabular-nums;
  text-align:right; white-space:nowrap; }}
th.num {{ text-align:right; }}
.nm {{ font-weight:500; white-space:nowrap; }}
.id {{ font-family:"IBM Plex Mono",monospace; color:var(--accent); font-weight:500; }}
.desc {{ color:var(--ink-2); font-size:13.5px; line-height:1.55; min-width:330px; }}
.strong {{ font-weight:600; }}
.sub {{ color:var(--muted); font-size:12.5px; }}
tr.bench td {{ background:var(--surface-2); color:var(--ink-2); font-style:italic; }}
table td.sev-hi {{ color:var(--bad); font-weight:600; font-style:normal; }}
table td.sev-md {{ color:var(--warn); font-style:normal; }}
table td.up {{ color:var(--good); font-weight:600; }}
table td.down {{ color:var(--bad); }}
.tag {{ font-family:"IBM Plex Mono",monospace; font-size:10.5px; letter-spacing:.06em;
  text-transform:uppercase; padding:3px 8px; border:1px solid var(--line-strong);
  border-radius:2px; white-space:nowrap; color:var(--ink-2); }}
.t-momentum {{ border-color:var(--accent); color:var(--accent); }}
.t-reversion {{ border-color:var(--warn); color:var(--warn); }}
.t-hybrid {{ border-color:var(--good); color:var(--good); }}
td.heat {{ text-align:center; color:var(--heat-ink); font-weight:500; }}
.h-vhi{{background:var(--h-vhi)}} .h-hi{{background:var(--h-hi)}} .h-mid{{background:var(--h-mid)}}
.h-lo{{background:var(--h-lo)}} .h-vlo{{background:var(--h-vlo)}} .na{{color:var(--muted)}}
caption {{ caption-side:bottom; text-align:left; font-size:12.5px; color:var(--muted);
  padding:11px 13px; border-top:1px solid var(--line); }}

figure {{ margin:26px 0; }}
figure img {{ width:100%; max-width:100%; display:block; border:1px solid var(--line);
  background:#fff; border-radius:2px; }}
figcaption {{ font-size:12.5px; color:var(--muted); margin-top:9px; line-height:1.5; }}

.callout {{ border:1px solid var(--line); border-left:3px solid var(--warn);
  background:var(--surface); padding:20px 24px; margin:26px 0; border-radius:2px; }}
.callout .eyebrow {{ color:var(--warn); }}
.callout p:last-child {{ margin-bottom:0; }}
ul {{ margin:0 0 16px; padding-left:20px; }} li {{ margin-bottom:9px; }}
code {{ font-family:"IBM Plex Mono",monospace; font-size:.88em; background:var(--surface-2);
  padding:1px 5px; border-radius:2px; }}
pre {{ background:var(--surface); border:1px solid var(--line); padding:16px 18px;
  overflow-x:auto; font-family:"IBM Plex Mono",monospace; font-size:12.5px; line-height:1.6;
  border-radius:2px; }}
pre code {{ background:none; padding:0; }}
footer {{ border-top:1px solid var(--line); padding-top:22px; margin-top:66px;
  font-size:12.5px; color:var(--muted); }}
@media (max-width:640px) {{ .wrap {{ padding:0 18px 60px; }} h1 {{ font-size:34px; }}
  .standfirst {{ font-size:17px; }} }}
</style>

<div class="wrap">
<header>
  <div class="kicker">Backtest &middot; Nasdaq-100 &middot; 1971&ndash;2026</div>
  <h1>Fifty-five years of TQQQ</h1>
  <p class="standfirst">Ten momentum and mean-reversion rules, trading nothing but a 3&times; long and a 3&times; short Nasdaq fund. The strategies matter far less than one structural fact: leverage does not survive on its own.</p>
  <div class="byline">
    <span>14,003 trading days</span><span>Feb 1971 &ndash; Aug 2026</span>
    <span>Real fund prices from Feb 2010</span><span>5bp one-way costs</span>
  </div>
</header>

<div class="verdict">
  <h2>What the test found</h2>
  <p><strong>Buy-and-hold on either fund is the losing baseline.</strong> Held straight through, TQQQ compounds at {pct(full.loc["BH TQQQ (buy & hold)","cagr"])} a year but takes a <strong>{pct(full.loc["BH TQQQ (buy & hold)","max_dd"],2)}</strong> drawdown on the way &mdash; a wipeout it needed thirteen years to climb out of. SQQQ held long-term loses {pct(abs(full.loc["BH SQQQ (buy & hold)","cagr"]))} a year and ends at {mult(full.loc["BH SQQQ (buy & hold)","total_x"])} its starting value. There is no version of this where you simply own the instrument.</p>
  <p><strong>Over the whole 55 years, one rule beats everything.</strong> S10, trend direction sized to a volatility target, returns {mult(full.loc["S10 Vol-targeted trend","total_x"])} against {mult(full.loc["BH Nasdaq index (1x)","total_x"])} for the plain index and {mult(full.loc["BH TQQQ (buy & hold)","total_x"])} for buy-and-hold TQQQ &mdash; with a smaller drawdown than either.</p>
  <p><strong>But split the sample and most of that edge is history.</strong> Eight of the ten rules were weaker after 2000 than before it, several catastrophically. Out of sample, only S09 &mdash; a trend core with a reversion tilt &mdash; beats simply owning the unlevered index on return, Sharpe and drawdown at once. Treat that as the honest expectation, and the 55-year table as the ceiling.</p>
</div>

<section>
  <span class="eyebrow">The data problem</span>
  <h2 class="sec">You asked for 60 years. 55.5 exist.</h2>
  <div class="col">
  <p>TQQQ and SQQQ began trading on <strong>11 February 2010</strong>. The Nasdaq-100 index itself only starts in 1985, and the longest continuous Nasdaq series available is the Composite, from <strong>5 February 1971</strong>. That is 55.5 years &mdash; the hard ceiling on this question, and where the backtest starts. Nothing was invented to fill the gap to 60.</p>
  <p>The series is built in three layers, most trustworthy first:</p>
  <ul>
    <li><strong>2010&ndash;2026 &mdash; real fund prices.</strong> Actual dividend-adjusted TQQQ and SQQQ closes. No modelling at all.</li>
    <li><strong>1986&ndash;2010 &mdash; simulated on the real Nasdaq-100.</strong> Daily-reset mechanics: <code>3 &times; index &minus; financing &minus; fees</code>, with 3-month T-bill financing.</li>
    <li><strong>1971&ndash;1986 &mdash; simulated on the Nasdaq Composite,</strong> chained to the index level. The Composite is broader and calmer than the Nasdaq-100, so this leg is the weakest evidence in the study and is always reported separately.</li>
  </ul>
  <p>The simulation is not assumed to work &mdash; it is checked against the real funds over the 16-year overlap:</p>
  </div>
  <div class="stats">
    <div class="stat"><div class="v">{cal["TQQQ"]["realized_beta"]:+.2f}</div><div class="l">TQQQ realised beta to the index (target +3.00)</div></div>
    <div class="stat"><div class="v">{cal["SQQQ"]["realized_beta"]:+.2f}</div><div class="l">SQQQ realised beta (target &minus;3.00)</div></div>
    <div class="stat"><div class="v">{cal["TQQQ"]["corr"]:.4f}</div><div class="l">Correlation, simulated vs real TQQQ daily returns</div></div>
    <div class="stat"><div class="v">{cal["TQQQ"]["tracking_err_annual"]*100:.1f}%</div><div class="l">Annual tracking error vs the real fund</div></div>
  </div>
  <p class="sub" style="font-size:12.5px;color:var(--muted);margin-top:10px;">Both funds deliver noticeably less than their stated 3&times;, which is itself a finding: the label is a daily target, not a realised exposure.</p>
</section>

<section>
  <span class="eyebrow">The suite</span>
  <h2 class="sec">Ten rules</h2>
  <div class="col">
  <p>All ten read the same four inputs from the <em>underlying index</em> &mdash; rate of change, velocity, acceleration and moving averages &mdash; and never from the leveraged fund, whose own path is distorted by the daily reset. A positive signal buys TQQQ, a negative one buys SQQQ, and zero sits in T-bills.</p>
  <p>Each rule also carries four corrections that every leveraged book needs, chosen from the mechanics rather than from the results: a <strong>deadband</strong> against whipsaw, a <strong>minimum hold</strong> against sign-chatter, a <strong>gate on the short leg</strong> because a rising index makes SQQQ structurally expensive to hold, and <strong>volatility scaling</strong> against variance drag.</p>
  </div>
  <div class="scroll"><table>
    <thead><tr><th>#</th><th>Rule</th><th>Family</th><th>What it does</th></tr></thead>
    <tbody>{spec_rows}</tbody>
  </table></div>
</section>

<section>
  <span class="eyebrow">Results</span>
  <h2 class="sec">The full 55 years</h2>
  <div class="scroll"><table>
    <thead><tr><th>Strategy</th><th class="num">Growth of $1</th><th class="num">CAGR</th>
      <th class="num">Vol</th><th class="num">Sharpe</th><th class="num">Max DD</th>
      <th class="num">Calmar</th><th class="num">% short</th><th class="num">Turnover/yr</th></tr></thead>
    <tbody>{fs_rows}</tbody>
    <caption>Feb 1971 &ndash; Aug 2026. Costs 5bp one-way; idle cash earns 3-month T-bills. Signals act one close later, so no rule sees the return it trades on. Benchmarks italicised.</caption>
  </table></div>
  <figure>
    <img src="data:image/png;base64,{imgs['equity']}" alt="Growth of $1 from 1971 to 2026 on a log scale">
    <figcaption>Every strategy spends the 2000&ndash;2002 crash deciding its fate. Buy-and-hold TQQQ (grey) falls off the top of the chart and takes until 2015 to recover; SQQQ (black) exits the bottom in 1996 and never returns.</figcaption>
  </figure>
  <figure>
    <img src="data:image/png;base64,{imgs['drawdown']}" alt="Drawdown of the leading strategies against benchmarks">
    <figcaption>Drawdown is where leverage is actually paid for. The vol-targeted rule caps its worst loss near {pct(abs(full.loc["S10 Vol-targeted trend","max_dd"]),0)} against a near-total loss for the passive fund.</figcaption>
  </figure>
</section>

<section>
  <span class="eyebrow">The real test</span>
  <h2 class="sec">What survived out of sample</h2>
  <div class="col">
  <p>A 55-year table flatters whatever happened to suit the early decades. Splitting at 2000 &mdash; roughly half the history each side, and the dividing line between the Nasdaq's cheap-momentum era and everything since &mdash; is far more informative than the total.</p>
  <p>The result is unkind. <strong>Eight of ten rules decayed</strong>, and the strongest in-sample performers decayed hardest: S03 and S05, with in-sample Sharpes of {oos.loc["S03 Velocity + acceleration","IS_sharpe_71_99"]:.2f} and {oos.loc["S05 Trend + accel guard","IS_sharpe_71_99"]:.2f}, both went <em>negative</em> after 2000. That ordering &mdash; best before, worst after &mdash; is the signature of a pattern that was a feature of one era rather than a durable one.</p>
  </div>
  <div class="scroll"><table>
    <thead><tr><th>Strategy</th><th class="num">Sharpe 71&ndash;99</th><th class="num">Sharpe 00&ndash;26</th>
      <th class="num">CAGR 71&ndash;99</th><th class="num">CAGR 00&ndash;26</th><th class="num">Change</th></tr></thead>
    <tbody>{oos_rows}</tbody>
    <caption>Sorted by out-of-sample Sharpe. For reference over 2000&ndash;2026: the unlevered Nasdaq index returned 8.1% a year at Sharpe 0.35 with an 82.9% drawdown; buy-and-hold TQQQ returned &minus;3.1% a year.</caption>
  </table></div>
  <figure>
    <img src="data:image/png;base64,{imgs['decay']}" alt="In-sample versus out-of-sample Sharpe ratio for each strategy">
    <figcaption>Points below the diagonal got worse after 2000. Only S09, S07 and S08 improved &mdash; and those three were the weakest before 2000, which is the opposite of a rule you would have picked in 1999.</figcaption>
  </figure>
  <div class="callout">
    <span class="eyebrow">The one that held up</span>
    <p><strong>S09, the hybrid, is the only rule that beats owning the plain index on every dimension out of sample:</strong> {pct(oos.loc["S09 Hybrid trend+reversion","OOS_cagr"])} a year against 8.1%, Sharpe {oos.loc["S09 Hybrid trend+reversion","OOS_sharpe_00_26"]:.2f} against 0.35, and a 48% worst drawdown against 83%. It is also the rule that looked <em>mediocre</em> in-sample (Sharpe {oos.loc["S09 Hybrid trend+reversion","IS_sharpe_71_99"]:.2f}) &mdash; so nothing about the 1971&ndash;1999 data would have led you to it. That is a genuine out-of-sample result and simultaneously a warning about how it was found.</p>
    <p>Its edge is not one lucky year: drop any single year from 2000&ndash;2026 and it still beats the index by between 1.1 and 5.2 percentage points a year. But look at <em>where</em> the edge comes from and the character is clear &mdash; S09 beats the index in only 13 of 27 years, and its wins are concentrated in the wreckage. In 2000, 2001, 2002, 2008 and 2022, when the index fell between 33% and 42%, S09 returned +17%, +23%, +17%, &minus;5% and &minus;18%. In placid up-years it lags badly. This is drawdown insurance, not a return engine, and it is priced accordingly in the calm years.</p>
  </div>
</section>

<section>
  <span class="eyebrow">Stability</span>
  <h2 class="sec">Are these real, or tuned?</h2>
  <div class="col">
  <p>A backtest with hand-picked parameters proves nothing. Every rule was therefore re-run across its full parameter grid, at costs from zero to 50bp, and against a luck benchmark.</p>
  <p>The column that matters is <strong>% of variants positive</strong>. A rule that only works at one setting is an artefact. S10 and S01 work at <em>every</em> setting tested; S06, raw mean reversion, works at almost none &mdash; it is not mistuned, it is simply wrong for a 3&times; instrument.</p>
  </div>
  <div class="scroll"><table>
    <thead><tr><th>Strategy</th><th class="num">Variants</th><th class="num">Median Sharpe</th>
      <th class="num">Range</th><th class="num">% positive</th><th class="num">CAGR @5bp</th>
      <th class="num">CAGR @50bp</th></tr></thead>
    <tbody>{rb_rows}</tbody>
    <caption>Each rule re-run over its full parameter grid on the full sample. The last two columns show CAGR at realistic and at punitive trading costs.</caption>
  </table></div>
  <h3>Did the engineering actually help?</h3>
  <div class="col">
  <p>Each rule also exists in a textbook form with none of the four corrections applied
  (<code>strategies_naive.py</code>). Running both is the fairest test of whether the
  leveraged-fund adjustments earn their place &mdash; and the answer is more qualified than
  expected.</p>
  </div>
  <div class="scroll"><table>
    <thead><tr><th>Rule</th><th class="num">Sharpe naive</th><th class="num">Sharpe engineered</th>
      <th class="num">Max DD naive</th><th class="num">Max DD engineered</th>
      <th class="num">Turnover naive</th><th class="num">Turnover engineered</th></tr></thead>
    <tbody>{cmp_rows}</tbody>
    <caption>Full sample. Green marks the engineered version improving on the naive one.</caption>
  </table></div>
  <div class="col">
  <p>The corrections raised Sharpe in only <strong>{N_SHARPE_UP} of 10</strong> rules &mdash;
  S10 is actually <em>better</em> ungoverned on this metric. What they reliably bought was
  the other two columns: lower turnover in <strong>{N_TURN_DOWN} of 10</strong>, and the
  drawdown improvements that matter most, S07 from &minus;89% to &minus;40% and S09 from a
  total loss to &minus;77%. That is the honest summary: this engineering is risk control, not
  alpha. It is what lets a rule still be solvent in 2003 rather than what makes it earn more.</p>
  </div>

  <h3>The luck bar</h3>
  <div class="col">
  <p>Testing ten strategies means the best one is flattered by selection alone. To size that, 400 rounds of ten random strategies were run &mdash; each keeping a real strategy's position sizes and holding periods but randomising direction in 63-day blocks, so turnover and trade structure are preserved and only the skill is removed.</p>
  </div>
  <div class="stats">
    <div class="stat"><div class="v">{mt["random_best_mean"]:.2f}</div><div class="l">Best-of-ten Sharpe from pure luck, average</div></div>
    <div class="stat"><div class="v">{mt["random_best_p95"]:.2f}</div><div class="l">95th percentile &mdash; the bar to clear</div></div>
    <div class="stat pos"><div class="v">{mt["actual_best_sharpe"]:.2f}</div><div class="l">Best actual strategy (S10) &mdash; clears it</div></div>
  </div>
  <p class="sub" style="font-size:13px;color:var(--ink-2);margin-top:16px;max-width:70ch;">S10 clears the luck bar on the full sample. It does not clear it out of sample, where its Sharpe falls to {oos.loc["S10 Vol-targeted trend","OOS_sharpe_00_26"]:.2f}. Both statements are true and the second is the more relevant one.</p>
</section>

<section>
  <span class="eyebrow">Regimes</span>
  <h2 class="sec">Decade by decade</h2>
  <div class="scroll"><table>
    <thead><tr><th>Strategy</th>{dec_head}</tr></thead>
    <tbody>{dec_rows}</tbody>
    <caption>Annualised return, % per year, by decade. The 2020s column is partial (to Aug 2026).</caption>
  </table></div>
  <div class="col">
  <p>The 2000s column is the whole argument. Buy-and-hold TQQQ loses <strong>48% a year for ten years</strong> &mdash; a decade that ends with 0.14% of the starting capital. Only S07 and S09 make money through it, and they do so by being out of the market most of the time.</p>
  <p>The mirror image is the 2010s and 2020s, where buy-and-hold beats nine of the ten rules. Any strategy that reduces exposure is guaranteed to lag a market that only goes up. What it buys you is the ability to still be solvent when one doesn't.</p>
  </div>
  <figure>
    <img src="data:image/png;base64,{imgs['decades']}" alt="Heat map of annualised return by decade for each strategy">
    <figcaption>Green is not the goal; the absence of a dark red column is. Only S07, S09 and the blend avoid a catastrophic decade.</figcaption>
  </figure>
</section>

<section>
  <span class="eyebrow">Reading this honestly</span>
  <h2 class="sec">What this does and does not establish</h2>
  <div class="col">
  <h3>Reasonably established</h3>
  <ul>
    <li>Holding either fund long-term is ruinous, and the short fund is ruinous quickly. This holds in every window, in real prices and simulated ones.</li>
    <li>Raw symmetric mean reversion does not survive 3&times; compounding. It fails at nearly every parameter setting, in every decade, in both halves of the sample.</li>
    <li>Trend direction plus volatility sizing dominates trend direction alone. This is mechanical, not empirical &mdash; variance drag scales with the square of leverage.</li>
    <li>The short leg is worth very little. The strongest rules spend under 16% of their time in SQQQ, and the ones that shorted more were the ones that failed.</li>
  </ul>
  <h3>Not established</h3>
  <ul>
    <li><strong>That any of these will work going forward.</strong> The out-of-sample decay is severe and systematic, and 55 years contains only a handful of genuinely independent regimes.</li>
    <li><strong>That the pre-2010 numbers are achievable.</strong> They assume you could trade a fund that did not exist, at 5bp, with no borrow limits or halts. In October 1987 the simulated TQQQ falls 45.3% in one day; a real fund might not have reopened.</li>
    <li><strong>That S09 is better than S10.</strong> S09 wins out of sample, S10 wins overall. With one crash apiece in each window, that is a sample of about two.</li>
    <li><strong>That the pre-1986 leg means much.</strong> It rests on a Composite-to-Nasdaq-100 splice across different index construction.</li>
  </ul>
  </div>
  <div class="callout">
    <span class="eyebrow">Note</span>
    <p>This is research code and a historical measurement, not investment advice, and a backtest is not a forecast. Leveraged ETFs are designed for single-day exposure; the drawdowns above are what holding them through a bad decade actually looked like.</p>
  </div>
</section>

<section>
  <span class="eyebrow">Reproducing it</span>
  <h2 class="sec">Running the code</h2>
  <div class="col">
  <p>Everything lives in <code>research/letf_suite/</code> and pulls its own data from FRED and FMP on first run, caching to disk.</p>
  </div>
  <pre><code>cd research/letf_suite
python audit.py            # 17 correctness checks -- run this first
python synth.py            # build + validate the 55-year fund series
python run.py              # full sample and per-window result tables
python run_robustness.py   # sweeps, costs, in/out-of-sample, luck bar
python make_report.py      # regenerate this page</code></pre>
  <div class="col">
  <p><code>audit.py</code> is the check that matters. It corrupts every price after a cut date and confirms no signal before that date moves by even 1e-12 &mdash; all ten pass exactly. It also verifies that a position is decided from the prior close, that a long-to-short flip is charged two units of turnover rather than one, and that no single day in 55 years takes either fund to zero.</p>
  </div>
</section>

<footer>
  Sources: FRED (Nasdaq-100 NASDAQ100, Nasdaq Composite NASDAQCOM, 3-month T-bill DTB3),
  FMP (dividend-adjusted TQQQ/SQQQ/QQQ daily closes).
  Panel {meta["panel_start"]} to {meta["panel_end"]}, {len(pd.read_csv(OUT/"equity_curves.csv")):,} trading days.
</footer>
</div>
"""

(OUT / "report.html").write_text(HTML)
print(f"wrote {OUT/'report.html'} ({len(HTML):,} bytes)")
