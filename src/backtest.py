"""
backtest.py — out-of-sample simulation with funding, basis and execution costs.

Pairs are ranked on the first half of the sample and traded in the second.
Position size per pair is capped at the largest tested size the measured book
can absorb as a resting order, so a maker fee is only ever applied to a size
that could actually have been filled as a maker.

Usage:  python src/backtest.py [--max-size 250000] [--hold-days 30] [--top 10]
                               [--step-days 7] [--leverage 2]
Output: data/backtest_trades.csv, data/backtest_summary.csv
"""

import argparse
import os
import sys
from collections import defaultdict

import numpy as np
import pandas as pd

DATA_DIR = "data"
NORM = f"{DATA_DIR}/funding_normalised.csv"
PANEL = f"{DATA_DIR}/spread_panel.csv.gz"
COST = f"{DATA_DIR}/liquidity_cost.csv"
PRICE_DIR = f"{DATA_DIR}/prices"

EPOCH = pd.Timestamp("1970-01-01", tz="UTC")
MS_PER_DAY = 86_400_000
MAX_STALE_MS = 6 * 3_600_000
MAX_SANE_BASIS = 0.05
PERIODS_PER_YEAR = 365.25 / 30.0

PAIR_KEYS = ["asset", "venue_a", "venue_b"]


