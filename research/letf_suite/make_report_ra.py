"""Render the risk-adjusted (walk-forward) report."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

import charts_ra
import indicators as I
import synth
import walkforward as W
from report_css import CSS

OUT = Path(__file__).resolve().parent / "out"

panel = synth.build(verbose=False)
rf = synth.rf_daily(panel.index)
feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])
sigs = pd.read_csv(OUT / "wf_signals.csv", index_col=0, parse_dates=True)
imgs = charts_ra.build(panel, rf, feats, sigs)

wf = pd.read_csv(OUT / "wf_results.csv")
harness = pd.read_csv(OUT / "wfr_harness.csv")
metric = pd.read_csv(OUT / "wfr_metric.csv")
costs = pd.read_csv(OUT / "wfr_costs.csv")
subp = pd.read_csv(OUT / "wfr_subperiods.csv")
volt = pd.read_csv(OUT / "wfr_voltarget.csv")
subs = json.load(open(OUT / "wfr_subsets.json"))
expo = json.load(open(OUT / "wfr_exposure.json"))
cal = json.load(open(OUT / "meta.json"))["calibration"]

P15 = wf.set_index("strategy").loc["PORTFOLIO @15% vol"]
IDX = wf.set_index("strategy").loc["— Nasdaq index 1x (reference)"]
TQ = wf.set_index("strategy").loc["— TQQQ held (reference)"]

DESC = {
 "M1 MA trend": ("Momentum", "50/200-day moving-average regime with a deadband, so the book flips on genuine separation rather than every touch."),
 "M2 ROC momentum": ("Momentum", "63-day rate of change with an asymmetric trigger &mdash; a short must clear a higher bar than a long."),
 "M3 Velocity+acceleration": ("Momentum", "Velocity (smoothed log-price slope) sets direction; acceleration vetoes it when the trend is decaying."),
 "M4 Multi-horizon ROC": ("Momentum", "ROC across 21/63/126/252 days votes; exposure equals agreement, and a split vote pays cash."),
 "M5 Trend + accel guard": ("Momentum", "200-day trend with acceleration as a circuit breaker, stepping aside before the average catches up."),
 "R6 Z-score reversion": ("Reversion", "Symmetric reversion around the 20-day mean with a hysteresis band."),
 "R7 ROC(3) shock fade": ("Reversion", "Fades a sharp 3-day move for a fixed holding period."),
 "R8 Reversion in trend": ("Reversion", "Buys dips above the 200-day and fades rips below it, with a time stop."),
 "H9 Trend + reversion": ("Hybrid", "Trend core with a reversion tilt that trims into blow-offs and adds into washouts."),
 "H10 Sleeve ensemble": ("Hybrid", "Momentum and reversion sleeves averaged into one direction before sizing."),
}


def pct(v, d=1):
    return f"{v*100:.{d}f}%"


def mult(v):
    return f"{v:,.0f}&times;" if v >= 1 else f"{v:.3g}&times;"


def num(v, d=2):
    return f"{v:.{d}f}"


spec_rows = "".join(
    f'<tr><td class="id">{n.split()[0]}</td><td class="nm">{n.split(" ",1)[1]}</td>'
    f'<td><span class="tag t-{DESC[n][0].lower()}">{DESC[n][0]}</span></td>'
    f'<td class="desc">{DESC[n][1]}</td></tr>' for n in DESC)

wf_rows = ""
for _, r in wf.iterrows():
    ref = r["strategy"].startswith("—")
    port = r["strategy"].startswith("PORTFOLIO")
    cls = "bench" if ref else ""
    nm = f'<strong>{r["strategy"]}</strong>' if port else r["strategy"]
    wf_rows += (
        f'<tr class="{cls}"><td class="nm">{nm}</td>'
        f'<td class="num">{mult(r["total_x"])}</td>'
        f'<td class="num">{pct(r["cagr"])}</td>'
        f'<td class="num">{pct(r["vol"])}</td>'
        f'<td class="num strong">{num(r["sharpe"])}</td>'
        f'<td class="num">{num(r["sortino"])}</td>'
        f'<td class="num">{num(r["calmar"])}</td>'
        f'<td class="num {"sev-hi" if r["max_dd"]<=-0.8 else ("sev-md" if r["max_dd"]<=-0.4 else "")}">'
        f'{pct(r["max_dd"])}</td>'
        f'<td class="num">{num(r["ulcer"])}</td>'
        f'<td class="num">{pct(r["pos_years"],0)}</td></tr>')


def simple_rows(df, label_col, cols):
    out = ""
    for _, r in df.iterrows():
        out += f'<tr><td class="nm">{r[label_col]}</td>'
        for c, f in cols:
            out += f'<td class="num">{f(r[c])}</td>'
        out += "</tr>"
    return out


PCT = lambda v: pct(v)
NUM = lambda v: num(v)
MUL = lambda v: mult(v)

harness_rows = simple_rows(harness, "strategy",
    [("total_x", MUL), ("cagr", PCT), ("vol", PCT), ("sharpe", NUM), ("sortino", NUM),
     ("calmar", NUM), ("max_dd", PCT)])
metric_rows = simple_rows(metric, "strategy",
    [("cagr", PCT), ("sharpe", NUM), ("sortino", NUM), ("calmar", NUM), ("max_dd", PCT)])
cost_rows = simple_rows(costs, "strategy",
    [("total_x", MUL), ("cagr", PCT), ("sharpe", NUM), ("calmar", NUM), ("max_dd", PCT)])
volt_rows = simple_rows(volt, "strategy",
    [("total_x", MUL), ("cagr", PCT), ("vol", PCT), ("sharpe", NUM), ("calmar", NUM),
     ("max_dd", PCT), ("turnover_yr", NUM)])

sub_rows = ""
for _, r in subp.iterrows():
    sub_rows += (
        f'<tr><td class="nm">{r["period"]}</td>'
        f'<td class="num">{pct(r["p_cagr"])}</td><td class="num">{pct(r["p_vol"])}</td>'
        f'<td class="num strong">{num(r["p_sharpe"])}</td><td class="num">{pct(r["p_dd"])}</td>'
        f'<td class="num sub">{pct(r["i_cagr"])}</td><td class="num sub">{pct(r["i_vol"])}</td>'
        f'<td class="num sub">{num(r["i_sharpe"])}</td><td class="num sub">{pct(r["i_dd"])}</td></tr>')

HTML = f"""<title>The Risk-Adjusted TQQQ Book</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:ital,wght@0,400;0,600;1,400&display=swap">
{CSS}
<div class="wrap">
<header>
  <div class="kicker">End-of-day system &middot; TQQQ / SQQQ &middot; walk-forward 1981&ndash;2026</div>
  <h1>The risk-adjusted TQQQ book</h1>
  <p class="standfirst">Ten end-of-day rules &mdash; momentum and mean reversion, long and short &mdash; combined into one book that targets a fixed risk budget. Every parameter is chosen from trailing data only. Objective: Sharpe, not total return.</p>
  <div class="byline">
    <span>45.5 years walk-forward</span><span>23 re-optimisations</span>
    <span>Signal at the close, traded at the next close</span><span>5bp one-way</span>
  </div>
