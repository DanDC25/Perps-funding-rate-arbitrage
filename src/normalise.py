"""
normalise.py — convert every funding rate to percent per day.

Intervals are inferred per settlement from the gap to the previous one, snapped
to the allowed set, and the interest-rate anchor is scaled to match.

Usage:  python src/normalise.py
Input:  data/funding/{exchange}.csv
Output: data/funding_normalised.csv
"""

import os
import sys

import numpy as np
import pandas as pd

DATA_DIR = "data"
FUNDING_DIR = f"{DATA_DIR}/funding"
OUT_PATH = f"{DATA_DIR}/funding_normalised.csv"

VENUES = ["binanceusdm", "bybit", "okx", "hyperliquid"]

ALLOWED_INTERVALS = np.array([1.0, 2.0, 4.0, 8.0])

ANCHOR_PER_8H = 0.0001

FLOAT_TOL = 1e-9


def snap_interval(hours: pd.Series) -> pd.Series:
    """Map a measured gap to the nearest interval a venue actually uses."""
    idx = np.abs(hours.values[:, None] - ALLOWED_INTERVALS[None, :]).argmin(axis=1)
    return pd.Series(ALLOWED_INTERVALS[idx], index=hours.index)


def load_all() -> pd.DataFrame:
    frames = []
    for venue in VENUES:
        path = f"{FUNDING_DIR}/{venue}.csv"
        if not os.path.exists(path):
            print(f"  [{venue}] missing {path} — skipping")
            continue
        df = pd.read_csv(path)
        frames.append(df)
        print(f"  [{venue}] {len(df):,} rows")
    if not frames:
        print("No funding data found. Run src/fetch_funding.py first.")
        sys.exit(1)
    return pd.concat(frames, ignore_index=True)


def main():
    print("Loading raw funding history...")
    df = load_all()

    df = (df.drop_duplicates(subset=["exchange", "symbol", "timestamp"])
            .sort_values(["exchange", "asset", "timestamp"])
            .reset_index(drop=True))

    g = df.groupby(["exchange", "asset"], sort=False)

    df["gap_h"] = g["timestamp"].diff() / 3_600_000.0

    plausible = df["gap_h"].where(df["gap_h"] <= ALLOWED_INTERVALS.max() * 1.1)
    modal = (plausible.groupby([df["exchange"], df["asset"]])
                      .agg(lambda s: s.round(2).mode().iloc[0]
                           if len(s.dropna()) else np.nan))
    df["modal_h"] = pd.MultiIndex.from_frame(
        df[["exchange", "asset"]]).map(modal)

    df["is_gap"] = df["gap_h"] > ALLOWED_INTERVALS.max() * 1.1
    df["is_first"] = df["gap_h"].isna()

    interval = snap_interval(df["gap_h"].fillna(df["modal_h"]))
    interval = interval.where(~(df["is_gap"] | df["is_first"]), df["modal_h"])
    df["interval_h"] = interval

    df["rate_per_day"] = df["funding_rate"] * (24.0 / df["interval_h"])
    df["apr"] = df["rate_per_day"] * 365.0

    df["anchor"] = ANCHOR_PER_8H * (df["interval_h"] / 8.0)
    df["is_pinned"] = (df["funding_rate"] - df["anchor"]).abs() < FLOAT_TOL

    df["ts"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)

    out = df[["exchange", "asset", "symbol", "timestamp", "ts",
              "funding_rate", "interval_h", "is_gap", "is_first",
              "rate_per_day", "apr", "is_pinned"]]
    out.to_csv(OUT_PATH, index=False)

    print()
    print("=" * 78)
    print(f"NORMALISED {len(out):,} observations -> {OUT_PATH}")
    print("=" * 78)

    print("\nIntervals actually used (share of observations):")
    for venue in VENUES:
        v = out[out.exchange == venue]
        if v.empty:
            continue
        share = v["interval_h"].value_counts(normalize=True).sort_index()
        detail = "  ".join(f"{h:g}h={s:.1%}" for h, s in share.items())
        n_assets_multi = (v.groupby("asset")["interval_h"].nunique() > 1).sum()
        print(f"  {venue:<14s} {detail}"
              f"   ({n_assets_multi} assets used >1 interval)")

    print("\nData quality:")
    for venue in VENUES:
        v = out[out.exchange == venue]
        if v.empty:
            continue
        print(f"  {venue:<14s} missing-settlement gaps: {v.is_gap.sum():>5d} "
              f"({v.is_gap.mean():.2%})")

    print("\nEffect of normalisation — median rate, raw vs per-day:")
    print(f"  {'venue':<14s} {'raw median':>12s} {'per-day':>10s} {'APR':>9s}")
    for venue in VENUES:
        v = out[out.exchange == venue]
        if v.empty:
            continue
        print(f"  {venue:<14s} {v.funding_rate.median():>11.5%} "
              f"{v.rate_per_day.median():>9.4%} {v.apr.median():>8.2%}")
    print("\n  Raw medians are NOT comparable across these rows; per-day is.")

    print("\nAnchor dead zone (rate sits exactly on the interest-rate "
          "component):")
    for venue in VENUES:
        v = out[out.exchange == venue]
        if v.empty:
            continue
        naive = (v.funding_rate.round(6) == ANCHOR_PER_8H).mean()
        print(f"  {venue:<14s} {v.is_pinned.mean():>6.1%}   "
              f"(a naive 0.01%-only check would say {naive:.1%})")
    print("\n  When BOTH legs of a pair are pinned, the spread is exactly zero.")
    print("  Those observations are structurally untradeable, not merely poor.")


if __name__ == "__main__":
    main()
