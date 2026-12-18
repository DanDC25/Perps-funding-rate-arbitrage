"""
figures.py — report charts.

Usage:  python src/figures.py
Output: output/figures/*.png
"""

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

DATA = "data"
OUT = "output/figures"

BLUE, RED, GREEN, SLATE, GREY = "#2563eb", "#dc2626", "#059669", "#475569", "#cbd5e1"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": "#94a3b8", "axes.labelcolor": "#1e293b",
    "text.color": "#1e293b", "xtick.color": "#475569", "ytick.color": "#475569",
    "axes.grid": True, "grid.color": "#e2e8f0", "grid.linewidth": 0.6,
    "figure.dpi": 160, "savefig.bbox": "tight", "savefig.facecolor": "white",
})


def fig1_normalisation():
    """The ranking inversion — raw vs per-day funding by venue."""
    n = pd.read_csv(f"{DATA}/funding_normalised.csv")
    g = n.groupby("exchange").agg(raw=("funding_rate", "median"),
                                  day=("rate_per_day", "median"))
    order = ["binanceusdm", "bybit", "okx", "hyperliquid"]
    g = g.loc[[v for v in order if v in g.index]]
    labels = [v.replace("usdm", "") for v in g.index]

    fig, ax = plt.subplots(1, 2, figsize=(7.2, 2.9))
    ax[0].bar(labels, g.raw * 100, color=GREY, edgecolor=SLATE, linewidth=0.6)
    ax[0].set_title("Raw quoted rate\n(NOT comparable)", fontsize=9.5)
    ax[0].set_ylabel("% per settlement")
    ax[1].bar(labels, g.day * 100,
              color=[BLUE if v != "hyperliquid" else RED for v in g.index])
    ax[1].set_title("Normalised to % per day\n(comparable)", fontsize=9.5)
    ax[1].set_ylabel("% per day")
    for a in ax:
        a.tick_params(axis="x", rotation=20)
    ax[1].set_ylim(0, g.day.max() * 100 * 1.32)
    ax[1].annotate("last by raw,\nfirst by normalised",
                   xy=(3, g.day.iloc[-1] * 100), xytext=(1.15, g.day.max() * 100 * 1.16),
                   fontsize=7.5, color=RED, ha="center",
                   arrowprops=dict(arrowstyle="->", color=RED, lw=0.8))
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig1_normalisation.png")
    plt.close(fig)


def fig2_basis():
    """Basis sigma is flat in horizon, not sqrt(t)."""
    br = pd.read_csv(f"{DATA}/basis_risk.csv")
    m = br.groupby("horizon_h").basis_std.median()
    h = m.index.to_numpy() / 24.0
    obs = m.to_numpy() * 100
    rw = obs[0] * np.sqrt(h / h[0])

    fig, ax = plt.subplots(figsize=(4.6, 2.9))
    ax.plot(h, rw, "--", color=RED, lw=1.4, label="random walk ($\\sqrt{t}$)")
    ax.plot(h, obs, "o-", color=BLUE, lw=1.8, ms=4.5, label="observed")
    ax.set_xlabel("holding period (days)")
    ax.set_ylabel("basis σ (% of notional)")
    ax.set_title("Cross-venue basis risk does not compound", fontsize=9.5)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig2_basis.png")
    plt.close(fig)


def fig3_size():
    """Slippage vs trade size — where the edge dies."""
    j = pd.read_csv(f"{DATA}/edge_by_size.csv")
    g = j.groupby("trade_size_usd").agg(slip=("slippage_all_legs", "median"),
                                        ok=("net_taker", lambda s: (s > 0).mean()))
    x = g.index.to_numpy() / 1000

    fig, ax = plt.subplots(figsize=(4.6, 2.9))
    ax.plot(x, g.slip * 100, "o-", color=RED, lw=1.8, ms=4.5)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("trade size per leg (\\$000)")
    ax.set_ylabel("round-trip slippage, % (log)", color=RED)
    ax.tick_params(axis="y", labelcolor=RED)
    ax.axhline(0.308, color=GREEN, ls="--", lw=1.4)
    ax.text(10.5, 0.35, "30-day funding earned  0.31%", fontsize=7.5, color=GREEN)
    ax.set_title("Slippage overtakes the funding edge\nbetween \\$10k and \\$50k per leg",
                 fontsize=9.5)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig3_size.png")
    plt.close(fig)


def fig4_attribution():
    """Where the P&L comes from — before and after the data-quality fix."""
    tr = pd.read_csv(f"{DATA}/backtest_trades.csv")
    fig, ax = plt.subplots(1, 2, figsize=(7.2, 2.9), sharey=False)
    for i, model in enumerate(["taker", "maker"]):
        t = tr[tr.fee_model == model]
        vals = [t.funding.mean(), t.basis.mean(), -t.cost.mean(), t.net.mean()]
        cols = [GREEN, SLATE, RED, BLUE if vals[3] > 0 else RED]
        names = ["funding", "basis", "cost", "net"]
        ax[i].bar(names, [v * 100 for v in vals], color=cols)
        ax[i].axhline(0, color="#94a3b8", lw=0.8)
        ax[i].set_title(f"{model} fees   net {vals[3]:+.3%}", fontsize=9.5)
        ax[i].set_ylabel("% of notional / trade" if i == 0 else "")
        for j, v in enumerate(vals):
            ax[i].text(j, v * 100, f"{v:+.3%}", ha="center",
                       va="bottom" if v > 0 else "top", fontsize=7)
    fig.suptitle("P&L attribution, 30-day holds, out-of-sample", fontsize=10)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig4_attribution.png")
    plt.close(fig)


def fig5_risk():
    """Outright move vs basis move — why margin is set by the wrong number."""
    w = pd.read_csv(f"{DATA}/outright_moves.csv")
    br = pd.read_csv(f"{DATA}/basis_risk.csv")
    bsd = br[br.horizon_h == 720].basis_std.median()

    fig, ax = plt.subplots(figsize=(4.6, 2.9))
    ax.hist(w.outright_sd * 100, bins=30, color=BLUE, alpha=0.85,
            edgecolor="white", linewidth=0.4)
    ax.axvline(bsd * 100, color=RED, lw=2)
    ax.text(bsd * 100 + 1.0, ax.get_ylim()[1] * 0.82,
            f"basis σ\n{bsd:.3%}", color=RED, fontsize=8)
    ax.set_xlabel("30-day σ (% of notional)")
    ax.set_ylabel("assets")
    ax.set_title("Margin is sized by outright σ, not basis σ\n"
                 f"(median {w.outright_sd.median():.0%} vs {bsd:.3%})", fontsize=9.5)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig5_risk.png")
    plt.close(fig)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for f in (fig1_normalisation, fig2_basis, fig3_size, fig4_attribution,
              fig5_risk):
        f()
        print(f"  {f.__name__}")
    print(f"Wrote 5 figures to {OUT}/")