</header>

<div class="verdict">
  <h2>Result</h2>
  <p>The suite portfolio, sized to a 15% volatility target, returns <strong>{pct(P15['cagr'])} a year at {pct(P15['vol'])} volatility &mdash; Sharpe {num(P15['sharpe'])}, Sortino {num(P15['sortino'])}, worst drawdown {pct(P15['max_dd'])}</strong>.</p>
  <p>The same 45.5 years for the reference lines: the unlevered Nasdaq index earns {pct(IDX['cagr'])} at {pct(IDX['vol'])} vol (Sharpe {num(IDX['sharpe'])}, drawdown {pct(IDX['max_dd'])}); TQQQ held outright earns {pct(TQ['cagr'])} at {pct(TQ['vol'])} vol (Sharpe {num(TQ['sharpe'])}, drawdown {pct(TQ['max_dd'])}). <strong>The book earns more than both, at a fraction of the risk of either.</strong></p>
  <p>Nothing in that number was chosen with hindsight: parameters are re-selected every two years on the previous ten years alone. It holds at Sharpe {num(harness.sharpe.min())}&ndash;{num(harness.sharpe.max())} across nine different walk-forward configurations, survives 50bp of trading cost, and beats the index on Sharpe in <strong>every</strong> sub-period &mdash; including 2010&ndash;2026, where the fund prices are real rather than simulated.</p>
