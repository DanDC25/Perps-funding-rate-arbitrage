# Cross-Exchange Funding Rate Arbitrage

**Caerus Week 2.** Funding rate differentials across four crypto venues for 41
perpetual futures, with execution costs, liquidity constraints, and price
divergence over the holding period.

---

## What this is

A perpetual future does not expire, so it has no settlement date at which its
price is forced back to spot. The funding rate is the mechanism that replaces
that convergence: when the perpetual trades above spot, longs pay shorts, and
when it trades below, shorts pay longs. Each exchange computes that rate from
its own order book, so the same asset can carry a different funding rate on two
venues at the same time.

This project measures those differentials, and then tests whether what is left
after trading costs is worth having. The short answer is that it is not, yet,
and the reasons are more interesting than the result.

---

## Headline result

At taker fees the strategy does not exist: execution costs consume **119%** of
gross funding revenue. At maker fees it is positive — **+0.276% per 30-day
trade, 71% hit rate** — but only at sizes the order book can absorb as a resting
order, and only on a sample worth roughly **two to three independent periods**.

Deployable leverage is capped at **2x** by the liquidation analysis, which puts
the return at approximately **3.4% annualised**. The machinery works. The
evidence does not support deployment.

Three findings drive that conclusion:

| Finding | Number |
|---|---|
| Raw funding rates are not comparable across venues | normalising changes the venue ranking on **36 of 39** assets |
| Cross-venue basis risk does not compound with time | σ(30d)/σ(1d) = **1.05**, against 5.48 for a random walk |
| Slippage, not signal, is the binding constraint | the edge dies between **$10k and $50k** per leg on most pairs |

---

## Setup

