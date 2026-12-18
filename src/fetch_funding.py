"""
fetch_funding.py — funding settlement history per venue, resumable from cache.

Usage:  python src/fetch_funding.py [--days 180] [--force]
Input:  data/selected.csv
Output: data/funding/{exchange}.csv
"""

import argparse
import os
import sys
import time
from collections import defaultdict

import ccxt
import pandas as pd

DATA_DIR = "data"
OUT_DIR = f"{DATA_DIR}/funding"

DEFAULT_LOOKBACK_DAYS = 180

PAGE_LIMIT = {
    "binanceusdm": 1000,
    "bybit":        200,
    "okx":          100,
    "hyperliquid":  500,
}

MAX_RETRIES = 4
RETRY_BACKOFF_SEC = 2.0

MAX_PAGES = 400


def make_exchange(name: str):
    return getattr(ccxt, name)({"enableRateLimit": True, "timeout": 30000})


def fetch_one(ex, venue: str, symbol: str, since_ms: int, until_ms: int):
    """Page forward through one symbol's funding history.

    Returns (rows, error_or_None). Never raises.
    """
    limit = PAGE_LIMIT.get(venue, 200)
    rows, cursor, pages = [], since_ms, 0

    while cursor < until_ms and pages < MAX_PAGES:
        batch, err = None, None
        for attempt in range(MAX_RETRIES):
            try:
                batch = ex.fetch_funding_rate_history(symbol, since=cursor,
                                                      limit=limit)
                break
            except Exception as exc:
                err = f"{type(exc).__name__}: {str(exc)[:150]}"
                time.sleep(RETRY_BACKOFF_SEC * (2 ** attempt))
        if batch is None:
            return rows, err
        if not batch:
            break

        batch.sort(key=lambda r: r["timestamp"])
        newest = batch[-1]["timestamp"]

        rows.extend(batch)
        pages += 1

        if newest <= cursor:
            break
        cursor = newest + 1

        if len(batch) < limit:
            break

    return rows, None


def load_existing(venue: str) -> pd.DataFrame:
    path = f"{OUT_DIR}/{venue}.csv"
    if not os.path.exists(path):
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except Exception:
        return pd.DataFrame()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=DEFAULT_LOOKBACK_DAYS)
    ap.add_argument("--force", action="store_true",
                    help="ignore cached files and refetch everything")
    args = ap.parse_args()

    try:
        sel = pd.read_csv(f"{DATA_DIR}/selected.csv")
    except FileNotFoundError:
        print("Missing data/selected.csv — run src/select_universe.py first.")
        sys.exit(1)

    os.makedirs(OUT_DIR, exist_ok=True)

    until_ms = int(time.time() * 1000)
    since_ms = until_ms - args.days * 86_400_000

    venues = sorted(sel["exchange"].unique())
    print(f"Collecting {args.days}d of funding history")
    print(f"  {sel['asset'].nunique()} assets x {len(venues)} venues = "
          f"{len(sel)} series\n")

    failures = []

    for venue in venues:
        legs = sel[sel["exchange"] == venue]
        existing = pd.DataFrame() if args.force else load_existing(venue)

        resume = {}
        if not existing.empty and "symbol" in existing.columns:
            resume = (existing.groupby("symbol")["timestamp"].max() + 1).to_dict()

        ex = make_exchange(venue)
        collected, t0 = [], time.time()

        for i, leg in enumerate(legs.itertuples(), start=1):
            start = max(since_ms, resume.get(leg.ccxt_symbol, since_ms))
            if start >= until_ms:
                continue

            rows, err = fetch_one(ex, venue, leg.ccxt_symbol, start, until_ms)
            if err:
                failures.append((venue, leg.asset, leg.ccxt_symbol, err))

            for r in rows:
                fr = r.get("fundingRate")
                if fr is None or r.get("timestamp") is None:
                    continue
                collected.append({
                    "exchange":     venue,
                    "asset":        leg.asset,
                    "symbol":       leg.ccxt_symbol,
                    "timestamp":    int(r["timestamp"]),
                    "datetime":     r.get("datetime"),
                    "funding_rate": float(fr),
                })

            done = f"{i}/{len(legs)}"
            print(f"\r  [{venue}] {done:<9s} {leg.asset:<11s} "
                  f"+{len(rows):>5d} rows  ({time.time()-t0:>5.0f}s)",
                  end="", flush=True)

        print()

        df = pd.DataFrame(collected)
        if not existing.empty:
            df = pd.concat([existing, df], ignore_index=True)
        if df.empty:
            print(f"  [{venue}] NO DATA COLLECTED")
            continue

        df = (df.drop_duplicates(subset=["symbol", "timestamp"])
                .sort_values(["asset", "timestamp"])
                .reset_index(drop=True))
        df.to_csv(f"{OUT_DIR}/{venue}.csv", index=False)
        print(f"  [{venue}] {len(df):,} rows -> {OUT_DIR}/{venue}.csv\n")

    print("=" * 74)
    print("QC REPORT")
    print("=" * 74)

    interval_report = defaultdict(lambda: defaultdict(int))

    for venue in venues:
        df = load_existing(venue)
        if df.empty:
            print(f"\n{venue}: EMPTY")
            continue

        df["ts"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        span = f"{df.ts.min():%Y-%m-%d} -> {df.ts.max():%Y-%m-%d}"
        print(f"\n{venue}: {len(df):,} rows | {df.asset.nunique()} assets | {span}")

        for asset, g in df.groupby("asset"):
            g = g.sort_values("timestamp")
            hrs = (g["timestamp"].diff() / 3_600_000).round(2).dropna()
            for h in hrs:
                interval_report[venue][h] += 1

        rates = df["funding_rate"]
        print(f"    funding rate: min {rates.min():+.6%}  "
              f"median {rates.median():+.6%}  max {rates.max():+.6%}")
        pinned = (rates.abs().round(6) == 0.0001).mean()
        print(f"    pinned at exactly 0.0100%: {pinned:.1%} of observations")

    print("\n" + "-" * 74)
    print("OBSERVED FUNDING INTERVALS (hours between consecutive settlements)")
    print("-" * 74)
    for venue, counts in interval_report.items():
        total = sum(counts.values())
        top = sorted(counts.items(), key=lambda kv: -kv[1])[:6]
        detail = "  ".join(f"{h:g}h:{n/total:.1%}" for h, n in top)
        print(f"  {venue:<14s} {detail}")
    print("\n  If a venue shows more than one interval, dynamic settlement")
    print("  frequency is live in your sample and must be handled per-event.")

    if failures:
        print("\n" + "!" * 74)
        print(f"{len(failures)} series failed:")
        for venue, asset, symbol, err in failures[:25]:
            print(f"  {venue:<14s} {asset:<11s} {err}")
        if len(failures) > 25:
            print(f"  ... and {len(failures)-25} more")

    print("\nNext: we normalise these to a common basis and compute spreads.")


if __name__ == "__main__":
    main()