</div>

<section>
  <span class="eyebrow">What makes it risk-adjusted</span>
  <h2 class="sec">Direction is half the system. Sizing is the other half.</h2>
  <div class="col">
  <p>Every strategy here is the same two-part object:</p>
  <pre><code>position = direction(indicators) &times; risk_sizing(realised volatility)</code></pre>
  <p>The direction rule is where momentum or mean reversion lives, read from rate of change, velocity, acceleration and moving averages on the underlying index. The sizing layer is what makes the output risk-adjusted: exposure is set inversely to the fund's own realised volatility, so the book runs a constant <em>risk</em> budget rather than a constant dollar stake.</p>
  <p>On a daily-reset 3&times; product that is not cosmetic. Variance drag scales with the square of leverage, so cutting size when volatility rises raises compounded return <em>and</em> lowers volatility at the same time &mdash; the one place in this problem where both sides of the ratio move the right way at once.</p>
  <p>The book then sizes a second time, at portfolio level. The ten rules are flat at different moments and disagree often, so the blend runs at far lower volatility than any member; scaling that blend back up to a target is where most of the Sharpe comes from.</p>
  </div>
  <div class="stats">
    <div class="stat"><div class="v">{pct(expo['mean_abs_weight'],0)}</div><div class="l">Average position size. The book is small most of the time.</div></div>
    <div class="stat"><div class="v">{pct(expo['pct_long'],0)}</div><div class="l">Days long TQQQ</div></div>
    <div class="stat"><div class="v">{pct(expo['pct_short'],0)}</div><div class="l">Days short via SQQQ</div></div>
    <div class="stat"><div class="v">{num(expo['turnover_yr'],1)}&times;</div><div class="l">Portfolio turnover per year</div></div>
  </div>
</section>

<section>
  <span class="eyebrow">Discipline</span>
  <h2 class="sec">Walk-forward, or it isn't a result</h2>
  <div class="col">
  <p>A backtest that picks its own parameters over the whole sample tells you what <em>would have</em> worked, which is worth nothing. So none of them are picked that way.</p>
  <p>At each rebalance the optimiser sees only the previous ten years. It scores all 27 parameter combinations for a rule on that window by Sharpe, takes the winner, and trades it for the next two years &mdash; then re-decides. Stitching those forward blocks gives 45.5 years in which no parameter ever knew the returns it earned. Twenty-three re-optimisations, and the first trade is in 1981 because the first decade is spent training.</p>
  </div>
  <figure>
    <img src="data:image/png;base64,{imgs['params']}" alt="Parameter choices made by the walk-forward optimiser over time">
    <figcaption>What the optimiser actually chose, block by block, knowing only the past. Read the right panel: after 1997 it steadily abandons the short leg, and from 2013 onward it sets the SQQQ weight to <em>zero</em> for every rule &mdash; choosing cash over a &minus;3&times; position. Nobody told it to; thirty years of trailing data did.</figcaption>
  </figure>
</section>

<section>
  <span class="eyebrow">The suite</span>
  <h2 class="sec">Ten rules</h2>
  <div class="scroll"><table>
    <thead><tr><th>#</th><th>Rule</th><th>Family</th><th>Direction logic</th></tr></thead>
    <tbody>{spec_rows}</tbody>
  </table></div>
  <div class="col">
  <p>Each carries a 27-point parameter grid spanning its own logic plus two shared dials: the volatility target and the short-leg weight, which can shrink SQQQ exposure to half or replace it with cash. The optimiser decides all of it, forward.</p>
  </div>
</section>

