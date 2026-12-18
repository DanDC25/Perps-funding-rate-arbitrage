"""
universe.py — scan every venue for tradeable perpetuals and join on asset.

Usage:  python src/universe.py
Output: data/universe.csv, data/universe_common.csv
"""

import os
import re
import sys
import time
from collections import defaultdict

import ccxt
import pandas as pd

DATA_DIR = "data"

EXCHANGES = ["binanceusdm", "bybit", "okx", "hyperliquid"]

QUOTES = ["USDT", "USDC"]

MIN_VENUES = 3

MULTIPLIER_PATTERNS = [
    (re.compile(r"^1000000(?=[A-Z])"), 1_000_000),
    (re.compile(r"^100000(?=[A-Z])"),    100_000),
    (re.compile(r"^10000(?=[A-Z])"),      10_000),
    (re.compile(r"^1000(?=[A-Z])"),        1_000),
    (re.compile(r"^k(?=[A-Z])"),           1_000),
    (re.compile(r"^K(?=[A-Z])"),           1_000),
]


def strip_multiplier(base: str):
    """'1000PEPE' -> ('PEPE', 1000).  'BTC' -> ('BTC', 1)."""
    for pattern, mult in MULTIPLIER_PATTERNS:
        if pattern.match(base):
            return pattern.sub("", base), mult
    return base, 1


