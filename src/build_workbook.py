"""
build_workbook.py — the submission workbook.

Usage:  python src/build_workbook.py
Output: output/Caerus_Week2_Analysis.xlsx
"""

import os

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

DATA = "data"
OUT = "output/Caerus_Week2_Analysis.xlsx"

FONT = "Arial"
HDR_FILL = PatternFill("solid", fgColor="1E3A5F")
HDR_FONT = Font(name=FONT, bold=True, color="FFFFFF", size=10)
TITLE_FONT = Font(name=FONT, bold=True, size=13, color="1E3A5F")
SUB_FONT = Font(name=FONT, italic=True, size=9, color="475569")
BODY = Font(name=FONT, size=10)
BLUE_IN = Font(name=FONT, size=10, color="0000FF")
NOTE_FILL = PatternFill("solid", fgColor="FFF7CC")
THIN = Side(style="thin", color="D0D7DE")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

PCT4 = '0.0000%'
PCT2 = '0.00%'
PCT1 = '0.0%'
USD = '$#,##0;($#,##0);-'
NUM2 = '#,##0.00'


def sheet(wb, name, title, subtitle):
    ws = wb.create_sheet(name)
    ws["A1"] = title
    ws["A1"].font = TITLE_FONT
    ws["A2"] = subtitle
    ws["A2"].font = SUB_FONT
    ws.freeze_panes = "A5"
    return ws


def table(ws, df, start_row, fmts=None, widths=None):
    fmts = fmts or {}
    for j, col in enumerate(df.columns, start=1):
        c = ws.cell(row=start_row, column=j, value=str(col))
        c.font, c.fill, c.border = HDR_FONT, HDR_FILL, BOX
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    for i, (_, row) in enumerate(df.iterrows(), start=start_row + 1):
        for j, col in enumerate(df.columns, start=1):
            v = row[col]
            if isinstance(v, (np.integer,)):
                v = int(v)
            elif isinstance(v, (np.floating,)):
                v = None if pd.isna(v) else float(v)
            c = ws.cell(row=i, column=j, value=v)
            c.font, c.border = BODY, BOX
            if col in fmts:
                c.number_format = fmts[col]
    for j, col in enumerate(df.columns, start=1):
        w = (widths or {}).get(col, max(11, min(26, len(str(col)) + 4)))
        ws.column_dimensions[get_column_letter(j)].width = w
    return start_row + len(df) + 1


def note(ws, row, text):
    c = ws.cell(row=row, column=1, value=text)
    c.font = Font(name=FONT, size=9, italic=True, color="475569")
    c.fill = NOTE_FILL
    return row + 1