<section>
  <span class="eyebrow">Results</span>
  <h2 class="sec">Walk-forward, 1981&ndash;2026</h2>
  <div class="scroll"><table>
    <thead><tr><th>Strategy</th><th class="num">Growth of $1</th><th class="num">CAGR</th>
      <th class="num">Vol</th><th class="num">Sharpe</th><th class="num">Sortino</th>
      <th class="num">Calmar</th><th class="num">Max DD</th><th class="num">Ulcer</th>
      <th class="num">+ years</th></tr></thead>
    <tbody>{wf_rows}</tbody>
    <caption>Ranked by Sharpe. PORTFOLIO rows are the equal-weight blend of the ten, sized to the stated volatility target. Reference lines italicised. Ulcer index measures the depth and duration of drawdown together &mdash; lower is better.</caption>
  </table></div>
  <figure>
    <img src="data:image/png;base64,{imgs['scatter']}" alt="Risk versus return scatter for all strategies and benchmarks">
    <figcaption>The objective in one picture. Individual rules cluster below Sharpe 0.75; the blend moves up and left of all of them, and both reference lines sit near Sharpe 0.5. TQQQ held is off to the right at {pct(TQ['vol'],0)} volatility for less return than the book.</figcaption>
  </figure>
  <figure>
    <img src="data:image/png;base64,{imgs['equity']}" alt="Walk-forward equity curve, log scale">
    <figcaption>Growth of $1. The shaded region from Feb 2010 is where TQQQ and SQQQ prices are real rather than simulated.</figcaption>
  </figure>
  <figure>
    <img src="data:image/png;base64,{imgs['drawdown']}" alt="Drawdown comparison">
    <figcaption>This is the chart the whole design is aimed at. The book's worst loss is {pct(P15['max_dd'],0)}; the index takes {pct(IDX['max_dd'],0)} and TQQQ held takes {pct(TQ['max_dd'],0)}.</figcaption>
  </figure>
  <figure>
    <img src="data:image/png;base64,{imgs['rolling']}" alt="Rolling three-year Sharpe ratio">
    <figcaption>Rolling 3-year Sharpe. The book gives up ground in strong uninterrupted bull runs and makes it back with interest when the index breaks.</figcaption>
  </figure>
</section>

<section>
  <span class="eyebrow">The dial</span>
  <h2 class="sec">Return is a choice; the ratio is the result</h2>
  <div class="col">
  <p>Because the book is volatility-targeted, total return is set by where you put the target &mdash; not by finding a better rule. Sharpe is flat across the useful range, which is the point: you are choosing how much risk to take, not optimising a number.</p>
  </div>
  <div class="scroll"><table>
    <thead><tr><th>Volatility target</th><th class="num">Growth of $1</th><th class="num">CAGR</th>
      <th class="num">Vol</th><th class="num">Sharpe</th><th class="num">Calmar</th>
      <th class="num">Max DD</th><th class="num">Turnover/yr</th></tr></thead>
    <tbody>{volt_rows}</tbody>
    <caption>Same signals throughout; only the book-level risk budget changes. Sharpe peaks in a broad plateau at 10&ndash;15%, so the choice is risk appetite rather than optimisation.</caption>
  </table></div>
</section>

