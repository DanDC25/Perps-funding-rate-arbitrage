"""
risk.py — margin, liquidation, P&L distribution, concentration and capital.

Usage:  python src/risk.py [--hold-days 30] [--max-leverage 2]
Input:  data/prices/*.csv, data/backtest_trades.csv, data/basis_risk.csv
Output: data/risk_metrics.csv, data/risk_liquidation.csv, data/outright_moves.csv
"""

import argparse
import os
import sys

import numpy as np
import pandas as pd

DATA_DIR = "data"
PRICE_DIR = f"{DATA_DIR}/prices"
TRADES = f"{DATA_DIR}/backtest_trades.csv"
BASIS = f"{DATA_DIR}/basis_risk.csv"

MAINTENANCE_MARGIN = 0.005
LEVERAGES = [1, 2, 3, 5, 10]
PERIODS_PER_YEAR = 365.25 / 30.0
MIN_BARS_MARGIN = 50


def simple_from_log(log_return):
    return np.exp(log_return) - 1.0


def assert_valid_simple_returns(values, label):
    floor_breaches = int((values <= -1.0).sum())
    if floor_breaches:
        raise AssertionError(
            f"{label}: {floor_breaches} return(s) at or below -100%. "
            "A price cannot fall further than to zero; check log/simple units."
        )


def load_prices():
    files = [f for f in sorted(os.listdir(PRICE_DIR)) if f.endswith(".csv")]
    if not files:
        print(f"No price files in {PRICE_DIR} — run src/fetch_prices.py first.")
        sys.exit(1)
    return pd.concat([pd.read_csv(os.path.join(PRICE_DIR, f)) for f in files],
                     ignore_index=True)


def outright_moves(prices, horizon_bars):
    records = []
    for (exchange, asset), group in prices.groupby(["exchange", "asset"]):
        group = group.sort_values("timestamp")
        log_price = np.log(group["close"].to_numpy())
        if len(log_price) <= horizon_bars + MIN_BARS_MARGIN:
            continue
        log_change = log_price[horizon_bars:] - log_price[:-horizon_bars]
        simple_change = simple_from_log(log_change)
        records.append({
            "exchange": exchange,
            "asset": asset,
            "n_windows": len(log_change),
            "outright_sd_log": log_change.std(),
            "outright_sd": simple_change.std(),
            "worst_down": simple_change.min(),
            "worst_up": simple_change.max(),
        })
    return pd.DataFrame(records)


def venue_coverage(moves):
    counts = moves.groupby("exchange").n_windows.median()
    if counts.empty:
        return counts, []
    reference = counts.max()
    thin = [v for v, n in counts.items() if n < 0.5 * reference]
    return counts, thin


def report_outright(moves, basis_sd, hold_days, thin_venues):
    print("=" * 78)
    print(f"1. OUTRIGHT MOVE OVER A {hold_days}-DAY HOLD (this is what liquidates a leg)")
    print("=" * 78)

    usable = moves[~moves.exchange.isin(thin_venues)] if thin_venues else moves

    print(f"  median sd, all venues     {moves.outright_sd.median():>9.1%}")
    if thin_venues:
        print(f"  median sd, excluding {', '.join(thin_venues):<8s} "
              f"{usable.outright_sd.median():>9.1%}")
    print(f"  worst single-asset fall   {moves.worst_down.min():>9.1%}")
    print(f"  worst single-asset rise   {moves.worst_up.max():>9.1%}")
    print(f"  5th pct of falls          {moves.worst_down.quantile(0.05):>9.1%}")
    print(f"\n  basis sd for comparison   {basis_sd:>9.3%}")
    print(f"  ratio outright : basis    {usable.outright_sd.median() / basis_sd:>9.0f}x")
    print("\n  The hedge removes directional P&L, not the margin requirement.")
    print("  Each venue margins the leg it holds, in isolation.")
    return usable