```bash
git clone <repo> && cd Caerus_week2
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Python 3.10+. No API keys are needed; everything uses public market data.

The exchange APIs must be reachable from the machine running this. Binance
geo-restricts some regions, so if `fapi.binance.com` returns 451 or hangs, that
is the cause rather than a bug.

---

## Running

```bash
python run_all.py            full pipeline, skipping completed steps
python run_all.py --list     show progress and output file sizes
python run_all.py --force    clean rebuild
python run_all.py --only backtest
python run_all.py --from normalise
```

Run from the project root, not from `src/`. Every script uses paths relative to
the working directory and the runner refuses to start from the wrong place.

Total runtime is roughly 35 to 50 minutes, dominated by the two network steps.

| # | Step | Time | Output |
|---|---|---|---|
| 1 | `universe` | ~30s | tradeable perps per venue |
| 2 | `select` | ~1s | the 41-name trading list |
| 3 | `fetch` | 10–20m | 180d of funding settlements |
| 4 | `normalise` | ~10s | every rate as % per day |
| 5 | `spreads` | ~25s | 240 cross-venue spread series |
| 6 | `dynamics` | ~5s | event study and spread stability |
| 7 | `prices` | 15–30m | hourly closes per venue |
| 8 | `basis` | ~20s | leg divergence by horizon |
| 9 | `depth` | ~5m | live order book snapshots |
| 10 | `liquidity` | ~10s | size-dependent execution cost |
| 11 | `backtest` | ~15s | out-of-sample simulation |
| 12 | `risk` | ~20s | margin, liquidation, capital |
| 13 | `figures` | ~10s | report charts |
| 14 | `workbook` | ~15s | the submission workbook |
| 15 | `report` | ~10s | the executive report PDF |

---

## Why the two slow steps are slow

Both are dominated by Hyperliquid, for two compounding reasons. It funds hourly
while the centralised exchanges fund every four to eight hours, so 180 days is
about 4,300 points per asset rather than 540. And its REST API shares a 1,200
weight per minute budget, of which `fundingHistory` costs 20, giving a hard
ceiling of 60 history calls per minute.

Both steps resume from cache, so a re-run after a crash costs seconds.

---

## Method notes

**Symbols are joined on the asset, never on the exchange string.** Binance says
`BTCUSDT`, OKX says `BTC-USDT-SWAP`, Hyperliquid says `BTC`. CCXT unifies most
of this but not contract multipliers: `1000PEPE`, `kPEPE` and `PEPE` with
`contractSize=10000` are the same asset at three different scales.
`effective_multiplier` carries this through, because getting it wrong leaves the
two legs un-hedged in size while appearing correctly matched in the position
record.

**Requiring all four venues is also the crypto filter.** Binance, Bybit and OKX
all list tokenised equity and commodity perpetuals such as NVDA, XAU, SNDK and
SOXL. Those instruments trade 24/7, but their index falls back to net asset
value and over-the-counter quotes for roughly 81% of the week, and their funding
prices an expected gap in an underlying that is closed. It is a different
process from crypto funding. Hyperliquid lists none of them, so requiring all
four venues removes the whole class without a blacklist. A tripwire in
`select_universe.py` hard-fails if that ever stops being true.

**The funding interval is a property of the settlement, not of the venue.** On
Binance, 22 of the 41 names fund 8-hourly and 19 fund 4-hourly, and all three
centralised venues shorten their interval during volatility, which is precisely
when spreads are widest. Intervals are therefore inferred per settlement from
the gap to the previous one, snapped to the allowed set of 1, 2, 4 and 8 hours.
A gap longer than 8 hours is a missing settlement rather than a long interval,
and is flagged rather than divided through.

**The anchor dead zone.** When the perpetual is not detached from spot, funding
snaps to exactly the interest-rate component: 0.01% per 8h, which is 0.005% per
4h and 0.00125% per hour. Between 33% and 57% of observations per venue sit
there. When both legs are pinned, the spread is exactly zero, which is
structurally untradeable rather than merely unprofitable. Checking for a literal
0.01% understates this by three to five times and reports zero for Hyperliquid,
whose anchor is never 0.01%.

**Forward fill only.** `merge_asof(direction="backward")` takes the most recent
value at or before each grid point. Filling the other way would let the backtest
trade on rates that had not yet been published.

**Liquidity is ranked on the minimum across venues, never the sum.** A pair is
only as tradeable as its thinner leg. Ranking on the sum promotes names that
cannot be traded on one side at all.

**Position size is capped per pair at measured top-of-book notional.** Maker
execution is only possible up to the size the book can absorb as a resting
order. Anything larger has to cross the spread and is a taker trade whatever the
order type. The backtest therefore sizes each pair at the largest tested size
within its own measured depth, so a maker fee is never applied to a fill that
could not have happened.

**Margin is sized on outright volatility, not basis volatility.** The position
is market-neutral, but each venue margins the leg it holds in isolation and
gives no credit for the offsetting position elsewhere. Basis volatility over 30
days is 0.062%; outright volatility of a single leg is 19.1%. Margin follows the
second number.

---

## Three errors found in this analysis

All three produced plausible, well-formed, wrong numbers rather than failures,
and two moved a headline figure in the flattering direction. They are documented
here because the pattern matters more than the individual bugs.

**A stale price is missing data wearing a number.** The first backtest reported
+7.18% per trade. `searchsorted` returns the most recent bar at or before the
requested time, and where a venue had a gap in its price history it returned a
bar that was weeks old, silently. One leg was frozen while the other moved, and
the difference between two mismatched dates was recorded as basis profit. Fixed
with a six-hour staleness gate and a 5% sanity gate on implied basis moves.

**Log returns compared against simple-return thresholds.** The liquidation table
computed 30-day moves as log returns and compared them to liquidation distances
expressed as simple returns. The two agree for small moves and diverge sharply
for large ones, so the error was invisible at 10x leverage and reported a 40%
breach rate at 2x where the correct figure is 4%. Found because the output
contained a price fall of −102.7%, and a price cannot fall further than to zero.

**A silently truncated fetch.** Binance's kline endpoint caps a response at
1,000 bars, and `fetch_prices.py` treated a short page as the end of history.
Binance therefore returned 42 days against 180 elsewhere, which understated its
volatility, cut every Binance basis statistic to a thirteenth of its sample, and
excluded the largest venue in the universe from the backtest entirely. Fixed by
paginating correctly and by asserting coverage against the requested window
before any downstream step consumes the data.

The common defence is cheap: assert what you expect before using what you got.
`fetch_prices.py` now fails loudly on a coverage shortfall, `risk.py` refuses to
write a return below −100%, and `backtest.py` rejects a price older than six
hours instead of using it.

---

## Known limitations

1. **Depth is a snapshot, not history.** Order books are not archived by any
   venue. Capture happened in calm conditions, so execution costs are
   optimistic; books thin exactly when spreads widen.
2. **Two to three independent periods.** Nine entry dates over 86 days with a
   30-day hold. Hit rates and Sharpe are indicative, not evidence.
3. **Maker fills are assumed once size is feasible.** A resting order that fills
   on one leg only leaves an outright position in an asset with roughly 19%
   monthly volatility. This is the largest unmodelled cost in the analysis.
4. **OKX served roughly 94 days** of funding history against 180 elsewhere, so
   OKX pairs use a shorter window. Windows are per pair, not globally truncated.
5. **Maintenance margin is assumed at 0.5%** uniformly. Real values vary by
   venue and tier, and tighten as position size grows.
6. **The USDT/USDC basis is unmodelled.** Hyperliquid settles in USDC and the
   centralised venues in USDT; 177 assets are affected. Worth close to nothing
   normally, and on the order of 13% in a depeg, against an edge of 0.276%.
7. **Concentration.** After sizing each pair to its measured capacity,
   effectively all profit comes from one asset. That asset also carries 24.7%
   outright volatility, which is not a coincidence: funding is widest where
   arbitrage is hardest.

---

## Layout

```
run_all.py                  pipeline orchestrator
requirements.txt
src/
  universe.py               scan venues, join on asset
  select_universe.py        the three selection filters, with a tripwire
  fetch_funding.py          funding history, per-settlement interval inference
  normalise.py              percent per day, anchor dead-zone flag
  spreads.py                240 pair-series on a no-lookahead hourly grid
  dynamics.py               event study, sign stability across halves
  fetch_prices.py           hourly closes, paginated, coverage-asserted
  basis.py                  basis sigma by horizon against the funding edge
  fetch_depth.py            order book snapshots
  liquidity.py              slippage by size, maker feasibility
  backtest.py               out-of-sample simulation, per-pair sizing
  risk.py                   margin, liquidation, VaR, concentration, capital
  figures.py                report charts
  build_workbook.py         the submission workbook
  build_report.py           the executive report PDF
notebooks/
  Caerus_Week2_Analysis.ipynb
output/
  Caerus_Week2_Report.pdf
  Caerus_Week2_Analysis.xlsx
  figures/
data/                       all intermediate outputs, gitignored
```

---

## Deliverables

- `output/Caerus_Week2_Report.pdf` — executive report
- `output/Caerus_Week2_Analysis.xlsx` — the seven required tabs plus assumptions
- `notebooks/Caerus_Week2_Analysis.ipynb` — technical implementation
- `README.md`, `requirements.txt`

---

## Data sources

Public REST endpoints via [CCXT](https://docs.ccxt.com) 4.5+: Binance USD-M
Futures, Bybit v5, OKX v5, Hyperliquid. Funding formula specifications are taken
from each venue's own documentation.
