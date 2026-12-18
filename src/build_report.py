"""
build_report.py — the executive report PDF.

Usage:  python src/build_report.py
Output: output/Caerus_Week2_Report.pdf
"""

import os

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether,
                                PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

DATA, FIG = "data", "output/figures"
OUT = "output/Caerus_Week2_Report.pdf"

NAVY = colors.HexColor("#1E3A5F")
BLUE = colors.HexColor("#2563EB")
RED = colors.HexColor("#DC2626")
GREEN = colors.HexColor("#059669")
SLATE = colors.HexColor("#475569")
LIGHT = colors.HexColor("#F1F5F9")
LINE = colors.HexColor("#CBD5E1")

ss = getSampleStyleSheet()
S = {
    "title": ParagraphStyle("t", parent=ss["Title"], fontName="Helvetica-Bold",
                            fontSize=19, textColor=NAVY, spaceAfter=2,
                            alignment=0, leading=23),
    "sub": ParagraphStyle("s", fontName="Helvetica", fontSize=10.5,
                          textColor=SLATE, spaceAfter=13, leading=14),
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=13,
                         textColor=NAVY, spaceBefore=13, spaceAfter=6),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5,
                         textColor=BLUE, spaceBefore=9, spaceAfter=4),
    "b": ParagraphStyle("b", fontName="Helvetica", fontSize=9.4, leading=13.4,
                        alignment=TA_JUSTIFY, spaceAfter=6,
                        textColor=colors.HexColor("#1E293B")),
    "cap": ParagraphStyle("c", fontName="Helvetica-Oblique", fontSize=8,
                          textColor=SLATE, spaceBefore=2, spaceAfter=9),
    "kicker": ParagraphStyle("k", fontName="Helvetica-Bold", fontSize=9.6,
                             textColor=NAVY, leading=13.4, spaceAfter=6),
}


CELL = ParagraphStyle("cell", fontName="Helvetica", fontSize=8.1, leading=10.4,
                      textColor=colors.HexColor("#1E293B"))
CELLH = ParagraphStyle("cellh", fontName="Helvetica-Bold", fontSize=8.3,
                       leading=10.4, textColor=colors.white)


def wrap(rows):
    """Wrap every cell in a Paragraph so text flows instead of overflowing."""
    out = [[Paragraph(str(c), CELLH) for c in rows[0]]]
    out += [[Paragraph(str(c), CELL) for c in r] for r in rows[1:]]
    return out

def P(t, s="b"):
    return Paragraph(t, S[s])


def tbl(rows, widths, align=None, hi=None):
    t = Table(rows, colWidths=widths, hAlign="LEFT")
    st = [
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.3),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 8.3),
        ("TEXTCOLOR", (0, 1), (-1, -1), colors.HexColor("#1E293B")),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
    ]
    if align:
        for c in align:
            st.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    for r, c, col in (hi or []):
        st.append(("TEXTCOLOR", (c, r), (c, r), col))
        st.append(("FONT", (c, r), (c, r), "Helvetica-Bold", 8.3))
    t.setStyle(TableStyle(st))
    return t


