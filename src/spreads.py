"""
spreads.py — cross-venue funding spread series on a common hourly grid.

Usage:  python src/spreads.py
Input:  data/funding_normalised.csv
Output: data/spread_panel.csv.gz, data/spread_summary.csv
"""

import itertools
import os
import sys

import numpy as np
import pandas as pd

DATA_DIR = "data"
IN_PATH = f"{DATA_DIR}/funding_normalised.csv"
PANEL_PATH = f"{DATA_DIR}/spread_panel.csv.gz"
SUMMARY_PATH = f"{DATA_DIR}/spread_summary.csv"

GRID_FREQ = "1h"

TAKER_FEE = {
    "binanceusdm": 0.00050,
    "bybit":       0.00060,
    "okx":         0.00050,
    "hyperliquid": 0.00045,
}
MAKER_FEE = {
    "binanceusdm": 0.00020,
    "bybit":       0.00010,
    "okx":         0.00050 * 0 + 0.00020,
    "hyperliquid": 0.00015,
}

BENCHMARK_HOLD_DAYS = 3.0


def round_trip_cost(a: str, b: str, fees: dict) -> float:
    """Cost of opening AND closing both legs: 4 crossings in total."""
    return 2.0 * (fees[a] + fees[b])


def build_pair(norm: pd.DataFrame, asset: str, va: str, vb: str):
    """Align two venues' rates for one asset onto a common hourly grid."""
    a = norm[(norm.asset == asset) & (norm.exchange == va)]
    b = norm[(norm.asset == asset) & (norm.exchange == vb)]
    if a.empty or b.empty:
        return None

    lo = max(a.ts.min(), b.ts.min())
    hi = min(a.ts.max(), b.ts.max())
    if hi <= lo:
        return None

    grid = pd.DataFrame({"ts": pd.date_range(lo, hi, freq=GRID_FREQ, tz="UTC")})

    def attach(df, suffix):
        s = (df[["ts", "rate_per_day", "is_pinned"]]
             .sort_values("ts")
             .rename(columns={"rate_per_day": f"rate_{suffix}",
                              "is_pinned": f"pinned_{suffix}"}))
        return pd.merge_asof(grid, s, on="ts", direction="backward")

    m = attach(a, "a").merge(attach(b, "b")[["ts", "rate_b", "pinned_b"]],
                             on="ts", how="left")
    m = m.dropna(subset=["rate_a", "rate_b"])
    if m.empty:
        return None

    m["asset"] = asset
    m["venue_a"] = va
    m["venue_b"] = vb
    m["spread"] = m["rate_a"] - m["rate_b"]
    m["both_pinned"] = m["pinned_a"].astype(bool) & m["pinned_b"].astype(bool)
    return m


