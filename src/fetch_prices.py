"""
fetch_prices.py — hourly OHLCV per venue for the selected universe.

Usage:  python src/fetch_prices.py [--days 180] [--force]
Input:  data/selected.csv
Output: data/prices/{exchange}.csv
"""

import argparse
import os
import sys
import time

import ccxt
import pandas as pd

DATA_DIR = "data"
OUT_DIR = f"{DATA_DIR}/prices"
TIMEFRAME = "1h"
DEFAULT_DAYS = 180

VENUE_PAGE_LIMIT = {
    "binanceusdm": 1000,
    "bybit": 1000,
    "okx": 100,
    "hyperliquid": 500,
}
FALLBACK_PAGE_LIMIT = 500
MAX_RETRIES = 4
MAX_PAGES = 2000
MS_PER_HOUR = 3_600_000
MIN_ACCEPTABLE_COVERAGE = 0.90


def page_limit_for(venue):
    return VENUE_PAGE_LIMIT.get(venue, FALLBACK_PAGE_LIMIT)


def fetch_page(exchange, symbol, cursor_ms, limit):
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            return exchange.fetch_ohlcv(symbol, TIMEFRAME, since=cursor_ms,
                                        limit=limit), None
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:120]}"
            time.sleep(2.0 * (2 ** attempt))
    return None, last_error


def fetch_symbol_history(exchange, venue, symbol, since_ms, until_ms):
    limit = page_limit_for(venue)
    rows = []
    cursor = since_ms
    pages = 0

    while cursor < until_ms and pages < MAX_PAGES:
        batch, error = fetch_page(exchange, symbol, cursor, limit)
        if batch is None:
            return rows, error
        if not batch:
            break

        batch.sort(key=lambda bar: bar[0])
        newest = batch[-1][0]
        rows.extend(batch)
        pages += 1

        if newest <= cursor:
            break
        cursor = newest + 1

    if pages >= MAX_PAGES:
        return rows, f"page cap {MAX_PAGES} reached before reaching end of window"
    return rows, None


def coverage_ratio(rows, since_ms, until_ms):
    expected = max(1, (until_ms - since_ms) // MS_PER_HOUR)
    return len(rows) / expected


def load_existing(path, force):
    if force or not os.path.exists(path):
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except Exception:
        return pd.DataFrame()


def resume_points(existing):
    if existing.empty or "symbol" not in existing:
        return {}
    return (existing.groupby("symbol")["timestamp"].max() + 1).to_dict()


def collect_venue(venue, legs, since_ms, until_ms, force):
    path = f"{OUT_DIR}/{venue}.csv"
    existing = load_existing(path, force)
    resume = resume_points(existing)

    exchange = getattr(ccxt, venue)({"enableRateLimit": True, "timeout": 30000})
    collected = []
    failures = []
    thin = []
    started = time.time()

    for index, leg in enumerate(legs.itertuples(), 1):
        start = max(since_ms, resume.get(leg.ccxt_symbol, since_ms))
        if start >= until_ms:
            continue

        rows, error = fetch_symbol_history(exchange, venue, leg.ccxt_symbol,
                                           start, until_ms)
        if error:
            failures.append((venue, leg.asset, error))

        ratio = coverage_ratio(rows, start, until_ms)
        if not error and ratio < MIN_ACCEPTABLE_COVERAGE:
            thin.append((leg.asset, len(rows), ratio))

        for timestamp, _o, _h, _l, close, volume in rows:
            collected.append({
                "exchange": venue,
                "asset": leg.asset,
                "symbol": leg.ccxt_symbol,
                "timestamp": int(timestamp),
                "close": float(close),
                "volume": float(volume or 0),
            })

        print(f"\r  [{venue}] {index}/{len(legs)} {leg.asset:<11s} "
              f"+{len(rows):>6d}  ({time.time() - started:>5.0f}s)",
              end="", flush=True)
    print()

    frame = pd.DataFrame(collected)
    if not existing.empty:
        frame = pd.concat([existing, frame], ignore_index=True)
    if frame.empty:
        print(f"  [{venue}] NO DATA")
        return failures, thin

    frame = (frame.drop_duplicates(subset=["symbol", "timestamp"])
                  .sort_values(["asset", "timestamp"])
                  .reset_index(drop=True))
    frame.to_csv(path, index=False)
    print(f"  [{venue}] {len(frame):,} bars -> {path}\n")
    return failures, thin


def report_coverage(venues, requested_days):
    expected_bars = requested_days * 24
    print("=" * 78)
    shortfalls = []

    for venue in venues:
        path = f"{OUT_DIR}/{venue}.csv"
        if not os.path.exists(path):
            continue
        frame = pd.read_csv(path)
        stamps = pd.to_datetime(frame.timestamp, unit="ms", utc=True)
        bars_per_asset = len(frame) / max(1, frame.asset.nunique())
        span_days = (frame.timestamp.max() - frame.timestamp.min()) / 86_400_000
        ratio = bars_per_asset / expected_bars

        flag = "" if ratio >= MIN_ACCEPTABLE_COVERAGE else "  <-- SHORT"
        print(f"{venue:<14s} {len(frame):>9,} bars | {frame.asset.nunique():>3d} assets | "
              f"{bars_per_asset:>6,.0f}/asset | {span_days:>5.0f}d | "
              f"{stamps.min():%Y-%m-%d} -> {stamps.max():%Y-%m-%d}{flag}")

        if ratio < MIN_ACCEPTABLE_COVERAGE:
            shortfalls.append((venue, bars_per_asset, expected_bars, span_days))

    if shortfalls:
        print("\nCOVERAGE FAILURE")
        for venue, got, expected, span in shortfalls:
            print(f"  {venue}: {got:,.0f} bars/asset against {expected:,} requested "
                  f"({span:.0f}d of {requested_days}d)")
        print("\n  Downstream volatility and basis statistics are not comparable")
        print("  across venues while this holds. Re-run this step before using")
        print("  basis.py, backtest.py or risk.py.")
        return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    try:
        selected = pd.read_csv(f"{DATA_DIR}/selected.csv")
    except FileNotFoundError:
        print("Missing data/selected.csv — run src/select_universe.py first.")
        sys.exit(1)

    os.makedirs(OUT_DIR, exist_ok=True)
    until_ms = int(time.time() * 1000)
    since_ms = until_ms - args.days * 86_400_000

    print(f"Collecting {args.days}d of {TIMEFRAME} closes: "
          f"{selected.asset.nunique()} assets x {selected.exchange.nunique()} venues\n")

    all_failures = []
    all_thin = []
    for venue in sorted(selected.exchange.unique()):
        legs = selected[selected.exchange == venue]
        failures, thin = collect_venue(venue, legs, since_ms, until_ms, args.force)
        all_failures.extend(failures)
        all_thin.extend((venue, *t) for t in thin)

    complete = report_coverage(sorted(selected.exchange.unique()), args.days)

    if all_thin:
        print(f"\n{len(all_thin)} symbols below {MIN_ACCEPTABLE_COVERAGE:.0%} coverage:")
        for venue, asset, bars, ratio in all_thin[:15]:
            print(f"  {venue:<14s} {asset:<11s} {bars:>6,d} bars ({ratio:.0%})")

    if all_failures:
        print(f"\n{len(all_failures)} fetch failures:")
        for venue, asset, error in all_failures[:15]:
            print(f"  {venue:<14s} {asset:<11s} {error}")

    if not complete:
        sys.exit(1)


if __name__ == "__main__":
    main()
