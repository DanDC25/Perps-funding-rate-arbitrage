"""
basis.py — cross-venue price divergence by holding horizon.

Usage:  python src/basis.py
Input:  data/prices/{exchange}.csv, data/event_study.csv
Output: data/basis_risk.csv
"""

import itertools
import os
import sys

import numpy as np
import pandas as pd

DATA_DIR = "data"
PRICE_DIR = f"{DATA_DIR}/prices"
EVENT = f"{DATA_DIR}/event_study.csv"
OUT = f"{DATA_DIR}/basis_risk.csv"

HORIZONS_H = [24, 72, 168, 336, 720]
MIN_OBS = 200

MAKER = {"binanceusdm": 0.00020, "bybit": 0.00010,
         "okx": 0.00020, "hyperliquid": 0.00015}


def load_prices():
    frames = []
    for f in sorted(os.listdir(PRICE_DIR)):
        if f.endswith(".csv"):
            frames.append(pd.read_csv(os.path.join(PRICE_DIR, f)))
    if not frames:
        print(f"No price files in {PRICE_DIR} — run src/fetch_prices.py first.")
        sys.exit(1)
    return pd.concat(frames, ignore_index=True)


def main():
    if not os.path.exists(PRICE_DIR):
        print(f"Missing {PRICE_DIR} — run src/fetch_prices.py first.")
        sys.exit(1)

    px = load_prices()
    px = px.drop_duplicates(subset=["exchange", "asset", "timestamp"])
    print(f"{len(px):,} price bars, {px.asset.nunique()} assets, "
          f"{px.exchange.nunique()} venues")

    px["logp"] = np.log(px["close"])
    wide = px.pivot_table(index="timestamp", columns=["asset", "exchange"],
                          values="logp")

    venues = sorted(px.exchange.unique())
    pairs = list(itertools.combinations(venues, 2))
    rows = []

    for asset in sorted(px.asset.unique()):
        if asset not in wide.columns.get_level_values(0):
            continue
        sub = wide[asset].dropna(how="all")
        for va, vb in pairs:
            if va not in sub.columns or vb not in sub.columns:
                continue
            d = sub[[va, vb]].dropna()
            if len(d) < MIN_OBS:
                continue
            rel = (d[vb] - d[va]).to_numpy()
            for H in HORIZONS_H:
                if len(rel) <= H + MIN_OBS:
                    continue
                chg = rel[H:] - rel[:-H]
                rows.append({
                    "asset": asset, "venue_a": va, "venue_b": vb,
                    "pair": f"{va}/{vb}", "horizon_h": H,
                    "n_windows": len(chg),
                    "basis_mean": chg.mean(),
                    "basis_std": chg.std(),
                    "basis_p05": np.percentile(chg, 5),
                    "basis_p95": np.percentile(chg, 95),
                    "basis_absmax": np.abs(chg).max(),
                })

    if not rows:
        print("No overlapping price history found.")
        sys.exit(1)

    br = pd.DataFrame(rows)
    br.to_csv(OUT, index=False)

    ev = pd.read_csv(EVENT)
    ev = ev[ev.entry_type == "signal"]
    j = br.merge(
        ev[["asset", "venue_a", "venue_b", "horizon_h",
            "mean_funding", "roundtrip_maker"]],
        on=["asset", "venue_a", "venue_b", "horizon_h"], how="inner")
    j["net_funding"] = j.mean_funding - j.roundtrip_maker
    j["carry_to_risk"] = j.net_funding / j.basis_std

    print("\n" + "=" * 76)
    print("BASIS RISK vs FUNDING EDGE  (maker fees, signal entries)")
    print("=" * 76)
    print(f"  {'hold':>5s} {'basis sigma':>12s} {'net funding':>12s} "
          f"{'carry/risk':>11s} {'P(win)':>8s}")
    for H in HORIZONS_H:
        g = j[j.horizon_h == H]
        if g.empty:
            continue
        sig = g.basis_std.median()
        nf = g.net_funding.median()
        lbl = f"{H//24}d"
        from math import erf, sqrt
        pwin = 0.5 * (1 + erf((nf / sig) / sqrt(2))) if sig > 0 else float("nan")
        print(f"  {lbl:>5s} {sig:>11.3%} {nf:>11.4%} "
              f"{nf/sig:>10.2f} {pwin:>7.1%}")

    print("\n  basis sigma = std dev of (return_B - return_A) over the window")
    print("  net funding = mean funding collected minus the maker round trip")
    print("  carry/risk  = net funding / basis sigma. Below ~0.3 the edge is")
    print("                buried in the noise.")

    print("\n" + "-" * 76)
    print("BEST 12 PAIR-SERIES BY CARRY/RISK AT 30 DAYS")
    print("-" * 76)
    top = (j[j.horizon_h == 720]
           .sort_values("carry_to_risk", ascending=False).head(12))
    print(f"  {'asset':<10s} {'pair':<30s} {'net fund':>9s} {'sigma':>8s} "
          f"{'c/r':>6s}")
    for r in top.itertuples():
        print(f"  {r.asset:<10s} {r.pair:<30s} {r.net_funding:>8.3%} "
              f"{r.basis_std:>7.2%} {r.carry_to_risk:>6.2f}")

    print(f"\nWrote {OUT}")


if __name__ == "__main__":
    main()
