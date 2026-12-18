"""
dynamics.py — event study on wide spreads, and sign stability across halves.

Usage:  python src/dynamics.py
Input:  data/spread_panel.csv.gz, data/funding_normalised.csv
Output: data/event_study.csv, data/spread_stability.csv
"""

import os
import sys

import numpy as np
import pandas as pd

DATA_DIR = "data"
PANEL = f"{DATA_DIR}/spread_panel.csv.gz"
NORM = f"{DATA_DIR}/funding_normalised.csv"
SUMMARY = f"{DATA_DIR}/spread_summary.csv"

HORIZONS_H = [4, 8, 24, 72, 168, 336, 720]
MIN_GAP_H = 24
MIN_EVENTS = 20

TAKER = {"binanceusdm": 0.00050, "bybit": 0.00060,
         "okx": 0.00050, "hyperliquid": 0.00045}
MAKER = {"binanceusdm": 0.00020, "bybit": 0.00010,
         "okx": 0.00020, "hyperliquid": 0.00015}

MS_H = 3_600_000
EPOCH = pd.Timestamp("1970-01-01", tz="UTC")


def sanity_check_grid(panel: pd.DataFrame):
    """Assert the grid really is hourly in milliseconds.

    This exists because a units bug here does not crash — it silently makes
    every holding-period window 1000x too short, so the event study measures
    almost nothing while looking like it worked.

    Check WITHIN one series, not across the panel. Different series start at
    different settlement timestamps, so pooled timestamps are dense and their
    median gap is meaningless.
    """
    one = panel.groupby(["asset", "venue_a", "venue_b"], sort=False).get_group(
        next(iter(panel.groupby(["asset", "venue_a", "venue_b"], sort=False)
                  .groups)))
    step = np.median(np.diff(np.sort(one["ts_ms"].to_numpy())))
    if abs(step - MS_H) > 1:
        raise AssertionError(
            f"grid step is {step:,.0f}, expected {MS_H:,} ms. "
            f"Timestamps are probably in the wrong unit.")
    print(f"  grid check: {step:,.0f} ms between points — hourly, in ms. OK")


class FundingLookup:
    """Cumulative realised funding per (exchange, asset), queryable by time.

    Sum of raw per-interval rates over (t0, t1] = cum[t1] - cum[t0], found by
    binary search. O(log n) per query instead of a scan.
    """

    def __init__(self, norm: pd.DataFrame):
        self.idx = {}
        for (ex, asset), g in norm.groupby(["exchange", "asset"], sort=False):
            g = g.sort_values("timestamp")
            ts = g["timestamp"].to_numpy()
            cum = np.concatenate([[0.0], np.cumsum(g["funding_rate"].to_numpy())])
            self.idx[(ex, asset)] = (ts, cum)

    def accrued(self, ex, asset, t0_ms, t1_ms):
        """Realised funding over (t0, t1]. Vectorised over arrays of t0."""
        got = self.idx.get((ex, asset))
        if got is None:
            return np.zeros_like(t0_ms, dtype=float)
        ts, cum = got
        i0 = np.searchsorted(ts, t0_ms, side="right")
        i1 = np.searchsorted(ts, t1_ms, side="right")
        return cum[i1] - cum[i0]


def pick_entries(sub: pd.DataFrame, mask: np.ndarray) -> np.ndarray:
    """Indices where mask is True, thinned to at least MIN_GAP_H apart.

    Overlapping windows share settlements, which makes the sample look larger
    than it is and understates the error bars. Thinning is the cheap fix.
    """
    cand = np.flatnonzero(mask)
    if len(cand) == 0:
        return cand
    keep, last = [], -10**9
    ts = sub["ts_ms"].to_numpy()
    for i in cand:
        if ts[i] - last >= MIN_GAP_H * MS_H:
            keep.append(i)
            last = ts[i]
    return np.array(keep, dtype=int)


