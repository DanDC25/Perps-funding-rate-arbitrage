"""
liquidity.py — slippage by trade size, maker feasibility, edge net of cost.

Usage:  python src/liquidity.py
Input:  data/depth_snapshots.csv, data/basis_risk.csv, data/event_study.csv
Output: data/liquidity_cost.csv, data/edge_by_size.csv
"""

import itertools
import os
import sys
from math import erf, sqrt

import numpy as np
import pandas as pd

DATA_DIR = "data"
DEPTH = f"{DATA_DIR}/depth_snapshots.csv"
BASIS = f"{DATA_DIR}/basis_risk.csv"
EVENT = f"{DATA_DIR}/event_study.csv"

TRADE_SIZES = [10_000, 50_000, 100_000, 250_000, 1_000_000]
HORIZON_H = 720

TAKER = {"binanceusdm": 0.00050, "bybit": 0.00060,
         "okx": 0.00050, "hyperliquid": 0.00045}
MAKER = {"binanceusdm": 0.00020, "bybit": 0.00010,
         "okx": 0.00020, "hyperliquid": 0.00015}

BUCKETS = [5, 10, 25, 50]


def impact_bps(row, side, notional):
    """Bps of slippage to fill `notional`, by walking the measured buckets.

    We know the cumulative notional available within 5/10/25/50 bps. Find the
    first bucket that holds the order; interpolate inside it. Beyond the deepest
    measured bucket we extrapolate linearly, which UNDERSTATES cost — books thin
    out, they do not stay linear. Flagged in the output.
    """
    prev_bps, prev_not = 0.0, 0.0
    for b in BUCKETS:
        avail = row.get(f"{side}_notional_{b}bps", 0.0) or 0.0
        if notional <= avail:
            if avail <= prev_not:
                return float(b), False
            frac = (notional - prev_not) / (avail - prev_not)
            return prev_bps + frac * (b - prev_bps), False
        prev_bps, prev_not = float(b), avail
    if prev_not <= 0:
        return float("nan"), True
    return BUCKETS[-1] * (notional / prev_not), True