<section>
  <span class="eyebrow">Stability</span>
  <h2 class="sec">Stress-testing the harness, not just the strategy</h2>
  <div class="col">
  <p>The walk-forward design has its own free parameters &mdash; how long to train, how often to re-decide, what to maximise. If the answer moves when those move, the answer belongs to the harness.</p>
  </div>
  <h3>Training window and re-optimisation frequency</h3>
  <div class="scroll"><table>
    <thead><tr><th>Configuration</th><th class="num">Growth of $1</th><th class="num">CAGR</th>
      <th class="num">Vol</th><th class="num">Sharpe</th><th class="num">Sortino</th>
      <th class="num">Calmar</th><th class="num">Max DD</th></tr></thead>
    <tbody>{harness_rows}</tbody>
    <caption>All nine at a 15% volatility target. Sharpe spans {num(harness.sharpe.min())}&ndash;{num(harness.sharpe.max())}. A 15-year window is measurably worse &mdash; it adapts too slowly &mdash; which is a finding rather than a failure.</caption>
  </table></div>
  <h3>What the optimiser maximises</h3>
  <div class="scroll"><table>
    <thead><tr><th>Selection metric</th><th class="num">CAGR</th><th class="num">Sharpe</th>
      <th class="num">Sortino</th><th class="num">Calmar</th><th class="num">Max DD</th></tr></thead>
    <tbody>{metric_rows}</tbody>
    <caption>Selecting on Sortino or Calmar instead of Sharpe barely moves the outcome, which suggests the choice is picking up a real property rather than a quirk of one statistic.</caption>
  </table></div>
  <h3>Trading costs</h3>
  <div class="scroll"><table>
    <thead><tr><th>One-way cost</th><th class="num">Growth of $1</th><th class="num">CAGR</th>
      <th class="num">Sharpe</th><th class="num">Calmar</th><th class="num">Max DD</th></tr></thead>
    <tbody>{cost_rows}</tbody>
    <caption>At {num(expo['turnover_yr'],1)}&times; turnover a year the book is cost-sensitive but not cost-fragile. TQQQ and SQQQ are among the most liquid ETFs listed, so 5bp is realistic and 50bp is punitive.</caption>
  </table></div>
  <h3>Sub-periods</h3>
  <div class="scroll"><table>
    <thead><tr><th rowspan="2">Period</th><th class="num" colspan="4">Suite portfolio @15%</th>
      <th class="num" colspan="4">Nasdaq index 1x</th></tr>
      <tr><th class="num">CAGR</th><th class="num">Vol</th><th class="num">Sharpe</th><th class="num">Max DD</th>
      <th class="num">CAGR</th><th class="num">Vol</th><th class="num">Sharpe</th><th class="num">Max DD</th></tr></thead>
    <tbody>{sub_rows}</tbody>
    <caption>The book beats the index on Sharpe and on drawdown in all four windows. The 2000s is the one where it matters most: <strong>+{pct(subp.iloc[1]['p_cagr'])} a year against {pct(subp.iloc[1]['i_cagr'])}</strong>.</caption>
  </table></div>
  <h3>Does it depend on these particular ten rules?</h3>
  <div class="col">
  <p>The ten rules were chosen by me, which is a selection step the walk-forward cannot undo. The test for it: rebuild the portfolio from 200 random six-of-ten subsets and see whether the result survives losing four rules at random.</p>
  </div>
  <div class="stats">
    <div class="stat"><div class="v">{num(subs['median'])}</div><div class="l">Median Sharpe of a random 6-of-10 subset</div></div>
    <div class="stat"><div class="v">{num(subs['min'])}</div><div class="l">Worst of {subs['n']} random subsets</div></div>
    <div class="stat"><div class="v">{num(subs['all_ten'])}</div><div class="l">All ten together</div></div>
    <div class="stat pos"><div class="v">{pct(subs['pct_above_060'],0)}</div><div class="l">Of random subsets still above Sharpe 0.60</div></div>
  </div>
  <p class="sub" style="font-size:13px;color:var(--ink-2);margin-top:14px;max-width:70ch;">Losing any four rules at random costs about {num(subs['all_ten']-subs['median'])} of Sharpe. The result is a property of combining diversified EOD rules under a risk target, not of these ten specifically.</p>
</section>

