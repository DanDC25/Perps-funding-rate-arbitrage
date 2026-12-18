"""
select_universe.py — apply the venue, liquidity and sanity filters.

Usage:  python src/select_universe.py
Input:  data/universe.csv, data/universe_common.csv
Output: data/selected.csv
"""

import os
import sys

import pandas as pd

DATA_DIR = "data"

REQUIRE_N_VENUES = 4
MIN_LEG_VOLUME_USD = 1_000_000
TASK_MINIMUM_NAMES = 30

NON_CRYPTO_TRIPWIRE = {
    "NVDA", "INTC", "MU", "MRVL", "SNDK", "CRCL", "NBIS", "LITE", "DRAM",
    "SAMSUNG", "SKHYNIX", "SKHY", "EWY", "SOXL", "SOXS", "SPCX", "CBRS",
    "XAU", "XAG", "CL", "BZ", "MUU", "ORU", "SNXX", "BEAT", "APR",
}


def main():
    try:
        universe = pd.read_csv(f"{DATA_DIR}/universe.csv")
        coverage = pd.read_csv(f"{DATA_DIR}/universe_common.csv")
    except FileNotFoundError as exc:
        print(f"Missing input: {exc.filename}\nRun src/universe.py first.")
        sys.exit(1)

    if "quote" not in universe.columns:
        print("universe.csv has the v1 schema (no 'quote' column).\n"
              "Re-run src/universe.py — you are looking at a stale file.")
        sys.exit(1)

    n_start = len(coverage)

    step1 = coverage[coverage["n_venues"] >= REQUIRE_N_VENUES]
    print(f"Filter 1  on all {REQUIRE_N_VENUES} venues        "
          f"{n_start:>5d} -> {len(step1):>4d} assets")

    step2 = step1[step1["min_venue_volume_24h"] >= MIN_LEG_VOLUME_USD]
    print(f"Filter 2  min-leg vol >= ${MIN_LEG_VOLUME_USD/1e6:.0f}m     "
          f"{len(step1):>5d} -> {len(step2):>4d} assets")

    selected = step2.sort_values("min_venue_volume_24h", ascending=False)

    leaked = set(selected["asset"]) & NON_CRYPTO_TRIPWIRE
    if leaked:
        print()
        print("!! ASSUMPTION BROKEN: tokenised equity/commodity tickers survived "
              "the 4-venue filter:")
        print(f"   {sorted(leaked)}")
        print("   A venue has started listing them. You now DO need a product")
        print("   classifier — do not proceed until this is resolved, or your")
        print("   funding statistics will mix two unrelated processes.")
        sys.exit(1)

    if len(selected) < TASK_MINIMUM_NAMES:
        print()
        print(f"!! Only {len(selected)} names survived; the brief needs "
              f"{TASK_MINIMUM_NAMES}+.")
        print(f"   Loosen MIN_LEG_VOLUME_USD (currently "
              f"${MIN_LEG_VOLUME_USD:,}) and re-run.")
        sys.exit(1)

    legs = universe[universe["asset"].isin(selected["asset"])].copy()
    legs = legs.merge(selected[["asset", "min_venue_volume_24h", "volume_ratio"]],
                      on="asset", how="left")
    legs = legs.sort_values(["min_venue_volume_24h", "asset", "exchange"],
                            ascending=[False, True, True])

    os.makedirs(DATA_DIR, exist_ok=True)
    legs.to_csv(f"{DATA_DIR}/selected.csv", index=False)

    n_assets = legs["asset"].nunique()
    n_legs = len(legs)
    n_pairs = n_assets * (REQUIRE_N_VENUES * (REQUIRE_N_VENUES - 1) // 2)

    print()
    print("=" * 70)
    print(f"SELECTED  {n_assets} assets x {REQUIRE_N_VENUES} venues = {n_legs} "
          f"funding series to collect")
    print(f"          {n_pairs} tradeable venue-pairs "
          f"({REQUIRE_N_VENUES} choose 2 = "
          f"{REQUIRE_N_VENUES*(REQUIRE_N_VENUES-1)//2} per asset)")
    print("=" * 70)
    print()

    for i, (asset, grp) in enumerate(
            legs.groupby("asset", sort=False), start=1):
        vol = grp["min_venue_volume_24h"].iloc[0]
        quotes = "/".join(sorted(set(grp["quote"])))
        mults = grp["effective_multiplier"].nunique()
        warn = "  <- multiplier differs across venues" if mults > 1 else ""
        print(f"{i:>3d}. {asset:<11s} min-leg ${vol/1e6:>8.1f}m  {quotes}{warn}")

    print()
    print(f"Wrote {DATA_DIR}/selected.csv")
    print("Next: python src/fetch_funding.py")


if __name__ == "__main__":
    main()