def to_ms(series):
    stamps = pd.to_datetime(series, utc=True, format="ISO8601")
    return ((stamps - EPOCH) // pd.Timedelta(milliseconds=1)).astype("int64")


class CumulativeByVenueAsset:
    def __init__(self, frame, value_col, ts_col="timestamp"):
        self.index = {}
        for key, group in frame.groupby(["exchange", "asset"], sort=False):
            group = group.sort_values(ts_col)
            self.index[key] = (
                group[ts_col].to_numpy(),
                np.concatenate([[0.0], np.cumsum(group[value_col].to_numpy())]),
            )

    def over(self, venue, asset, start_ms, end_ms):
        found = self.index.get((venue, asset))
        if found is None:
            return np.nan
        stamps, cumulative = found
        lo = np.searchsorted(stamps, start_ms, side="right")
        hi = np.searchsorted(stamps, end_ms, side="right")
        return cumulative[hi] - cumulative[lo]


class LogPriceLookup:
    def __init__(self, frame):
        self.index = {}
        for key, group in frame.groupby(["exchange", "asset"], sort=False):
            group = group.sort_values("timestamp")
            self.index[key] = (
                group["timestamp"].to_numpy(),
                np.log(group["close"].to_numpy()),
            )

    def at(self, venue, asset, when_ms):
        found = self.index.get((venue, asset))
        if found is None:
            return np.nan
        stamps, log_price = found
        position = np.searchsorted(stamps, when_ms, side="right") - 1
        if not 0 <= position < len(log_price):
            return np.nan
        if when_ms - stamps[position] > MAX_STALE_MS:
            return np.nan
        return log_price[position]


def load_inputs():
    for path in (NORM, PANEL, COST):
        if not os.path.exists(path):
            print(f"Missing {path} — run the earlier steps first.")
            sys.exit(1)

    print("Loading...")
    normalised = pd.read_csv(NORM)
    panel = pd.read_csv(PANEL)
    panel["ts_ms"] = to_ms(panel["ts"])
    cost = pd.read_csv(COST)
    prices = pd.concat(
        [pd.read_csv(os.path.join(PRICE_DIR, f))
         for f in sorted(os.listdir(PRICE_DIR)) if f.endswith(".csv")],
        ignore_index=True,
    )
    return normalised, panel, cost, prices


def deployable_size(cost, max_size):
    candidates = cost[(cost.trade_size_usd <= max_size)
                      & cost.maker_feasible
                      & ~cost.extrapolated]
    if candidates.empty:
        return pd.DataFrame(columns=cost.columns)
    best = (candidates.sort_values("trade_size_usd")
                      .groupby(PAIR_KEYS, as_index=False)
                      .last())
    return best


def report_capacity(cost, sized, max_size):
    tested = cost[(cost.trade_size_usd == max_size) & ~cost.extrapolated]
    n_pairs = tested[PAIR_KEYS].drop_duplicates().shape[0]
    n_feasible = int(tested.maker_feasible.sum())

    print(f"\nCapacity at the requested ${max_size:,.0f}/leg:")
    print(f"  pairs with measured depth        {n_pairs:>5d}")
    print(f"  able to rest the full size       {n_feasible:>5d}")
    print(f"  tradeable after size reduction   {len(sized):>5d}")
    if not sized.empty:
        capped = int((sized.trade_size_usd < max_size).sum())
        print(f"  of which sized down              {capped:>5d}")
        print(f"  median deployable size          ${sized.trade_size_usd.median():>,.0f}")


def rank_in_sample(panel, split_ms, sized, top):
    in_sample = panel[panel.ts_ms < split_ms]
    ranked = (in_sample.groupby(PAIR_KEYS)["spread"]
                       .mean()
                       .rename("mean_spread_is")
                       .reset_index())
    ranked["abs_is"] = ranked.mean_spread_is.abs()

    keep = ["cost_taker", "cost_maker", "trade_size_usd", "touch_notional"]
    ranked = ranked.merge(sized[PAIR_KEYS + keep], on=PAIR_KEYS, how="inner")
    return ranked.nlargest(top, "abs_is")


def simulate(picks, panel, split_ms, funding, log_price, hold_days, step_days):
    hold_ms = hold_days * MS_PER_DAY
    step_ms = step_days * MS_PER_DAY
    trades = []
    skipped = defaultdict(int)

    for pick in picks.itertuples():
        window = panel[(panel.asset == pick.asset)
                       & (panel.venue_a == pick.venue_a)
                       & (panel.venue_b == pick.venue_b)
                       & (panel.ts_ms >= split_ms)]
        if window.empty:
            continue

        stamps = window.sort_values("ts_ms").ts_ms.to_numpy()
        side = 1.0 if pick.mean_spread_is > 0 else -1.0
        entry = stamps[0]

        while entry + hold_ms <= stamps[-1]:
            exit_at = entry + hold_ms

            funding_a = funding.over(pick.venue_a, pick.asset, entry, exit_at)
            funding_b = funding.over(pick.venue_b, pick.asset, entry, exit_at)
            price_a0 = log_price.at(pick.venue_a, pick.asset, entry)
            price_a1 = log_price.at(pick.venue_a, pick.asset, exit_at)
            price_b0 = log_price.at(pick.venue_b, pick.asset, entry)
            price_b1 = log_price.at(pick.venue_b, pick.asset, exit_at)

            legs = (funding_a, funding_b, price_a0, price_a1, price_b0, price_b1)
            if any(np.isnan(value) for value in legs):
                skipped["stale or missing price on a leg"] += 1
                entry += step_ms
                continue

            funding_pnl = side * (funding_a - funding_b)
            basis_pnl = side * ((price_b1 - price_b0) - (price_a1 - price_a0))

            if abs(basis_pnl) > MAX_SANE_BASIS:
                skipped[f"|basis| > {MAX_SANE_BASIS:.0%} — data problem"] += 1
                entry += step_ms
                continue

            for model, execution_cost in (("taker", pick.cost_taker),
                                          ("maker", pick.cost_maker)):
                net = funding_pnl + basis_pnl - execution_cost
                trades.append({
                    "asset": pick.asset,
                    "pair": f"{pick.venue_a}/{pick.venue_b}",
                    "fee_model": model,
                    "entry": pd.Timestamp(entry, unit="ms", tz="UTC"),
                    "exit": pd.Timestamp(exit_at, unit="ms", tz="UTC"),
                    "side": "short A/long B" if side > 0 else "long A/short B",
                    "funding": funding_pnl,
                    "basis": basis_pnl,
                    "cost": execution_cost,
                    "net": net,
                    "notional": pick.trade_size_usd,
                    "touch_notional": pick.touch_notional,
                    "pnl_usd": net * pick.trade_size_usd,
                })
            entry += step_ms

    return pd.DataFrame(trades), skipped


def summarise(trades, leverage):
    rows = []
    for model, group in trades.groupby("fee_model"):
        capital = (2.0 * group.notional / leverage).sum() / len(group)
        mean_notional = group.notional.mean()
        per_trade = group.net.mean()
        deviation = group.net.std()
        return_on_capital = per_trade * mean_notional / capital

        rows.append({
            "fee_model": model,
            "n_trades": len(group),
            "mean_funding": group.funding.mean(),
            "mean_basis": group.basis.mean(),
            "mean_cost": group.cost.mean(),
            "mean_net": per_trade,
            "hit_rate": (group.net > 0).mean(),
            "total_pnl_usd": group.pnl_usd.sum(),
            "mean_notional": mean_notional,
            "std_net": deviation,
            "sharpe_per_trade": per_trade / deviation if deviation else np.nan,
            "leverage": leverage,
            "return_on_capital": return_on_capital,
            "return_annualised": return_on_capital * PERIODS_PER_YEAR,
        })
    return pd.DataFrame(rows)


def print_results(trades, summary, hold_days, leverage):
    print("\n" + "=" * 78)
    print(f"BACKTEST  hold {hold_days}d  leverage {leverage}x  "
          f"({len(trades) // 2} trades)")
    print("=" * 78)
    print(f"  {'fees':<7s} {'n':>4s} {'funding':>9s} {'basis':>9s} {'cost':>9s}"
          f" {'net':>9s} {'hit':>6s} {'Sharpe/tr':>10s} {'ann.':>8s}")
    for row in summary.itertuples():
        print(f"  {row.fee_model:<7s} {row.n_trades:>4d} {row.mean_funding:>8.3%} "
              f"{row.mean_basis:>8.3%} {row.mean_cost:>8.3%} {row.mean_net:>8.3%} "
              f"{row.hit_rate:>5.0%} {row.sharpe_per_trade:>10.2f} "
              f"{row.return_annualised:>7.2%}")

    print("\n  net = funding + basis - cost, per trade, as % of notional")
    print(f"  ann. = return on capital at {leverage}x, both legs margined, "
          f"{PERIODS_PER_YEAR:.1f} holds/year")
    print("  Sharpe/tr is per trade, not annualised.")

    print("\n" + "-" * 78)
    print("P&L ATTRIBUTION (taker)")
    print("-" * 78)
    taker = trades[trades.fee_model == "taker"]
    print(f"  funding collected   {taker.funding.mean():+.4%}")
    print(f"  basis drift         {taker.basis.mean():+.4%}   "
          f"(sd {taker.basis.std():.4%})")
    print(f"  costs               {-taker.cost.mean():+.4%}")
    print(f"  {'-' * 30}")
    print(f"  net                 {taker.net.mean():+.4%}")

    print("\n" + "-" * 78)
    print("PER-PAIR (maker)")
    print("-" * 78)
    maker = trades[trades.fee_model == "maker"]
    per_pair = (maker.groupby(["asset", "pair"])
                     .agg(n=("net", "size"),
                          size_usd=("notional", "first"),
                          net=("net", "mean"),
                          hit=("net", lambda s: (s > 0).mean()),
                          pnl=("pnl_usd", "sum"))
                     .sort_values("pnl", ascending=False))
    total = per_pair.pnl.sum()
    print(f"  {'asset':<9s} {'pair':<28s} {'n':>3s} {'size':>10s} {'net':>9s} "
          f"{'hit':>6s} {'P&L $':>10s} {'share':>7s}")
    for (asset, pair), row in per_pair.iterrows():
        share = row.pnl / total if total else np.nan
        print(f"  {asset:<9s} {pair:<28s} {int(row.n):>3d} "
              f"${row.size_usd:>9,.0f} {row.net:>8.3%} {row.hit:>5.0%} "
              f"{row.pnl:>10,.0f} {share:>6.0%}")

    by_asset = maker.groupby("asset").pnl_usd.sum().sort_values(ascending=False)
    if total:
        print(f"\n  top asset {by_asset.iloc[0] / total:.0%} of maker P&L "
              f"({by_asset.index[0]})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-size", type=float, default=250_000)
    parser.add_argument("--hold-days", type=int, default=30)
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--step-days", type=int, default=7)
    parser.add_argument("--leverage", type=int, default=2)
    args = parser.parse_args()

    normalised, panel, cost, prices = load_inputs()
    funding = CumulativeByVenueAsset(normalised, "funding_rate")
    log_price = LogPriceLookup(prices)

    sized = deployable_size(cost, args.max_size)
    report_capacity(cost, sized, args.max_size)
    if sized.empty:
        print("\nNo pair can rest any tested size within top-of-book depth.")
        sys.exit(1)

    low, high = panel.ts_ms.min(), panel.ts_ms.max()
    split = low + (high - low) // 2
    print(f"\n  in-sample  : {pd.Timestamp(low, unit='ms', tz='UTC'):%Y-%m-%d} "
          f"-> {pd.Timestamp(split, unit='ms', tz='UTC'):%Y-%m-%d}  (ranking)")
    print(f"  out-sample : {pd.Timestamp(split, unit='ms', tz='UTC'):%Y-%m-%d} "
          f"-> {pd.Timestamp(high, unit='ms', tz='UTC'):%Y-%m-%d}  (trading)")

    picks = rank_in_sample(panel, split, sized, args.top)
    print(f"\nSelected {len(picks)} pair-series on in-sample mean spread:")
    for pick in picks.itertuples():
        print(f"  {pick.asset:<10s} {pick.venue_a}/{pick.venue_b:<14s} "
              f"IS mean {pick.mean_spread_is:+.4%}/day  "
              f"size ${pick.trade_size_usd:>9,.0f}  "
              f"touch ${pick.touch_notional:>11,.0f}")

    trades, skipped = simulate(picks, panel, split, funding, log_price,
                               args.hold_days, args.step_days)
    if trades.empty:
        print("\nNo trades generated — the out-of-sample window is shorter "
              f"than the {args.hold_days}-day hold.")
        sys.exit(1)

    trades.to_csv(f"{DATA_DIR}/backtest_trades.csv", index=False)

    if skipped:
        print("\nTrades rejected by the data-quality gates:")
        for reason, count in sorted(skipped.items(), key=lambda kv: -kv[1]):
            print(f"  {count:>5d}  {reason}")

    entry_dates = trades.entry.nunique()
    span_days = (pd.to_datetime(trades["exit"]).max()
                 - pd.to_datetime(trades.entry).min()).days
    independent = max(1, span_days // args.hold_days)
    print(f"\n  {len(trades) // 2} trades from {entry_dates} entry dates "
          f"over {span_days} days")
    print(f"  ~{independent} independent {args.hold_days}-day periods — "
          f"holds overlap, so")
    print("  treat any Sharpe or hit rate here as indicative at best.")
    if independent < 4:
        print("  !! Too few independent periods to draw a statistical conclusion.")

    summary = summarise(trades, args.leverage)
    summary.to_csv(f"{DATA_DIR}/backtest_summary.csv", index=False)
    print_results(trades, summary, args.hold_days, args.leverage)

    print(f"\nWrote {DATA_DIR}/backtest_trades.csv and "
          f"{DATA_DIR}/backtest_summary.csv")


if __name__ == "__main__":
    main()