def main():
    if not os.path.exists(IN_PATH):
        print(f"Missing {IN_PATH} — run src/normalise.py first.")
        sys.exit(1)

    norm = pd.read_csv(IN_PATH)
    norm["ts"] = pd.to_datetime(norm["timestamp"], unit="ms", utc=True)

    venues = sorted(norm.exchange.unique())
    pairs = list(itertools.combinations(venues, 2))
    assets = sorted(norm.asset.unique())

    print(f"{len(assets)} assets x {len(pairs)} venue pairs")
    print(f"pairs: {', '.join(f'{a}/{b}' for a, b in pairs)}\n")

    panels, summary = [], []

    for i, asset in enumerate(assets, 1):
        for va, vb in pairs:
            m = build_pair(norm, asset, va, vb)
            if m is None:
                continue
            panels.append(m)

            s = m["spread"]
            rt_taker = round_trip_cost(va, vb, TAKER_FEE)
            rt_maker = round_trip_cost(va, vb, MAKER_FEE)
            be_taker = rt_taker / BENCHMARK_HOLD_DAYS
            be_maker = rt_maker / BENCHMARK_HOLD_DAYS

            summary.append({
                "asset": asset, "venue_a": va, "venue_b": vb,
                "pair": f"{va}/{vb}",
                "n_hours": len(m),
                "days": (m.ts.max() - m.ts.min()).total_seconds() / 86400,
                "spread_mean": s.mean(),
                "spread_median": s.median(),
                "spread_std": s.std(),
                "abs_spread_mean": s.abs().mean(),
                "abs_spread_p90": s.abs().quantile(0.90),
                "abs_spread_p99": s.abs().quantile(0.99),
                "abs_spread_max": s.abs().max(),
                "pct_both_pinned": m.both_pinned.mean(),
                "pct_exactly_zero": (s == 0).mean(),
                "roundtrip_taker": rt_taker,
                "roundtrip_maker": rt_maker,
                "breakeven_daily_taker": be_taker,
                "breakeven_daily_maker": be_maker,
                "pct_above_be_taker": (s.abs() > be_taker).mean(),
                "pct_above_be_maker": (s.abs() > be_maker).mean(),
                "autocorr_1h": s.autocorr(lag=1),
                "autocorr_24h": s.autocorr(lag=24),
            })
        if i % 10 == 0 or i == len(assets):
            print(f"\r  {i}/{len(assets)} assets", end="", flush=True)
    print()

    if not panels:
        print("No pairs built — check the normalised input.")
        sys.exit(1)

    panel = pd.concat(panels, ignore_index=True)
    cols = ["ts", "asset", "venue_a", "venue_b", "rate_a", "rate_b",
            "spread", "both_pinned"]
    panel[cols].to_csv(PANEL_PATH, index=False, compression="gzip")

    summ = pd.DataFrame(summary).sort_values("abs_spread_mean", ascending=False)
    summ.to_csv(SUMMARY_PATH, index=False)

    print()
    print("=" * 78)
    print(f"{len(panel):,} hourly observations across {len(summ)} pair-series")
    print(f"  -> {PANEL_PATH}")
    print(f"  -> {SUMMARY_PATH}")
    print("=" * 78)

    print("\nCoverage by pair (per-pair windows, not truncated to the shortest):")
    for pair, g in summ.groupby("pair"):
        print(f"  {pair:<32s} {len(g):>3d} assets  "
              f"{g.days.median():>6.0f} days median")

    print("\nDEAD TIME — both legs pinned on the interest-rate anchor "
          "(spread exactly 0):")
    for pair, g in summ.groupby("pair"):
        print(f"  {pair:<32s} {g.pct_both_pinned.mean():>6.1%}")

    print("\n" + "-" * 78)
    print(f"THE SCREEN: how often does |spread| clear the round-trip cost, "
          f"assuming a {BENCHMARK_HOLD_DAYS:g}-day hold?")
    print("-" * 78)
    print(f"  {'pair':<32s} {'BE/day':>8s} {'taker':>8s} {'maker':>8s}")
    for pair, g in summ.groupby("pair"):
        print(f"  {pair:<32s} {g.breakeven_daily_taker.iloc[0]:>7.3%} "
              f"{g.pct_above_be_taker.mean():>7.1%} "
              f"{g.pct_above_be_maker.mean():>7.1%}")
    print("\n  'taker'/'maker' = share of hours the spread is wide enough to pay")
    print("  for the round trip over 3 days. This is the whole strategy in one")
    print("  number: if it is near zero everywhere, there is nothing to trade.")

    print("\n" + "-" * 78)
    print("TOP 15 PAIR-SERIES BY MEAN ABSOLUTE SPREAD")
    print("-" * 78)
    print(f"  {'asset':<10s} {'pair':<30s} {'mean|s|':>8s} {'p99':>8s} "
          f"{'>BE tk':>7s} {'ac24h':>6s}")
    for r in summ.head(15).itertuples():
        print(f"  {r.asset:<10s} {r.pair:<30s} {r.abs_spread_mean:>7.3%} "
              f"{r.abs_spread_p99:>7.3%} {r.pct_above_be_taker:>6.1%} "
              f"{r.autocorr_24h:>6.2f}")

    print("\nNext: measure how fast these spreads decay (half-life). That is what")
    print("turns 'the spread is wide today' into 'here is what I expect to earn'.")


if __name__ == "__main__":
    main()