def main():
    os.makedirs("output", exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)

    norm = pd.read_csv(f"{DATA}/funding_normalised.csv")
    uni = pd.read_csv(f"{DATA}/universe.csv")
    sel = pd.read_csv(f"{DATA}/selected.csv")
    spr = pd.read_csv(f"{DATA}/spread_summary.csv")
    dep = pd.read_csv(f"{DATA}/depth_snapshots.csv")
    cost = pd.read_csv(f"{DATA}/liquidity_cost.csv")
    edge = pd.read_csv(f"{DATA}/edge_by_size.csv")
    tr = pd.read_csv(f"{DATA}/backtest_trades.csv")
    bsum = pd.read_csv(f"{DATA}/backtest_summary.csv")
    br = pd.read_csv(f"{DATA}/basis_risk.csv")
    liq = pd.read_csv(f"{DATA}/risk_liquidation.csv")
    outr = pd.read_csv(f"{DATA}/outright_moves.csv")

    ws = sheet(wb, "Overview", "Cross-Exchange Funding Rate Arbitrage",
               "Caerus Week 2 — data, method and assumptions")
    r = 4
    rows = [
        ("Venues", "Binance USD-M, Bybit, OKX, Hyperliquid"),
        ("Universe", f"{sel.asset.nunique()} perpetuals listed on all four venues"),
        ("Venue pairs", f"{spr.groupby(['venue_a','venue_b']).ngroups} pairs "
                        f"x assets = {len(spr)} spread series"),
        ("Funding history", f"{len(norm):,} settlements, "
                            f"{pd.to_datetime(norm.timestamp, unit='ms').min():%Y-%m-%d} "
                            f"to {pd.to_datetime(norm.timestamp, unit='ms').max():%Y-%m-%d}"),
        ("Price history", "hourly closes per venue, same window"),
        ("Depth", "live order-book snapshots (depth is not archived)"),
        ("", ""),
        ("KEY ASSUMPTIONS", ""),
        ("Maintenance margin", "0.5% — representative; varies by venue and tier"),
        ("Fee tier", "VIP 0 / base tier maker and taker, from venue metadata"),
        ("Maker fills", "assumed to fill; feasibility capped at top-of-book notional"),
        ("Depth snapshot", "calm-market capture — OPTIMISTIC vs stressed conditions"),
        ("Slippage", "walks the measured book; pairs needing extrapolation excluded"),
        ("Backtest split", "rank on first half, trade second half only"),
        ("Independent periods", "~2-3 non-overlapping 30-day windows — very low power"),
    ]
    for k, v in rows:
        ws.cell(row=r, column=1, value=k).font = Font(name=FONT, bold=bool(k and not v), size=10)
        c = ws.cell(row=r, column=2, value=v)
        c.font = BLUE_IN if k in ("Maintenance margin", "Fee tier") else BODY
        c.alignment = Alignment(wrap_text=True)
        r += 1
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 78

    ws = sheet(wb, "Raw Funding Rates",
               "Tab 1 — Raw funding rates by exchange",
               "Per asset and venue. Full 248k-row series in "
               "data/funding_normalised.csv")
    g = (norm.groupby(["asset", "exchange"])
             .agg(n_settlements=("funding_rate", "size"),
                  modal_interval_h=("interval_h", lambda s: s.mode().iloc[0]),
                  raw_median=("funding_rate", "median"),
                  raw_min=("funding_rate", "min"),
                  raw_max=("funding_rate", "max"),
                  per_day_mean=("rate_per_day", "mean"),
                  per_day_median=("rate_per_day", "median"),
                  apr_median=("apr", "median"),
                  pct_pinned=("is_pinned", "mean"))
             .reset_index().sort_values(["asset", "exchange"]))
    r = table(ws, g, 4,
              fmts={"raw_median": PCT4, "raw_min": PCT4, "raw_max": PCT4,
                    "per_day_mean": PCT4, "per_day_median": PCT4,
                    "apr_median": PCT2, "pct_pinned": PCT1})
    note(ws, r + 1,
         "A raw rate is quoted PER SETTLEMENT INTERVAL and is not comparable "
         "across venues. per_day = raw x (24 / interval_h). 'pinned' = rate sits "
         "exactly on the interest-rate anchor (0.01% per 8h, scaled to interval).")

    ws = sheet(wb, "Trading Fee Comparison",
               "Tab 2 — Trading fee comparison",
               "Base-tier fees from venue metadata; half-spread from live books")
    fees = (uni.groupby("exchange")[["maker_fee", "taker_fee"]].median()
               .reset_index())
    hs = dep.groupby("exchange").half_spread_bps.median().reset_index()
    fees = fees.merge(hs, on="exchange", how="left")
    fees.columns = ["Exchange", "Maker fee", "Taker fee", "Median half-spread (bps)"]
    r = table(ws, fees, 4, fmts={"Maker fee": PCT4, "Taker fee": PCT4,
                                 "Median half-spread (bps)": NUM2})

    r += 1
    ws.cell(row=r, column=1, value="Round-trip cost by venue pair "
                                   "(4 crossings: 2 legs in, 2 legs out)").font = \
        Font(name=FONT, bold=True, size=10)
    r += 1
    base = r
    pairs = spr[["venue_a", "venue_b"]].drop_duplicates().reset_index(drop=True)
    hdrs = ["Venue A", "Venue B", "Taker round-trip", "Maker round-trip",
            "Break-even daily spread, 3d hold", "Break-even daily spread, 30d hold"]
    for j, h in enumerate(hdrs, start=1):
        c = ws.cell(row=base, column=j, value=h)
        c.font, c.fill, c.border = HDR_FONT, HDR_FILL, BOX
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    fee_row = {e: i + 5 for i, e in enumerate(fees["Exchange"])}
    for i, p in pairs.iterrows():
        rr = base + 1 + i
        a, b = p.venue_a, p.venue_b
        ws.cell(row=rr, column=1, value=a).font = BODY
        ws.cell(row=rr, column=2, value=b).font = BODY
        ws.cell(row=rr, column=3,
                value=f"=2*(C{fee_row[a]}+C{fee_row[b]})").number_format = PCT4
        ws.cell(row=rr, column=4,
                value=f"=2*(B{fee_row[a]}+B{fee_row[b]})").number_format = PCT4
        ws.cell(row=rr, column=5, value=f"=C{rr}/3").number_format = PCT4
        ws.cell(row=rr, column=6, value=f"=C{rr}/30").number_format = PCT4
        for j in range(1, 7):
            ws.cell(row=rr, column=j).border = BOX
            if j > 2:
                ws.cell(row=rr, column=j).font = BODY
    for j, w in enumerate([16, 16, 17, 17, 20, 20], start=1):
        ws.column_dimensions[get_column_letter(j)].width = w
    note(ws, base + len(pairs) + 2,
         "Break-even = round-trip cost / holding days. The funding spread must "
         "exceed this EVERY day of the hold merely to cover costs.")

    ws = sheet(wb, "Liquidity Analysis",
               "Tab 3 — Liquidity analysis",
               "Live order-book depth. Capacity of a cross-venue trade is set by "
               "the THINNER leg, never the sum.")
    d = (dep.groupby(["asset", "exchange"])
            .agg(half_spread_bps=("half_spread_bps", "median"),
                 notional_10bps=("ask_notional_10bps", "median"),
                 notional_25bps=("ask_notional_25bps", "median"),
                 notional_50bps=("ask_notional_50bps", "median"))
            .reset_index())
    vol = sel[["asset", "exchange", "quote_volume_24h"]]
    d = d.merge(vol, on=["asset", "exchange"], how="left").sort_values(
        ["asset", "exchange"])
    r = table(ws, d, 4, fmts={"half_spread_bps": NUM2, "notional_10bps": USD,
                              "notional_25bps": USD, "notional_50bps": USD,
                              "quote_volume_24h": USD})
    r += 1
    ws.cell(row=r, column=1, value="Slippage by trade size (median across "
                                   "all pair-series)").font = Font(name=FONT, bold=True, size=10)
    sz = (edge.groupby("trade_size_usd")
              .agg(median_slippage=("slippage_all_legs", "median"),
                   net_taker=("net_taker", "median"),
                   series_profitable_taker=("net_taker", lambda s: (s > 0).sum()),
                   series_total=("net_taker", "size"),
                   maker_feasible=("maker_feasible", "sum"))
              .reset_index())
    table(ws, sz, r + 1, fmts={"trade_size_usd": USD, "median_slippage": PCT4,
                               "net_taker": PCT4})

    ws = sheet(wb, "Spread Calculations",
               "Tab 4 — Cross-venue funding spread statistics",
               "spread = rate_per_day[A] - rate_per_day[B], hourly grid, "
               "no-lookahead forward fill")
    s = spr[["asset", "pair", "n_hours", "days", "spread_mean", "spread_median",
             "spread_std", "abs_spread_mean", "abs_spread_p99", "abs_spread_max",
             "pct_both_pinned", "breakeven_daily_taker", "pct_above_be_taker",
             "pct_above_be_maker", "autocorr_1h", "autocorr_24h"]].copy()
    s = s.sort_values("abs_spread_mean", ascending=False)
    r = table(ws, s, 4,
              fmts={"spread_mean": PCT4, "spread_median": PCT4,
                    "spread_std": PCT4, "abs_spread_mean": PCT4,
                    "abs_spread_p99": PCT4, "abs_spread_max": PCT4,
                    "pct_both_pinned": PCT1, "breakeven_daily_taker": PCT4,
                    "pct_above_be_taker": PCT1, "pct_above_be_maker": PCT1,
                    "autocorr_1h": NUM2, "autocorr_24h": NUM2, "days": NUM2})
    note(ws, r + 1,
         "'both pinned' = both venues sat exactly on the interest-rate anchor, "
         "so the spread was EXACTLY zero and structurally untradeable. "
         "autocorr_1h is inflated by the forward fill; autocorr_24h is the "
         "honest persistence measure.")

    ws = sheet(wb, "Backtest Results",
               "Tab 5 — Out-of-sample backtest",
               "Ranked on first half of sample, traded on second half only. "
               "30-day holds, rolling weekly entries.")
    r = table(ws, bsum, 4,
              fmts={"mean_funding": PCT4, "mean_basis": PCT4, "mean_cost": PCT4,
                    "mean_net": PCT4, "hit_rate": PCT1, "total_pnl_usd": USD,
                    "std_net": PCT4, "sharpe_per_trade": NUM2,
                    "return_on_margin": PCT2})
    r = note(ws, r + 1,
             "WARNING: 9 entry dates over 86 days with a 30-day hold is roughly "
             "2-3 INDEPENDENT periods. Hit rate and Sharpe are indicative only.")
    r += 1
    t = tr[["asset", "pair", "fee_model", "entry", "exit", "side",
            "funding", "basis", "cost", "net", "notional", "pnl_usd"]]
    table(ws, t.sort_values(["fee_model", "entry"]), r + 1,
          fmts={"funding": PCT4, "basis": PCT4, "cost": PCT4, "net": PCT4,
                "notional": USD, "pnl_usd": USD},
          widths={"entry": 22, "exit": 22, "pair": 26, "side": 16})

    ws = sheet(wb, "P&L Analysis",
               "Tab 6 — P&L attribution",
               "net = funding + basis - cost")
    r = 4
    ws.cell(row=r, column=1, value="Attribution per trade (% of notional)").font = \
        Font(name=FONT, bold=True, size=10)
    r += 1
    hdr = ["Fee model", "Funding", "Basis", "Cost", "Net (formula)"]
    for j, h in enumerate(hdr, start=1):
        c = ws.cell(row=r, column=j, value=h)
        c.font, c.fill, c.border = HDR_FONT, HDR_FILL, BOX
    for i, (model, gg) in enumerate(tr.groupby("fee_model")):
        rr = r + 1 + i
        ws.cell(row=rr, column=1, value=model).font = BODY
        for j, v in enumerate([gg.funding.mean(), gg.basis.mean(),
                               -gg.cost.mean()], start=2):
            c = ws.cell(row=rr, column=j, value=float(v))
            c.number_format, c.font, c.border = PCT4, BODY, BOX
        c = ws.cell(row=rr, column=5, value=f"=SUM(B{rr}:D{rr})")
        c.number_format, c.font, c.border = PCT4, Font(name=FONT, bold=True, size=10), BOX
    r += 4

    per = (tr.groupby(["fee_model", "asset", "pair"])
             .agg(trades=("net", "size"), funding=("funding", "mean"),
                  basis=("basis", "mean"), cost=("cost", "mean"),
                  net=("net", "mean"), hit_rate=("net", lambda s: (s > 0).mean()),
                  total_pnl=("pnl_usd", "sum"))
             .reset_index().sort_values(["fee_model", "net"], ascending=[True, False]))
    ws.cell(row=r, column=1, value="By pair-series").font = Font(name=FONT, bold=True, size=10)
    r = table(ws, per, r + 1,
              fmts={"funding": PCT4, "basis": PCT4, "cost": PCT4, "net": PCT4,
                    "hit_rate": PCT1, "total_pnl": USD}, widths={"pair": 26})
    note(ws, r + 1,
         "Concentration: the top pair contributes 43% of total maker P&L across "
         "only 3 distinct assets. This is not a diversified result.")

    ws = sheet(wb, "Risk Metrics",
               "Tab 7 — Risk metrics and capital requirements",
               "The hedge removes directional P&L. It does not remove the margin "
               "requirement on each leg.")
    r = 4
    bsd = br[br.horizon_h == 720].basis_std.median()
    osd = outr.outright_sd.median()
    head = pd.DataFrame([
        {"Metric": "Basis sigma, 30-day hold", "Value": bsd,
         "Note": "risk of the hedged pair"},
        {"Metric": "Outright sigma, 30-day hold", "Value": osd,
         "Note": "risk that sets the margin on EACH leg"},
        {"Metric": "Ratio outright : basis", "Value": osd / bsd,
         "Note": "the hedge does not reduce margin"},
        {"Metric": "Worst single-asset 30-day fall", "Value": outr.worst_down.min(),
         "Note": "observed in sample"},
    ])
    for j, h in enumerate(["Metric", "Value", "Note"], start=1):
        c = ws.cell(row=r, column=j, value=h)
        c.font, c.fill, c.border = HDR_FONT, HDR_FILL, BOX
    for i, row in head.iterrows():
        rr = r + 1 + i
        ws.cell(row=rr, column=1, value=row["Metric"]).font = BODY
        c = ws.cell(row=rr, column=2, value=float(row["Value"]))
        c.number_format = NUM2 if "Ratio" in row["Metric"] else PCT2
        c.font = BODY
        ws.cell(row=rr, column=3, value=row["Note"]).font = BODY
        for j in range(1, 4):
            ws.cell(row=rr, column=j).border = BOX
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 42
    r += len(head) + 2

    ws.cell(row=r, column=1, value="Liquidation distance by leverage").font = \
        Font(name=FONT, bold=True, size=10)
    liq2 = liq.rename(columns={"leverage": "Leverage (x)",
                               "initial_margin": "Initial margin / leg",
                               "liquidation_move": "Adverse move to liquidation",
                               "pct_assets_breached": "Assets breaching in sample"})
    r = table(ws, liq2, r + 1,
              fmts={"Initial margin / leg": PCT1,
                    "Adverse move to liquidation": PCT1,
                    "Assets breaching in sample": PCT1},
              widths={"Adverse move to liquidation": 22,
                      "Assets breaching in sample": 22})
    r += 1

    ws.cell(row=r, column=1, value="Strategy P&L risk").font = \
        Font(name=FONT, bold=True, size=10)
    risk_rows = []
    for model, gg in tr.groupby("fee_model"):
        eq = gg.sort_values("entry").net.cumsum()
        risk_rows.append({
            "Fee model": model, "Mean": gg.net.mean(), "Std dev": gg.net.std(),
            "VaR 95": gg.net.quantile(0.05), "VaR 99": gg.net.quantile(0.01),
            "Worst trade": gg.net.min(),
            "Max drawdown": float((eq - eq.cummax()).min()),
            "Hit rate": (gg.net > 0).mean()})
    r = table(ws, pd.DataFrame(risk_rows), r + 1,
              fmts={k: PCT4 for k in ("Mean", "Std dev", "VaR 95", "VaR 99",
                                      "Worst trade", "Max drawdown")}
              | {"Hit rate": PCT1})
    note(ws, r + 1,
         "Capital is split across 4 venues and cannot be netted. A profitable "
         "long leg on one exchange cannot meet a margin call on another. "
         "Additional risks not quantified here: USDT/USDC depeg on mixed-quote "
         "pairs, venue withdrawal halts, funding-formula changes, and depth "
         "measured in calm markets rather than stressed ones.")

    wb.save(OUT)
    print(f"Wrote {OUT} with {len(wb.sheetnames)} tabs: "
          f"{', '.join(wb.sheetnames)}")


if __name__ == "__main__":
    main()