<section>
  <span class="eyebrow">Reading this honestly</span>
  <h2 class="sec">What this does and does not establish</h2>
  <div class="col">
  <h3>Reasonably established</h3>
  <ul>
    <li><strong>Risk sizing beats signal picking.</strong> The best single rule reaches Sharpe {num(wf[~wf.strategy.str.startswith(('PORTFOLIO','—'))].sharpe.max())}; blending ten and targeting volatility reaches {num(P15['sharpe'])}. The gain comes from diversification and sizing, not from a cleverer indicator.</li>
    <li><strong>It is not harness-dependent.</strong> Nine walk-forward configurations, three selection metrics, and 200 random rule subsets all land in the same region.</li>
    <li><strong>It works on real prices.</strong> The 2010&ndash;2026 window uses actual TQQQ and SQQQ closes and is the second-best sub-period ({num(subp.iloc[2]['p_sharpe'])} against {num(subp.iloc[2]['i_sharpe'])} for the index).</li>
    <li><strong>The short leg is minor.</strong> The book is short only {pct(expo['pct_short'],0)} of days. The optimiser repeatedly shrinks SQQQ toward cash, because a rising index makes a &minus;3&times; position structurally expensive to hold.</li>
  </ul>
  <h3>Not established</h3>
  <ul>
    <li><strong>That Sharpe {num(P15['sharpe'])} is what you would get from here.</strong> Walk-forward removes parameter hindsight, not the fact that I designed these ten rules knowing how Nasdaq history went. The subset test bounds that bias; it does not eliminate it.</li>
    <li><strong>That pre-2010 results were achievable.</strong> Before Feb 2010 the funds did not exist. The series is simulated from the index &mdash; validated at correlation {cal['TQQQ']['corr']:.4f} against the real fund over the 16-year overlap, but still a model, and it assumes 5bp execution with no halts or borrow limits in markets that did not offer them.</li>
    <li><strong>That {num(expo['turnover_yr'],1)}&times; annual turnover is free of tax.</strong> Every figure here is pre-tax. In a taxable account this is a short-term-gains machine and the after-tax ranking could look materially different.</li>
    <li><strong>That the 2000s repeat.</strong> Much of the Sharpe advantage is earned by not participating in two specific crashes. That is a small sample of the thing the book is actually insuring against.</li>
  </ul>
  </div>
  <div class="callout">
    <span class="eyebrow">Note</span>
    <p>Research code and a historical measurement, not investment advice, and a walk-forward backtest is still not a forecast. Leveraged ETFs are built for single-day exposure; the reference lines above show what holding them through a bad decade actually did.</p>
  </div>
</section>

<section>
  <span class="eyebrow">Appendix</span>
  <h2 class="sec">The 55-year price series</h2>
  <div class="col">
  <p>TQQQ and SQQQ began trading on 11 February 2010. To test across more than one regime the series is extended backwards in three layers: <strong>real dividend-adjusted fund closes from 2010</strong>; <strong>simulated daily-reset mechanics on the real Nasdaq-100 from 1986</strong> (<code>3 &times; index &minus; financing &minus; fees</code>, financed at the 3-month T-bill); and <strong>the Nasdaq Composite chained on before 1986</strong>, which is the weakest leg. The walk-forward record starts in 1981 after the first ten-year training window.</p>
  <p>The simulation is checked against the real funds over the 2010&ndash;2026 overlap rather than assumed:</p>
  </div>
  <div class="stats">
    <div class="stat"><div class="v">{cal['TQQQ']['realized_beta']:+.2f}</div><div class="l">TQQQ realised beta to the index (target +3.00)</div></div>
    <div class="stat"><div class="v">{cal['SQQQ']['realized_beta']:+.2f}</div><div class="l">SQQQ realised beta (target &minus;3.00)</div></div>
    <div class="stat"><div class="v">{cal['TQQQ']['corr']:.4f}</div><div class="l">Correlation, simulated vs real daily returns</div></div>
    <div class="stat"><div class="v">{cal['TQQQ']['tracking_err_annual']*100:.1f}%</div><div class="l">Annual tracking error vs the real fund</div></div>
  </div>
  <h3>Running it</h3>
  <pre><code>cd research/letf_suite
python audit.py            # 17 correctness checks -- run first
python walkforward.py      # the walk-forward table above
python wf_robustness.py    # harness, metric, cost, sub-period, subset tests
python make_report_ra.py   # regenerate this page</code></pre>
  <div class="col">
  <p><code>audit.py</code> corrupts every price after a cut date and confirms no signal before it moves by even 1e-12; it also checks that a position is decided from the prior close and that a long-to-short flip is charged two units of turnover rather than one.</p>
  </div>
</section>

<footer>
  Sources: FRED (Nasdaq-100 NASDAQ100, Nasdaq Composite NASDAQCOM, 3-month T-bill DTB3),
  FMP (dividend-adjusted TQQQ/SQQQ closes). Walk-forward record {expo['start']} to {expo['end']}.
  All figures net of 5bp one-way costs and pre-tax.
</footer>
</div>
"""

(OUT / "report_ra.html").write_text(HTML)
print(f"wrote {OUT/'report_ra.html'} ({len(HTML):,} bytes)")
