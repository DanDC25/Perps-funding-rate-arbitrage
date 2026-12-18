"""
fetch_depth.py — live order book snapshots. Depth is not archived by any venue.

Usage:  python src/fetch_depth.py [--rounds 3]
Input:  data/selected.csv
Output: data/depth_snapshots.csv
"""

import argparse
import os
import sys
import time

import ccxt
import pandas as pd

DATA_DIR = "data"
OUT = f"{DATA_DIR}/depth_snapshots.csv"
DEPTH_LIMIT = 100
SLEEP_BETWEEN_ROUNDS = 20


def _levels(raw):
    """Normalise book levels to (price, qty).

    Venues differ: most return [price, qty], but OKX returns
    [price, size, liquidated_orders, num_orders]. Unpacking with `for p, q in`
    raises on the 4-element form — which is how the OKX capture came back with
    zero rows and no visible error. Index instead of unpack.
    """
    out = []
    for lvl in raw or []:
        try:
            p, q = float(lvl[0]), float(lvl[1])
        except (TypeError, ValueError, IndexError):
            continue
        if p > 0 and q > 0:
            out.append((p, q))
    return out


def book_metrics(ob, venue, asset, symbol, mult):
    bids = _levels(ob.get("bids"))
    asks = _levels(ob.get("asks"))
    if not bids or not asks:
        return None
    best_bid, best_ask = bids[0][0], asks[0][0]
    mid = (best_bid + best_ask) / 2
    row = {
        "exchange": venue, "asset": asset, "symbol": symbol,
        "ts": int(time.time() * 1000),
        "mid": mid,
        "half_spread_bps": 1e4 * (best_ask - best_bid) / 2 / mid,
    }
    for side, levels, sign in (("ask", asks, +1), ("bid", bids, -1)):
        for bps in (5, 10, 25, 50):
            limit = mid * (1 + sign * bps / 1e4)
            notional = 0.0
            for p, q in levels:
                if (sign > 0 and p > limit) or (sign < 0 and p < limit):
                    break
                notional += p * q * mult
            row[f"{side}_notional_{bps}bps"] = notional
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=3,
                    help="snapshots per symbol, averaged (reduces luck)")
    args = ap.parse_args()

    try:
        sel = pd.read_csv(f"{DATA_DIR}/selected.csv")
    except FileNotFoundError:
        print("Missing data/selected.csv — run src/select_universe.py first.")
        sys.exit(1)

    rows, failures = [], []
    for r in range(1, args.rounds + 1):
        print(f"\n--- round {r}/{args.rounds} ---")
        for venue in sorted(sel.exchange.unique()):
            legs = sel[sel.exchange == venue]
            ex = getattr(ccxt, venue)({"enableRateLimit": True, "timeout": 30000})
            t0 = time.time()
            venue_rows = 0
            for i, leg in enumerate(legs.itertuples(), 1):
                try:
                    ob = ex.fetch_order_book(leg.ccxt_symbol, limit=DEPTH_LIMIT)
                    m = book_metrics(ob, venue, leg.asset, leg.ccxt_symbol,
                                     getattr(leg, "effective_multiplier", 1) or 1)
                    if m:
                        rows.append(m)
                        venue_rows += 1
                    else:
                        failures.append((venue, leg.asset, "empty book returned"))
                except Exception as exc:
                    failures.append((venue, leg.asset,
                                     f"{type(exc).__name__}: {str(exc)[:80]}"))
                print(f"\r  [{venue}] {i}/{len(legs)} {leg.asset:<11s} "
                      f"({time.time()-t0:>4.0f}s)", end="", flush=True)
            status = "OK" if venue_rows == len(legs) else "!! INCOMPLETE"
            print(f"\r  [{venue}] {venue_rows}/{len(legs)} captured   {status}"
                  f"{' ' * 20}")
        if r < args.rounds:
            time.sleep(SLEEP_BETWEEN_ROUNDS)

    if not rows:
        print("No depth captured.")
        sys.exit(1)

    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False)

    agg = (df.groupby(["exchange", "asset"])
             .agg(half_spread_bps=("half_spread_bps", "median"),
                  ask_10bps=("ask_notional_10bps", "median"),
                  bid_10bps=("bid_notional_10bps", "median"),
                  ask_25bps=("ask_notional_25bps", "median"),
                  n=("mid", "size"))
             .reset_index())

    print("\n" + "=" * 74)
    print(f"{len(df):,} snapshots -> {OUT}")
    print("=" * 74)
    print("\nMedian half-spread by venue (bps) — the floor on taker cost:")
    print(agg.groupby("exchange").half_spread_bps.median().round(2).to_string())
    print("\nMedian notional available within 10bps of mid, by venue:")
    for v, g in agg.groupby("exchange"):
        print(f"  {v:<14s} ${g.ask_10bps.median()/1e3:>8.1f}k")
    print("\nAssets captured per venue:")
    got = df.groupby("exchange").asset.nunique()
    expected = sel.groupby("exchange").asset.nunique()
    for v in sorted(expected.index):
        n = int(got.get(v, 0))
        flag = "" if n == expected[v] else "   <-- MISSING, pairs will drop out"
        print(f"  {v:<14s} {n:>3d} / {expected[v]}{flag}")

    if failures:
        fdf = pd.DataFrame(failures, columns=["exchange", "asset", "error"])
        fdf.to_csv(f"{DATA_DIR}/depth_failures.csv", index=False)
        print(f"\n{len(failures)} failures -> {DATA_DIR}/depth_failures.csv")
        print("  by venue and reason:")
        for (v, e), n in fdf.groupby(["exchange", "error"]).size().items():
            print(f"    {v:<14s} {n:>4d}x  {e}")


if __name__ == "__main__":
    main()