def liquidation_table(moves):
    rows = []
    print("\n" + "=" * 78)
    print("2. LIQUIDATION DISTANCE BY LEVERAGE")
    print("=" * 78)
    print(f"  (maintenance margin assumed {MAINTENANCE_MARGIN:.1%})")
    print(f"  {'leverage':>9s} {'margin/leg':>11s} {'liq. move':>10s} "
          f"{'assets that hit it':>20s}")

    for leverage in LEVERAGES:
        initial_margin = 1.0 / leverage
        distance = initial_margin - MAINTENANCE_MARGIN
        breached = (moves.worst_down.abs() >= distance).mean()
        rows.append({
            "leverage": leverage,
            "initial_margin": initial_margin,
            "liquidation_move": distance,
            "pct_assets_breached": breached,
        })
        print(f"  {leverage:>8d}x {initial_margin:>10.0%} {distance:>10.1%} "
              f"{breached:>19.0%}")

    print("\n  'assets that hit it' = share of assets whose worst observed")
    print("  30-day move in this sample would have liquidated that leg.")
    return pd.DataFrame(rows)


def safe_leverage(liquidation, tolerance=0.10):
    safe = liquidation[liquidation.pct_assets_breached <= tolerance]
    return int(safe.leverage.max()) if not safe.empty else 1


def report_pnl(trades):
    metrics = {}
    print("\n" + "=" * 78)
    print("3. STRATEGY P&L RISK")
    print("=" * 78)

    for model, group in trades.groupby("fee_model"):
        net = group.net
        equity = group.sort_values("entry").net.cumsum()
        drawdown = (equity - equity.cummax()).min()

        print(f"\n  {model}:")
        print(f"    mean / trade      {net.mean():>9.4%}")
        print(f"    sd / trade        {net.std():>9.4%}")
        print(f"    sd : mean         {net.std() / abs(net.mean()):>9.1f}x")
        print(f"    VaR 95            {net.quantile(0.05):>9.4%}")
        print(f"    VaR 99            {net.quantile(0.01):>9.4%}")
        print(f"    worst trade       {net.min():>9.4%}")
        print(f"    max drawdown      {drawdown:>9.4%}  (overlapping, indicative)")
        print(f"    hit rate          {(net > 0).mean():>9.0%}")

        metrics[f"{model}_mean"] = net.mean()
        metrics[f"{model}_sd"] = net.std()
        metrics[f"{model}_var95"] = net.quantile(0.05)
        metrics[f"{model}_maxdd"] = drawdown
    return metrics


def report_concentration(trades):
    print("\n" + "=" * 78)
    print("4. CONCENTRATION")
    print("=" * 78)

    maker = trades[trades.fee_model == "maker"]
    by_pair = maker.groupby(["asset", "pair"]).pnl_usd.sum().sort_values(ascending=False)
    by_asset = maker.groupby("asset").pnl_usd.sum().sort_values(ascending=False)
    total = by_pair.sum()

    print(f"  total P&L ${total:,.0f} across {len(by_pair)} pair-series")
    for (asset, pair), value in by_pair.items():
        share = value / total if total else np.nan
        print(f"    {asset:<8s} {pair:<28s} ${value:>10,.0f}  {share:>6.0%}")

    top_pair = by_pair.iloc[0] / total if total else np.nan
    top_asset = by_asset.iloc[0] / total if total else np.nan
    print(f"\n  top pair  {top_pair:>6.0%} of total P&L")
    print(f"  top asset {top_asset:>6.0%} of total P&L ({by_asset.index[0]})")
    print(f"  distinct assets traded: {maker.asset.nunique()}")

    return {"top_pair_share": top_pair, "top_asset_share": top_asset}