def main():
    for p in (DEPTH, BASIS, EVENT):
        if not os.path.exists(p):
            print(f"Missing {p} — run the earlier steps first.")
            sys.exit(1)

    d = pd.read_csv(DEPTH)
    agg = d.groupby(["exchange", "asset"]).median(numeric_only=True).reset_index()

    venues = sorted(agg.exchange.unique())
    pairs = list(itertools.combinations(venues, 2))

    rows = []
    for asset, g in agg.groupby("asset"):
        by_venue = {r.exchange: r for r in g.itertuples()}
        for va, vb in pairs:
            if va not in by_venue or vb not in by_venue:
                continue
            ra, rb = by_venue[va], by_venue[vb]
            for size in TRADE_SIZES:
                legs, extrap = [], False
                for r, sides in ((ra, ("bid", "ask")), (rb, ("ask", "bid"))):
                    for s in sides:
                        bps, ex_ = impact_bps(r._asdict(), s, size)
                        legs.append(bps)
                        extrap |= ex_
                if any(np.isnan(x) for x in legs):
                    continue
                slippage = sum(legs) / 1e4
                fees_taker = 2 * (TAKER[va] + TAKER[vb])
                fees_maker = 2 * (MAKER[va] + MAKER[vb])

                touch = min(
                    (ra._asdict().get("bid_notional_5bps") or 0),
                    (ra._asdict().get("ask_notional_5bps") or 0),
                    (rb._asdict().get("bid_notional_5bps") or 0),
                    (rb._asdict().get("ask_notional_5bps") or 0),
                )
                rows.append({
                    "asset": asset, "venue_a": va, "venue_b": vb,
                    "pair": f"{va}/{vb}", "trade_size_usd": size,
                    "slippage_all_legs": slippage,
                    "cost_taker": fees_taker + slippage,
                    "cost_maker": fees_maker,
                    "touch_notional": touch,
                    "maker_feasible": size <= touch,
                    "extrapolated": extrap,
                })

    if not rows:
        print("No cost rows built — check depth_snapshots.csv.")
        sys.exit(1)

    cost = pd.DataFrame(rows)
    cost.to_csv(f"{DATA_DIR}/liquidity_cost.csv", index=False)

    br = pd.read_csv(BASIS)
    br = br[br.horizon_h == HORIZON_H]
    ev = pd.read_csv(EVENT)
    ev = ev[(ev.entry_type == "signal") & (ev.horizon_h == HORIZON_H)]

    j = (cost.merge(br[["asset", "venue_a", "venue_b", "basis_std"]],
                    on=["asset", "venue_a", "venue_b"])
             .merge(ev[["asset", "venue_a", "venue_b", "mean_funding"]],
                    on=["asset", "venue_a", "venue_b"]))
    j["net_taker"] = j.mean_funding - j.cost_taker
    j["net_maker"] = j.mean_funding - j.cost_maker
    j["cr_taker"] = j.net_taker / j.basis_std
    j["cr_maker"] = j.net_maker / j.basis_std
    j.to_csv(f"{DATA_DIR}/edge_by_size.csv", index=False)

    def pwin(x):
        return 0.5 * (1 + erf(x / sqrt(2)))

    print("=" * 78)
    print(f"30-DAY EDGE vs TRADE SIZE   ({j.asset.nunique()} assets, "
          f"{len(j)//len(TRADE_SIZES)} pair-series)")
    print("=" * 78)
    print(f"  {'size':>10s} {'slippage':>10s} {'net taker':>10s} {'cr taker':>9s}"
          f" {'net maker':>10s} {'cr maker':>9s} {'P(win) mk':>10s}")
    for s in TRADE_SIZES:
        g = j[j.trade_size_usd == s]
        if g.empty:
            continue
        crm = g.cr_maker.median()
        print(f"  ${s/1000:>8.0f}k {g.slippage_all_legs.median():>9.3%} "
              f"{g.net_taker.median():>9.3%} {g.cr_taker.median():>8.2f} "
              f"{g.net_maker.median():>9.3%} {crm:>8.2f} {pwin(crm):>9.1%}")

    print("\n  slippage = all four legs, walking the measured book")
    print("  maker cost excludes slippage by construction — an optimistic")
    print("  bound that also assumes both legs fill. See feasibility below.")

    print("\n" + "-" * 78)
    print("IS THE MAKER CASE EVEN ACHIEVABLE?")
    print("-" * 78)
    print("  (size must fit inside the notional resting within 5bps of mid")
    print("   on the thinnest of the four legs)")
    for s in TRADE_SIZES:
        g = j[j.trade_size_usd == s]
        if g.empty:
            continue
        feas = g[g.maker_feasible]
        crm = feas.cr_maker.median() if len(feas) else float("nan")
        print(f"  ${s/1000:>8.0f}k   {len(feas):>4d} / {len(g)} series feasible"
              f"   median cr among those: {crm:>6.2f}")

    print("\n" + "-" * 78)
    print("HOW FAR CAN YOU SIZE? (taker, net > 0 at 30d)")
    print("-" * 78)
    for s in TRADE_SIZES:
        g = j[j.trade_size_usd == s]
        if g.empty:
            continue
        ok = (g.net_taker > 0).sum()
        print(f"  ${s/1000:>8.0f}k   {ok:>4d} / {len(g)} series still profitable"
              f"   ({g.extrapolated.mean():.0%} needed book extrapolation)")

    print("\n" + "-" * 78)
    print("TOP 10 BY TAKER CARRY/RISK AT $100k")
    print("-" * 78)
    t = j[j.trade_size_usd == 100_000].nlargest(10, "cr_taker")
    print(f"  {'asset':<9s} {'pair':<30s} {'slip':>7s} {'net':>8s} {'cr':>6s}")
    for r in t.itertuples():
        print(f"  {r.asset:<9s} {r.pair:<30s} {r.slippage_all_legs:>6.3%} "
              f"{r.net_taker:>7.3%} {r.cr_taker:>6.2f}")

    print(f"\nWrote {DATA_DIR}/liquidity_cost.csv and "
          f"{DATA_DIR}/edge_by_size.csv")


if __name__ == "__main__":
    main()