def main():
    for p in (PANEL, NORM, SUMMARY):
        if not os.path.exists(p):
            print(f"Missing {p} — run the earlier steps first.")
            sys.exit(1)

    print("Loading...")
    panel = pd.read_csv(PANEL)
    panel["ts_ms"] = ((pd.to_datetime(panel["ts"], utc=True, format="ISO8601")
                       - EPOCH) // pd.Timedelta(milliseconds=1)).astype("int64")
    sanity_check_grid(panel)

    norm = pd.read_csv(NORM)
    summ = pd.read_csv(SUMMARY).set_index(["asset", "venue_a", "venue_b"])

    look = FundingLookup(norm)
    print(f"  {len(panel):,} panel rows, "
          f"{panel.groupby(['asset','venue_a','venue_b']).ngroups} series\n")

    rows = []
    groups = list(panel.groupby(["asset", "venue_a", "venue_b"], sort=False))

    for n, ((asset, va, vb), sub) in enumerate(groups, 1):
        sub = sub.sort_values("ts_ms").reset_index(drop=True)
        try:
            be = summ.loc[(asset, va, vb), "breakeven_daily_taker"]
        except KeyError:
            continue

        spread = sub["spread"].to_numpy()
        ts_ms = sub["ts_ms"].to_numpy()

        signal_idx = pick_entries(sub, np.abs(spread) > be)
        base_idx = pick_entries(sub, np.ones(len(sub), dtype=bool))

        if len(signal_idx) < MIN_EVENTS:
            continue

        for label, idx in (("signal", signal_idx), ("baseline", base_idx)):
            if len(idx) == 0:
                continue
            t0 = ts_ms[idx]
            side = np.sign(spread[idx])
            side[side == 0] = 1.0

            for H in HORIZONS_H:
                t1 = t0 + H * MS_H
                ok = t1 <= ts_ms[-1]
                if ok.sum() < MIN_EVENTS:
                    continue
                fa = look.accrued(va, asset, t0[ok], t1[ok])
                fb = look.accrued(vb, asset, t0[ok], t1[ok])
                pnl = side[ok] * (fa - fb)
                rows.append({
                    "asset": asset, "venue_a": va, "venue_b": vb,
                    "pair": f"{va}/{vb}", "entry_type": label,
                    "horizon_h": H, "n_events": int(ok.sum()),
                    "mean_funding": pnl.mean(),
                    "median_funding": np.median(pnl),
                    "std_funding": pnl.std(),
                    "pct_positive": (pnl > 0).mean(),
                    "roundtrip_taker": 2 * (TAKER[va] + TAKER[vb]),
                    "roundtrip_maker": 2 * (MAKER[va] + MAKER[vb]),
                })
        if n % 40 == 0 or n == len(groups):
            print(f"\r  {n}/{len(groups)} series", end="", flush=True)
    print()

    ev = pd.DataFrame(rows)
    ev["net_taker"] = ev.mean_funding - ev.roundtrip_taker
    ev["net_maker"] = ev.mean_funding - ev.roundtrip_maker
    ev.to_csv(f"{DATA_DIR}/event_study.csv", index=False)

    stab = []
    for (asset, va, vb), sub in groups:
        sub = sub.sort_values("ts_ms")
        mid = len(sub) // 2
        if mid < 200:
            continue
        stab.append({"asset": asset, "pair": f"{va}/{vb}",
                     "mean_h1": sub.spread.iloc[:mid].mean(),
                     "mean_h2": sub.spread.iloc[mid:].mean()})
    st = pd.DataFrame(stab)
    st.to_csv(f"{DATA_DIR}/spread_stability.csv", index=False)

    print("\n" + "=" * 78)
    print("MEASUREMENT 1 — WHAT DO YOU ACTUALLY COLLECT?")
    print("=" * 78)
    print("Mean realised funding by holding period, averaged over all series.")
    print("'signal' = entered when |spread| beat the 3-day taker break-even.")
    print("'baseline' = entered at arbitrary times, no signal.\n")

    piv = ev.pivot_table(index="horizon_h", columns="entry_type",
                         values="mean_funding", aggfunc="mean")
    rt_t = ev.roundtrip_taker.mean()
    rt_m = ev.roundtrip_maker.mean()
    print(f"  {'hold':>6s} {'signal':>10s} {'baseline':>10s} {'edge':>9s}"
          f" {'vs taker':>10s} {'vs maker':>10s}")
    for H in HORIZONS_H:
        if H not in piv.index:
            continue
        s = piv.loc[H].get("signal", np.nan)
        b = piv.loc[H].get("baseline", np.nan)
        lbl = f"{H}h" if H < 24 else f"{H//24}d"
        print(f"  {lbl:>6s} {s:>9.4%} {b:>9.4%} {s-b:>8.4%} "
              f"{s-rt_t:>9.4%} {s-rt_m:>9.4%}")
    print(f"\n  avg round trip: taker {rt_t:.4%}, maker {rt_m:.4%}")
    print("  'vs taker'/'vs maker' = mean funding MINUS the round trip.")
    print("  Positive means the trade pays for itself at that holding period.")

    print("\n" + "=" * 78)
    print("MEASUREMENT 2 — IS THE PERSISTENT BIAS REAL?")
    print("=" * 78)
    r = st.mean_h1.corr(st.mean_h2)
    rho = st.mean_h1.corr(st.mean_h2, method="spearman")
    agree = (np.sign(st.mean_h1) == np.sign(st.mean_h2)).mean()
    print(f"  first-half vs second-half mean spread, {len(st)} series")
    print(f"    Pearson correlation  {r:+.3f}")
    print(f"    Spearman rank        {rho:+.3f}")
    print(f"    same sign in both halves  {agree:.1%}  (50% = coin flip)")
    print("\n  High correlation => a pair that paid well keeps paying well, so a")
    print("  buy-and-hold harvest has something to harvest. Near zero => the")
    print("  'persistent bias' is noise and strategy B dies with strategy A.")

    print(f"\nWrote {DATA_DIR}/event_study.csv and "
          f"{DATA_DIR}/spread_stability.csv")


if __name__ == "__main__":
    main()
