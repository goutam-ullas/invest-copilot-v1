"""Charts for the report. Written as PNG + base64 for embedding."""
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
import run_robustness as R
import strategies as S
import synth

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)

BG, FG, GRID = "#ffffff", "#1c2530", "#dfe4ea"
PAL = ["#1A8FD4", "#E8833A", "#2FA97C", "#C2404B", "#8465C4", "#5b6672", "#111820"]
plt.rcParams.update({
    "figure.facecolor": BG, "axes.facecolor": BG, "savefig.facecolor": BG,
    "text.color": FG, "axes.labelcolor": FG, "xtick.color": FG, "ytick.color": FG,
    "axes.edgecolor": GRID, "grid.color": GRID, "font.size": 10,
    "axes.spines.top": False, "axes.spines.right": False,
})


def _b64(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=135, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def build_all():
    panel = synth.build(verbose=False)
    rf = synth.rf_daily(panel.index)
    f = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])

    curves, res = {}, {}
    for name, (fn, _) in S.REGISTRY.items():
        r = B.run(fn(f), panel, rf)
        res[name] = r
        curves[name] = r["equity"]
    curves["BLEND (all 10)"] = B.run(R.blend(panel, rf, f), panel, rf)["equity"]
    curves["BH TQQQ"] = B.run(pd.Series(1.0, index=panel.index), panel, rf)["equity"]
    curves["BH SQQQ"] = B.run(pd.Series(-1.0, index=panel.index), panel, rf)["equity"]
    curves["Nasdaq index 1x"] = (1 + panel["r_idx"]).cumprod()
    C = pd.DataFrame(curves)
    imgs = {}

    # 1 -- full-sample equity, log scale
    show = ["S09 Hybrid trend+reversion", "S10 Vol-targeted trend", "S01 MA cross + deadband",
            "BLEND (all 10)", "Nasdaq index 1x", "BH TQQQ", "BH SQQQ"]
    fig, ax = plt.subplots(figsize=(11, 5.4))
    for i, n in enumerate(show):
        ax.plot(C.index, C[n].clip(lower=1e-14), lw=1.9 if "BH" not in n else 1.4,
                color=PAL[i], ls="--" if n.startswith("BH") else "-", label=n)
    ax.axvspan(pd.Timestamp("2010-02-12"), C.index[-1], color="#1A8FD4", alpha=0.06)
    ax.set_yscale("log")
    ax.set_ylim(1e-3, 1e4)
    ax.grid(alpha=0.5)
    ax.annotate("BH SQQQ keeps falling to 5e-14\n(a total wipeout, off the chart)",
                xy=(pd.Timestamp("1978-06-01"), 1.6e-3), fontsize=8, color="#C2404B")
    ax.text(pd.Timestamp("2011-06-01"), 4.5e3, "real TQQQ/SQQQ prices \u2192",
            fontsize=8, color="#5b6672")
    ax.set_title("Growth of $1, 1971-2026 (log scale). Shaded = real fund prices; before that, simulated.")
    ax.set_ylabel("multiple of $1")
    ax.legend(fontsize=8, ncol=2, loc="lower right", framealpha=0.95)
    imgs["equity"] = _b64(fig)

    # 2 -- drawdowns
    fig, ax = plt.subplots(figsize=(11, 3.6))
    for i, n in enumerate(["S09 Hybrid trend+reversion", "S10 Vol-targeted trend",
                           "Nasdaq index 1x", "BH TQQQ"]):
        dd = C[n] / C[n].cummax() - 1
        ax.plot(dd.index, dd * 100, lw=1.5, color=PAL[i], label=n)
    ax.grid(alpha=0.5); ax.set_ylabel("drawdown %")
    ax.set_title("Drawdown. Buy-and-hold TQQQ spends 2000-2013 below its 2000 peak.")
    ax.legend(fontsize=8, loc="lower left")
    imgs["drawdown"] = _b64(fig)

    # 3 -- IS vs OOS decay
    rows = []
    for n, (fn, _) in S.REGISTRY.items():
        sig = fn(f)
        i_s = B.metrics(B.run(sig.loc[:"1999-12-31"], panel.loc[:"1999-12-31"],
                              rf.loc[:"1999-12-31"]), rf)["sharpe"]
        o_s = B.metrics(B.run(sig.loc["2000-01-01":], panel.loc["2000-01-01":],
                              rf.loc["2000-01-01":]), rf)["sharpe"]
        rows.append((n, i_s, o_s))
    fig, ax = plt.subplots(figsize=(7.4, 5.6))
    lim = [-1.15, 1.0]
    ax.plot(lim, lim, color="#9aa4ae", lw=1, ls=":")
    ax.axhline(0, color=GRID, lw=1); ax.axvline(0, color=GRID, lw=1)
    for n, a, b in rows:
        ax.scatter(a, b, s=70, color="#1A8FD4" if b > 0.25 else "#C2404B", zorder=3)
        ax.annotate(n.split()[0], (a, b), textcoords="offset points", xytext=(7, 4), fontsize=8)
    ax.set_xlim(lim); ax.set_ylim(lim); ax.grid(alpha=0.4)
    ax.set_xlabel("Sharpe 1971-1999 (in sample)"); ax.set_ylabel("Sharpe 2000-2026 (out of sample)")
    ax.set_title("Everything above the dotted line got better out of sample.\nAlmost nothing did.")
    imgs["decay"] = _b64(fig)

    # 4 -- decade CAGR heat-strip
    decades = [(f"{d}s", f"{d}-01-01", f"{d+9}-12-31") for d in range(1970, 2030, 10)]
    names = list(S.REGISTRY) + ["BLEND (all 10)", "Nasdaq index 1x", "BH TQQQ"]
    M = pd.DataFrame(index=names, columns=[d[0] for d in decades], dtype=float)
    for label, a, b in decades:
        for n in names:
            c = C[n].loc[a:b].dropna()
            if len(c) < 200:
                continue
            yrs = (c.index[-1] - c.index[0]).days / 365.25
            v = c.iloc[-1] / c.iloc[0]
            M.loc[n, label] = (v ** (1 / yrs) - 1) * 100 if v > 0 else -99.0
    fig, ax = plt.subplots(figsize=(9.5, 5.6))
    im = ax.imshow(M.values.astype(float), cmap="RdYlGn", vmin=-60, vmax=60, aspect="auto")
    ax.set_xticks(range(len(M.columns)), M.columns)
    ax.set_yticks(range(len(M.index)), M.index, fontsize=8)
    for i in range(len(M.index)):
        for j in range(len(M.columns)):
            v = M.values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=7.5, color="#12181f")
    ax.set_title("CAGR % by decade")
    fig.colorbar(im, ax=ax, shrink=0.8, label="CAGR %")
    imgs["decades"] = _b64(fig)

    M.to_csv(OUT / "decade_cagr.csv")
    for k, v in imgs.items():
        (OUT / f"chart_{k}.png").write_bytes(base64.b64decode(v))
    return imgs, M


if __name__ == "__main__":
    imgs, M = build_all()
    print("charts:", list(imgs))
    print(M.round(1).to_string())