def callout(text, col=NAVY):
    t = Table([[Paragraph(text, S["kicker"])]], colWidths=[168 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("LINEBEFORE", (0, 0), (0, -1), 2.6, col),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.5)
    canvas.line(21 * mm, 15 * mm, 189 * mm, 15 * mm)
    canvas.setFont("Helvetica", 7.4)
    canvas.setFillColor(SLATE)
    canvas.drawString(21 * mm, 10.5 * mm,
                      "Caerus Week 2 — Cross-Exchange Funding Rate Arbitrage")
    canvas.drawRightString(189 * mm, 10.5 * mm, f"{doc.page}")
    canvas.restoreState()


def main():
    os.makedirs("output", exist_ok=True)
    tr = pd.read_csv(f"{DATA}/backtest_trades.csv")
    spr = pd.read_csv(f"{DATA}/spread_summary.csv")
    br = pd.read_csv(f"{DATA}/basis_risk.csv")
    outr = pd.read_csv(f"{DATA}/outright_moves.csv")
    edge = pd.read_csv(f"{DATA}/edge_by_size.csv")
    liq = pd.read_csv(f"{DATA}/risk_liquidation.csv")
    sel = pd.read_csv(f"{DATA}/selected.csv")

    mk = tr[tr.fee_model == "maker"]
    tk = tr[tr.fee_model == "taker"]
    bsd = br[br.horizon_h == 720].basis_std.median()
    osd = outr.outright_sd.median()

    doc = BaseDocTemplate(OUT, pagesize=A4, topMargin=17 * mm,
                          bottomMargin=20 * mm, leftMargin=21 * mm,
                          rightMargin=21 * mm, title="Caerus Week 2",
                          author="Daniel")
    doc.addPageTemplates([PageTemplate(
        id="n", frames=[Frame(21 * mm, 20 * mm, 168 * mm, 260 * mm, id="f")],
        onPage=footer)])
    st = []

    st.append(P("Cross-Exchange Funding Rate Arbitrage", "title"))
    st.append(P("Four venues · 41 perpetuals · 240 spread series · 180 days"
                " &nbsp;|&nbsp; Caerus Week 2", "sub"))

    st.append(callout(
        "At taker fees the strategy does not exist — execution costs consume "
        "<b>119%</b> of gross funding revenue. At maker fees it is marginally "
        "positive (<b>+0.28%</b> per 30-day trade, <b>71%</b> hit rate), but only "
        "at small size and on a sample with roughly two to three independent "
        "periods. The machinery is sound; the evidence does not support "
        "deployment.", RED))
    st.append(Spacer(1, 9))

    st.append(P("1. Strategy overview", "h1"))
    st.append(P(
        "A perpetual future has no expiry, so nothing forces convergence to spot. "
        "Instead the exchange makes longs and shorts pay each other: when the perp "
        "trades above the index, funding is positive and longs pay shorts. Because "
        "each venue has its own order book, user base and formula — and because "
        "margin cannot move freely between venues — the same instrument can carry "
        "materially different funding on different exchanges."))
    st.append(P(
        "The trade shorts the perp where funding is high and buys it where funding "
        "is low, collecting the difference while holding roughly zero net delta. "
        "<b>This is a carry trade, not an arbitrage.</b> Nothing is locked at entry: "
        "the next funding rate is unknown, the two legs are separate instruments "
        "whose prices can diverge, and the two margin accounts cannot rescue each "
        "other."))
    st.append(P(
        "Universe: Binance USD-M, Bybit, OKX and Hyperliquid. Requiring an asset "
        "on all four venues serves two purposes — six tradeable pairs per name, "
        "and an automatic filter. The three CEXes list tokenised equity and "
        "commodity perps (NVDA, XAU, SNDK, SOXL); their funding prices an expected "
        "gap in a market closed nights and weekends, a different process entirely. "
        "Hyperliquid lists none of them, so the intersection removes the class for "
        "free. Applying a $1m minimum 24-hour volume on the thinnest leg leaves "
        f"<b>{sel.asset.nunique()} assets</b>."))

    st.append(P("2. Analysis results", "h1"))
    st.append(P("2.1 &nbsp;Normalisation changes the answer", "h2"))
    st.append(P(
        "A funding rate is quoted <i>per settlement interval</i>. Binance quotes "
        "0.01% per 8h; Hyperliquid quotes 0.00125% per hour — identical economics, "
        "written two ways. The interval is a property of the <b>asset</b>, not the "
        "venue: 22 of the 41 Binance names fund 8-hourly and 19 fund 4-hourly, and "
        "all three CEXes now shorten intervals during volatility, precisely when "
        "spreads are widest. Converting to % per day changes the venue ranking on "
        "<b>36 of 39</b> assets. On raw numbers Hyperliquid looks cheapest on 29 "
        "assets; normalised, it is the dearest on 24."))
    st.append(Image(f"{FIG}/fig1_normalisation.png", width=163 * mm,
                    height=66 * mm))
    st.append(P("Figure 1 — Median funding by venue. Building a monitor on raw "
                "rates would signal the inverse of the correct trade.", "cap"))

    st.append(P("2.2 &nbsp;A third of the sample is structurally untradeable", "h2"))
    st.append(P(
        "The funding formula contains an inner clamp: when the perp is not "
        "meaningfully detached from spot, the rate collapses to the interest-rate "
        "component — 0.01% per 8h, which is 0.005% per 4h and 0.00125% per hour. "
        "Between <b>33% and 57%</b> of observations per venue sit exactly on that "
        "anchor. When both legs are pinned the spread is <i>exactly zero</i>: not "
        "merely unprofitable but structurally untradeable. Median dead time across "
        f"the 240 pair-series is <b>{spr.pct_both_pinned.median():.0%}</b>."))

    st.append(P("2.3 &nbsp;Spreads decay far faster than costs amortise", "h2"))
    st.append(P(
        "Fitting an AR(1) to each spread series gives a median half-life of "
        "<b>3.3 hours</b> — and every one of the 240 series is under 24 hours. "
        "Break-even at taker fees requires roughly <b>2.7 days</b> of holding. A "
        "spread wide enough to trade is half gone before the position has recovered "
        "a tenth of its cost. Trading the spikes is therefore not viable at any fee "
        "tier."))
    st.append(P(
        "What survives the decay is the <i>persistent</i> component. Splitting the "
        "sample in half and correlating each pair's mean spread across halves gives "
        "a Pearson correlation of <b>+0.60</b> and sign agreement of <b>74%</b>. "
        "The bias is real, so the correct use of the signal is <b>selection, not "
        "timing</b>: rank pairs by persistent spread, enter, and hold."))

    st.append(P("2.4 &nbsp;Basis risk does not compound", "h2"))
    st.append(P(
        "The obvious objection to long holds is that price divergence between the "
        "legs should accumulate as the square root of time. It does not. Measured "
        "across all pairs, σ(30 days) / σ(1 day) is <b>1.05</b>, against 5.48 for a "
        "random walk — flat, in 229 of 230 series. Both legs are the same asset, "
        "and cross-venue arbitrage pins them together. Funding accrues linearly, "
        "fees are fixed per round trip, and basis risk is bounded: an unusually "
        "favourable combination for a buy-and-hold harvest."))
    st.append(Image(f"{FIG}/fig2_basis.png", width=104 * mm, height=66 * mm))
    st.append(P("Figure 2 — Median basis σ by holding period against the "
                "random-walk prediction.", "cap"))

    st.append(P("2.5 &nbsp;Liquidity is the binding constraint", "h2"))
    st.append(P(
        "Every result above is a fee calculation. Adding measured order-book depth "
        "changes the picture completely. Walking the book on all four legs, median "
        "round-trip slippage rises from 0.20% at $10k to <b>2.14% at $100k</b> and "
        "21% at $1m — against 30-day funding of 0.31%. The number of pair-series "
        f"that remain profitable on taker fees falls from "
        f"{(edge[edge.trade_size_usd==10000].net_taker>0).sum()} of 119 at $10k to "
        f"{(edge[edge.trade_size_usd==1000000].net_taker>0).sum()} at $1m."))
    st.append(Image(f"{FIG}/fig3_size.png", width=104 * mm, height=66 * mm))
    st.append(P("Figure 3 — Slippage crosses the entire funding edge between "
                "$10k and $50k per leg.", "cap"))

    st.append(P("2.6 &nbsp;The names that signal are the names that cannot fill", "h2"))
    st.append(P(
        "<b>BTC and ETH never generate an entry signal.</b> Their cross-venue "
        "spreads are too tight to clear break-even, so the deepest, most tradeable "
        "instruments in the universe are structurally excluded. The names that do "
        "signal are mid-tier: at $100k, 2Z shows 13.7% slippage with the book "
        "exhausted, TRUMP roughly 1%. A small set does scale — AITO and PEPE on "
        "Binance/Hyperliquid absorb $1m at under 11bp — but four of 119 series is "
        "a capacity ceiling, not a strategy."))

    st.append(P("3. Backtest performance", "h1"))
    st.append(P(
        "Pairs are ranked on the <b>first half</b> of the sample and traded only in "
        "the <b>second half</b>; direction is fixed by the in-sample sign. Funding "
        "is the sum of raw per-interval rates for settlements that actually landed "
        "inside the window — realised cash, not an extrapolation. Slippage comes "
        "from the measured book at the traded size, and pairs requiring book "
        "extrapolation are excluded outright."))

    st.append(tbl([
        ["Fee model", "Trades", "Funding", "Basis", "Cost", "Net", "Hit rate",
         "Total P&L"],
        ["Maker", f"{len(mk)}", f"{mk.funding.mean():+.3%}",
         f"{mk.basis.mean():+.3%}", f"{mk.cost.mean():.3%}",
         f"{mk.net.mean():+.3%}", f"{(mk.net>0).mean():.0%}",
         f"${mk.pnl_usd.sum():,.0f}"],
        ["Taker", f"{len(tk)}", f"{tk.funding.mean():+.3%}",
         f"{tk.basis.mean():+.3%}", f"{tk.cost.mean():.3%}",
         f"{tk.net.mean():+.3%}", f"{(tk.net>0).mean():.0%}",
         f"-${abs(tk.pnl_usd.sum()):,.0f}"],
    ], [24 * mm, 15 * mm, 20 * mm, 18 * mm, 18 * mm, 20 * mm, 18 * mm, 22 * mm],
        align=[1, 2, 3, 4, 5, 6, 7],
        hi=[(1, 5, GREEN), (2, 5, RED), (1, 7, GREEN), (2, 7, RED)]))
    st.append(Spacer(1, 4))
    st.append(P("Table 1 — Out-of-sample, 30-day holds, $250k per leg, top 10 "
                "pairs ranked in-sample.", "cap"))

    st.append(Image(f"{FIG}/fig4_attribution.png", width=163 * mm, height=66 * mm))
    st.append(P("Figure 4 — P&amp;L attribution. Funding is roughly ten times the "
                "basis term; costs decide the outcome.", "cap"))

    st.append(callout(
        "<b>An earlier version of this backtest reported +7.18% per trade.</b> It "
        "was wrong. A price lookup returned the last bar at or before the "
        "timestamp even when that bar was weeks stale, freezing one leg while the "
        "other moved and fabricating AITO basis of +47% — against a measured basis "
        "σ of 0.085%. Prices older than six hours are now treated as missing, and "
        "any trade showing |basis| above 5% is rejected as a data fault. Five of "
        "ten selected pairs were removed by those gates.", RED))

    st.append(P("3.1 &nbsp;How much of this is signal", "h1"))
    st.append(P(
        f"Nine entry dates over 86 days with a 30-day hold is approximately "
        f"<b>two to three independent periods</b>. Maker P&amp;L of "
        f"${mk.pnl_usd.sum():,.0f} concentrates <b>43%</b> in a single pair across "
        f"only three distinct assets. A per-trade Sharpe of "
        f"{mk.net.mean()/mk.net.std():.2f} computed on that base is a description "
        "of the sample, not an estimate of the strategy. Taker P&amp;L is "
        f"${tk.pnl_usd.sum():,.0f} — a coin flip at {(tk.net>0).mean():.0%} hit "
        "rate."))

    st.append(tbl([
        ["Asset", "Pair", "Trades", "Net / trade", "Hit rate", "Total P&L"]] + [
        [a, p.replace("binanceusdm", "binance"), f"{int(r.n)}", f"{r.net:+.3%}",
         f"{r.hit:.0%}", f"${r.pnl:,.0f}" if r.pnl >= 0 else f"-${abs(r.pnl):,.0f}"]
        for (a, p), r in (mk.groupby(["asset", "pair"])
                          .agg(n=("net", "size"), net=("net", "mean"),
                               hit=("net", lambda s: (s > 0).mean()),
                               pnl=("pnl_usd", "sum"))
                          .sort_values("net", ascending=False)).iterrows()],
        [20 * mm, 44 * mm, 17 * mm, 24 * mm, 20 * mm, 24 * mm],
        align=[2, 3, 4, 5]))
    st.append(Spacer(1, 4))
    st.append(P("Table 2 — Per-pair results, maker fees. Three assets, one "
                "dominant contributor.", "cap"))

    st.append(P("4. Risk assessment", "h1"))
    st.append(P("4.1 &nbsp;Margin is sized by the wrong volatility", "h2"))
    st.append(P(
        f"This is the most commonly missed point in cross-exchange carry. The "
        f"hedge removes the <b>directional P&amp;L</b>; it does not remove the "
        f"<b>margin requirement</b>. You hold two isolated accounts, and each is "
        f"margined against the asset's outright move. Median 30-day outright σ is "
        f"<b>{osd:.1%}</b> against basis σ of <b>{bsd:.3%}</b> — a factor of "
        f"<b>{osd/bsd:.0f}</b>. A large rally liquidates the short leg while the "
        f"matching profit sits stranded on another exchange, unusable as collateral."))
    st.append(Image(f"{FIG}/fig5_risk.png", width=104 * mm, height=66 * mm))
    st.append(P("Figure 5 — Distribution of 30-day outright σ across assets, "
                "against basis σ.", "cap"))

    st.append(tbl([
        ["Leverage", "Initial margin / leg", "Adverse move to liquidation",
         "Assets breached in sample"]] + [
        [f"{int(r.leverage)}x", f"{r.initial_margin:.0%}",
         f"{r.liquidation_move:.1%}", f"{r.pct_assets_breached:.0%}"]
        for r in liq.itertuples()],
        [26 * mm, 40 * mm, 48 * mm, 46 * mm], align=[1, 2, 3],
        hi=[(4, 3, RED), (5, 3, RED)]))
    st.append(Spacer(1, 4))
    st.append(P("Table 3 — Liquidation distance by leverage, assuming 0.5% "
                "maintenance margin. At 5x, 81% of assets had a 30-day move that "
                "would have liquidated a leg.", "cap"))

    st.append(P("4.2 &nbsp;Other material risks", "h2"))
    st.append(tbl(wrap([
        ["Risk", "Exposure", "Mitigation"],
        ["Concentration", "43% of P&amp;L in one pair, 3 assets",
         "Wider universe; hard per-pair cap"],
        ["Execution / legging", "Maker fills assumed; one-sided fill leaves "
         "outright risk", "Cross the spread on the second leg; accept taker cost"],
        ["Stablecoin basis", "Hyperliquid settles USDC vs USDT elsewhere; "
         "177 assets affected", "Size the residual; monitor the peg"],
        ["Counterparty", "Capital stranded on 4 venues, unnettable",
         "Per-venue limits and idle buffer"],
        ["Funding regime change", "All three CEXes altered interval mechanics "
         "in the last year", "Re-derive intervals per event, never assume"],
        ["Depth in stress", "Books measured in calm markets",
         "Continuous depth capture before sizing up"],
    ]), [34 * mm, 62 * mm, 64 * mm]))
    st.append(Spacer(1, 8))

    st.append(P("5. Implementation requirements", "h1"))
    st.append(P(
        "<b>Maker execution is not optional.</b> Taker fees consume 119% of gross "
        "funding. The entire difference between a strategy and no strategy is "
        "whether resting orders fill — which introduces legging risk in a 15%-σ "
        "asset, the larger of the two exposures."))
    st.append(P(
        "<b>Capital: roughly $500k to $1.25m</b> for five pairs at $250k per leg, "
        "depending on leverage, plus an idle buffer on every venue. It cannot be "
        "netted across exchanges."))
    st.append(P(
        "<b>Infrastructure.</b> Hyperliquid shares a 1,200 weight/minute REST "
        "budget and funding history costs 20 per call — a ceiling of 60 calls a "
        "minute across the whole universe. A live monitor needs websocket feeds, "
        "per-event interval inference, and continuous depth capture rather than "
        "snapshots."))
    st.append(P(
        "<b>Data.</b> A year of history with walk-forward re-ranking is the minimum "
        "to distinguish this from noise. The present sample supports the method, "
        "not the conclusion."))

    st.append(Spacer(1, 6))
    st.append(callout(
        "<b>Recommendation: do not deploy.</b> The measurement framework is sound "
        "and three findings are robust — normalisation inverts the naive ranking, "
        "basis risk is bounded rather than compounding, and liquidity binds well "
        "before signal does. But the edge that survives all costs is small, "
        "concentrated in three assets, contingent on maker fills, and rests on two "
        "to three independent periods. The correct next step is more data and "
        "continuous depth capture, not capital.", NAVY))

    doc.build(st)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