def report_capital(trades, liquidation, max_leverage):
    print("\n" + "=" * 78)
    print("5. CAPITAL AND RETURN ON CAPITAL")
    print("=" * 78)

    maker = trades[trades.fee_model == "maker"]
    notional = trades.notional.iloc[0]
    n_pairs = maker.groupby(["asset", "pair"]).ngroups
    mean_net = maker.net.mean()

    print(f"  {'leverage':>9s} {'capital/pair':>14s} {'book':>14s} "
          f"{'return/hold':>12s} {'annualised':>11s} {'liq breach':>11s}")

    breach = dict(zip(liquidation.leverage, liquidation.pct_assets_breached))
    for leverage in LEVERAGES:
        capital_per_pair = 2.0 * notional / leverage
        book = capital_per_pair * n_pairs
        per_hold = mean_net * notional / capital_per_pair
        marker = "" if leverage <= max_leverage else "  excluded"
        print(f"  {leverage:>8d}x ${capital_per_pair:>13,.0f} ${book:>13,.0f} "
              f"{per_hold:>11.3%} {per_hold * PERIODS_PER_YEAR:>10.2%} "
              f"{breach.get(leverage, np.nan):>10.0%}{marker}")

    capital_at_limit = 2.0 * notional / max_leverage
    return_at_limit = mean_net * notional / capital_at_limit

    print(f"\n  Deployable leverage is capped at {max_leverage}x by section 2.")
    print(f"  At that cap the strategy returns {return_at_limit:.3%} per hold, "
          f"{return_at_limit * PERIODS_PER_YEAR:.2%} annualised.")
    print("\n  Capital cannot be netted across venues. A profitable leg on one")
    print("  exchange cannot rescue a leg being liquidated on another, so each")
    print("  venue needs a standing idle buffer that earns nothing.")

    return {
        "max_leverage": max_leverage,
        "capital_per_pair": capital_at_limit,
        "return_per_hold": return_at_limit,
        "return_annualised": return_at_limit * PERIODS_PER_YEAR,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hold-days", type=int, default=30)
    parser.add_argument("--max-leverage", type=int, default=None)
    args = parser.parse_args()

    for path in (TRADES, BASIS):
        if not os.path.exists(path):
            print(f"Missing {path} — run the earlier steps first.")
            sys.exit(1)

    prices = load_prices()
    trades = pd.read_csv(TRADES)
    basis = pd.read_csv(BASIS)
    horizon_bars = args.hold_days * 24

    moves = outright_moves(prices, horizon_bars)
    if moves.empty:
        print("No asset has enough price history for this horizon.")
        sys.exit(1)

    assert_valid_simple_returns(moves.worst_down, "outright_moves.worst_down")
    moves.to_csv(f"{DATA_DIR}/outright_moves.csv", index=False)

    counts, thin_venues = venue_coverage(moves)
    if thin_venues:
        print("WARNING: uneven price history across venues")
        for venue, n in counts.items():
            flag = "  <-- thin" if venue in thin_venues else ""
            print(f"  {venue:<14s} {n:>7,.0f} windows{flag}")
        print("  Thin venues are excluded from the median volatility figure.\n")

    horizon_match = basis.horizon_h == horizon_bars
    basis_sd = (basis[horizon_match].basis_std.median() if horizon_match.any()
                else basis.basis_std.median())

    usable = report_outright(moves, basis_sd, args.hold_days, thin_venues)
    liquidation = liquidation_table(moves)

    max_leverage = args.max_leverage or safe_leverage(liquidation)

    metrics = {
        "outright_sd_median": moves.outright_sd.median(),
        "outright_sd_median_usable": usable.outright_sd.median(),
        "worst_down": moves.worst_down.min(),
        "basis_sd": basis_sd,
        "outright_basis_ratio": usable.outright_sd.median() / basis_sd,
        "thin_venues": ";".join(thin_venues),
    }
    metrics.update(report_pnl(trades))
    metrics.update(report_concentration(trades))
    metrics.update(report_capital(trades, liquidation, max_leverage))

    pd.DataFrame([metrics]).to_csv(f"{DATA_DIR}/risk_metrics.csv", index=False)
    liquidation.to_csv(f"{DATA_DIR}/risk_liquidation.csv", index=False)
    print(f"\nWrote {DATA_DIR}/risk_metrics.csv, risk_liquidation.csv, "
          f"outright_moves.csv")


if __name__ == "__main__":
    main()
