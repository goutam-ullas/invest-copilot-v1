"""Charts for the risk-adjusted report."""
from __future__ import annotations

import base64
import io
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import backtest as B
import indicators as I
import suite_ra as S
import synth
import walkforward as W

OUT = Path(__file__).resolve().parent / "out"
BG, FG, GRID = "#ffffff", "#1c2530", "#dfe4ea"
ACC, POS, NEG, WRN, MUT = "#1A6FA8", "#1F7A55", "#B23440", "#C07020", "#7a848f"
plt.rcParams.update({
    "figure.facecolor": BG, "axes.facecolor": BG, "savefig.facecolor": BG,
    "text.color": FG, "axes.labelcolor": FG, "xtick.color": FG, "ytick.color": FG,
    "axes.edgecolor": GRID, "grid.color": GRID, "font.size": 10,
    "axes.spines.top": False, "axes.spines.right": False,
})


def _b64(fig, name):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=135, bbox_inches="tight")
    plt.close(fig)
    b = buf.getvalue()
    (OUT / f"ra_{name}.png").write_bytes(b)
    return base64.b64encode(b).decode()


def build(panel, rf, feats, sigs):
    imgs = {}
    port = W.portfolio(sigs, panel, rf, 0.15)
    sl = slice(sigs.index[0], None)
    res = B.run(port.loc[sl], panel.loc[sl], rf.loc[sl])
    eq = (1 + res["ret"]).cumprod()
    idx = (1 + panel["r_idx"].loc[sl]).cumprod()
    tq = (1 + panel["r_tqqq"].loc[sl]).cumprod()

    # 1 - equity
    fig, ax = plt.subplots(figsize=(11, 5.0))
    ax.plot(eq.index, eq, lw=2.1, color=ACC, label="Suite portfolio @15% vol target")
    ax.plot(idx.index, idx, lw=1.4, color=MUT, label="Nasdaq index 1x")
    ax.plot(tq.index, tq.clip(lower=1e-3), lw=1.3, color=NEG, ls="--", label="TQQQ held")
    ax.set_yscale("log"); ax.grid(alpha=.5); ax.set_ylabel("multiple of $1")
    ax.axvspan(pd.Timestamp("2010-02-12"), eq.index[-1], color=ACC, alpha=.055)
    ax.set_title("Walk-forward equity, 1981-2026. Every parameter chosen from trailing data only.")
    ax.legend(fontsize=9, loc="upper left")
    imgs["equity"] = _b64(fig, "equity")

    # 2 - drawdown
    fig, ax = plt.subplots(figsize=(11, 3.4))
    for s, c, l, w in [(eq, ACC, "Suite portfolio", 1.8), (idx, MUT, "Nasdaq 1x", 1.3),
                       (tq, NEG, "TQQQ held", 1.2)]:
        ax.plot(s.index, (s / s.cummax() - 1) * 100, lw=w, color=c, label=l)
    ax.grid(alpha=.5); ax.set_ylabel("drawdown %"); ax.legend(fontsize=9, loc="lower left")
    ax.set_title("Drawdown is the whole point: -28% worst case against -83% and -100%.")
    imgs["drawdown"] = _b64(fig, "drawdown")

    # 3 - risk/return scatter with Sharpe iso-lines
    pts = []
    for n in S.REGISTRY:
        r = B.run(sigs[n].loc[sl], panel.loc[sl], rf.loc[sl])["ret"]
        m = W.stats(r, rf, n)
        pts.append((n.split()[0], m["vol"], m["cagr"], m["sharpe"], "rule"))
    for tv, lab in [(0.12, "@12%"), (0.15, "@15%"), (0.20, "@20%")]:
        r = B.run(W.portfolio(sigs, panel, rf, tv).loc[sl], panel.loc[sl], rf.loc[sl])["ret"]
        m = W.stats(r, rf, lab)
        pts.append((f"PORT {lab}", m["vol"], m["cagr"], m["sharpe"], "port"))
    for series, lab in [(panel["r_idx"].loc[sl], "Nasdaq 1x"), (panel["r_tqqq"].loc[sl], "TQQQ")]:
        m = W.stats(series, rf, lab)
        pts.append((lab, m["vol"], m["cagr"], m["sharpe"], "bench"))

    fig, ax = plt.subplots(figsize=(9.0, 6.2))
    XMAX, YMAX = 80.0, 23.0
    for sr in (0.25, 0.5, 0.75, 1.0):
        ax.plot([0, XMAX], [0, XMAX * sr], color=GRID, lw=1, ls=":", zorder=1)
        xt = YMAX / sr
        if xt <= XMAX:                      # line exits through the top
            ax.annotate(f"Sharpe {sr:g}", (xt, YMAX), fontsize=7.5, color=MUT,
                        ha="center", va="bottom")
        else:                                # exits through the right edge
            ax.annotate(f"Sharpe {sr:g}", (XMAX, XMAX * sr), fontsize=7.5, color=MUT,
                        ha="right", va="bottom")
    # hand-placed offsets so the dense cluster stays readable
    OFF = {"PORT @12%": (-12, 9), "PORT @15%": (10, 5), "PORT @20%": (10, 4),
           "M4": (-6, -13), "M2": (9, 2), "M1": (9, -3), "H9": (9, -4),
           "M3": (-24, 4), "H10": (-26, -4), "M5": (-22, 4), "R7": (9, 2),
           "R8": (9, -8), "R6": (9, -2), "Nasdaq 1x": (10, -2), "TQQQ": (10, 2)}
    for nm, v, c, sh, kind in pts:
        col = {"rule": MUT, "port": ACC, "bench": NEG}[kind]
        ax.scatter(v * 100, c * 100, s=150 if kind == "port" else 60, color=col,
                   zorder=3, edgecolor="white", linewidth=1.2)
        ax.annotate(nm, (v * 100, c * 100), textcoords="offset points",
                    xytext=OFF.get(nm, (9, 3)), fontsize=8.5, zorder=4,
                    fontweight="bold" if kind == "port" else "normal", color=col)
    ax.set_xlabel("annualised volatility %"); ax.set_ylabel("annualised return %")
    ax.grid(alpha=.4); ax.set_xlim(0, XMAX + 6); ax.set_ylim(0, YMAX + 1.5)
    ax.set_title("Risk vs return, walk-forward. Up and to the LEFT is the objective.")
    imgs["scatter"] = _b64(fig, "scatter")

    # 4 - rolling 3y Sharpe
    fig, ax = plt.subplots(figsize=(11, 3.6))
    win = 756
    for r, c, l, w in [(res["ret"], ACC, "Suite portfolio", 1.8),
                       (panel["r_idx"].loc[sl], MUT, "Nasdaq index 1x", 1.3)]:
        ex = r - rf.reindex(r.index).fillna(0)
        roll = (ex.rolling(win).mean() / r.rolling(win).std()) * np.sqrt(252)
        ax.plot(roll.index, roll, lw=w, color=c, label=l)
    ax.axhline(0, color=FG, lw=1)
    ax.fill_between(res.index, 0, 1, where=None, alpha=0)
    ax.grid(alpha=.5); ax.set_ylabel("rolling 3y Sharpe")
    ax.legend(fontsize=9, loc="lower left")
    ax.set_title("Rolling 3-year Sharpe. The portfolio's edge is widest when the index struggles.")
    imgs["rolling"] = _b64(fig, "rolling")

    # 5 - what the optimiser picked over time
    log = pd.read_csv(OUT / "wf_param_log.csv")
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.4))
    for ax, col, ttl in [(axes[0], "vt", "chosen volatility target"),
                         (axes[1], "sw", "chosen short-leg weight")]:
        g = log.groupby(["from", col]).size().unstack(fill_value=0)
        g = g.div(g.sum(axis=1), axis=0)
        bot = np.zeros(len(g))
        for k, c in zip(g.columns, [POS, ACC, WRN, NEG]):
            ax.bar(range(len(g)), g[k], bottom=bot, color=c, width=.9, label=f"{k:g}")
            bot += g[k].values
        ax.set_xticks(range(0, len(g), 4), [str(x)[:4] for x in g.index[::4]], fontsize=8)
        ax.set_title(ttl, fontsize=10); ax.legend(fontsize=7.5, ncol=4, loc="lower center")
        ax.set_ylim(0, 1); ax.set_ylabel("share of rules")
    fig.suptitle("The optimiser re-decides every 2 years, using only trailing data",
                 fontsize=10.5, y=1.05)
    fig.tight_layout()
    imgs["params"] = _b64(fig, "params")
    return imgs


if __name__ == "__main__":
    panel = synth.build(verbose=False)
    rf = synth.rf_daily(panel.index)
    feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])
    sigs = pd.read_csv(OUT / "wf_signals.csv", index_col=0, parse_dates=True)
    print("charts:", list(build(panel, rf, feats, sigs)))