def fetch_venue(name: str) -> pd.DataFrame:
    try:
        ex = getattr(ccxt, name)({"enableRateLimit": True, "timeout": 30000})
        markets = ex.load_markets()
    except Exception as exc:
        print(f"  [{name}] FAILED to load markets: {type(exc).__name__}: {exc}")
        return pd.DataFrame()

    tickers = {}
    try:
        tickers = ex.fetch_tickers()
    except Exception as exc:
        print(f"  [{name}] fetch_tickers unavailable ({type(exc).__name__}); "
              f"volume will be blank")

    rows, skipped = [], defaultdict(int)
    for symbol, m in markets.items():
        if not m.get("swap"):
            skipped["not a swap"] += 1
            continue
        if not m.get("linear"):
            skipped["not linear (inverse/coin-margined)"] += 1
            continue
        if not m.get("active"):
            skipped["inactive/delisted"] += 1
            continue
        if m.get("quote") not in QUOTES:
            skipped[f"quote not in {QUOTES}"] += 1
            continue

        base_clean, name_mult = strip_multiplier(m["base"])
        contract_size = m.get("contractSize") or 1
        t = tickers.get(symbol) or {}

        rows.append({
            "exchange":        name,
            "asset":           base_clean,
            "quote":           m.get("quote"),
            "name_multiplier": name_mult,
            "contract_size":   contract_size,
            "effective_multiplier": name_mult * contract_size,
            "ccxt_symbol":     symbol,
            "exchange_symbol": m.get("id"),
            "quote_volume_24h": t.get("quoteVolume"),
            "last_price":      t.get("last"),
            "taker_fee":       m.get("taker"),
            "maker_fee":       m.get("maker"),
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df["_qrank"] = df["quote"].map({q: i for i, q in enumerate(QUOTES)})
        df = (df.sort_values("_qrank")
                .drop_duplicates(subset=["exchange", "asset"], keep="first")
                .drop(columns="_qrank"))

    print(f"  [{name}] {len(df)} perps kept "
          f"({', '.join(f'{q}:{(df.quote == q).sum()}' for q in QUOTES)})")
    for reason, n in sorted(skipped.items(), key=lambda kv: -kv[1]):
        print(f"      dropped {n:5d}  ({reason})")
    return df


def main():
    os.makedirs(DATA_DIR, exist_ok=True)

    print(f"Loading markets from {len(EXCHANGES)} venues...\n")
    frames = []
    for name in EXCHANGES:
        t0 = time.time()
        df = fetch_venue(name)
        if not df.empty:
            frames.append(df)
        print(f"      ({time.time() - t0:.1f}s)\n")

    if not frames:
        print("No venues responded. Check your network and try again.")
        sys.exit(1)

    universe = pd.concat(frames, ignore_index=True)

    coverage = (universe
                .groupby("asset")
                .agg(n_venues=("exchange", "nunique"),
                     venues=("exchange", lambda s: ",".join(sorted(set(s)))),
                     quotes=("quote", lambda s: ",".join(sorted(set(s)))),
                     min_venue_volume_24h=("quote_volume_24h", "min"),
                     max_venue_volume_24h=("quote_volume_24h", "max"),
                     median_venue_volume_24h=("quote_volume_24h", "median"))
                .sort_values(["n_venues", "min_venue_volume_24h"],
                             ascending=[False, False]))

    coverage["volume_ratio"] = (coverage["max_venue_volume_24h"]
                                / coverage["min_venue_volume_24h"])

    common = coverage[coverage["n_venues"] >= MIN_VENUES]

    universe.to_csv(f"{DATA_DIR}/universe.csv", index=False)
    common.to_csv(f"{DATA_DIR}/universe_common.csv")

    print("=" * 78)
    print(f"{len(universe):,} venue-listings across {universe['asset'].nunique():,} "
          f"distinct assets")
    print()
    print("Assets by venue count:")
    for n in sorted(coverage["n_venues"].unique(), reverse=True):
        print(f"  on {n} venue(s): {(coverage['n_venues'] == n).sum():4d} assets")
    print()
    print(f"{len(common)} assets on >= {MIN_VENUES} venues")
    print()

    def fmt(v):
        if pd.isna(v):
            return "     n/a"
        return f"${v/1e9:6.2f}B" if v >= 1e9 else f"${v/1e6:6.1f}M"

    print(f"Top 50 on >= {MIN_VENUES} venues, ranked by MINIMUM venue volume:")
    print("-" * 78)
    print(f"  {'asset':<12s} {'v':>2s}  {'min-leg':>9s} {'max-leg':>9s} "
          f"{'ratio':>6s}  venues")
    print("-" * 78)
    for asset, row in common.head(50).iterrows():
        ratio = row["volume_ratio"]
        flag = " !" if pd.notna(ratio) and ratio > 50 else "  "
        print(f"  {asset:<12s} {int(row['n_venues']):>2d}  "
              f"{fmt(row['min_venue_volume_24h']):>9s} "
              f"{fmt(row['max_venue_volume_24h']):>9s} "
              f"{ratio:>6.1f}{flag} {row['venues']}")
    print("-" * 78)
    print("  ! = one venue reports >50x the other. Check before trusting.")

    mismatch = universe.groupby("asset")["effective_multiplier"].nunique()
    mismatch = mismatch[mismatch > 1]
    if len(mismatch):
        print()
        print(f"!! {len(mismatch)} assets have DIFFERENT effective contract sizes "
              f"across venues.")
        print("   Funding rate comparison stays valid (rates are dimensionless).")
        print("   Position sizing and any price-level comparison must divide by")
        print("   effective_multiplier or your two legs will not be delta-neutral.")
        shown = universe[universe["asset"].isin(mismatch.index)]
        for asset in list(mismatch.index)[:25]:
            sub = shown[shown["asset"] == asset]
            detail = ", ".join(f"{r.exchange}:{r.ccxt_symbol}"
                               f"(x{r.effective_multiplier:g})"
                               for r in sub.itertuples())
            print(f"     {asset:<10s} {detail}")
        if len(mismatch) > 25:
            print(f"     ... and {len(mismatch) - 25} more (see universe.csv)")

    mixed = universe.groupby("asset")["quote"].nunique()
    mixed = mixed[mixed > 1]
    if len(mixed):
        print()
        print(f"!! {len(mixed)} assets are quoted in DIFFERENT stablecoins across "
              f"venues.")
        print("   A USDT leg against a USDC leg is not a pure funding trade: you")
        print("   are also long one stablecoin and short the other. Normally ~0,")
        print("   but not during a depeg. This belongs in the risk section.")

    print()
    print(f"Wrote {DATA_DIR}/universe.csv and {DATA_DIR}/universe_common.csv")


if __name__ == "__main__":
    main()
