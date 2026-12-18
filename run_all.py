"""
run_all.py — run the whole pipeline in order.

Run from the project root.

    python run_all.py                 run everything, skipping completed steps
    python run_all.py --force         re-run everything from scratch
    python run_all.py --from fetch    resume from a named step onwards
    python run_all.py --only spreads  run one step
    python run_all.py --list          show the pipeline and what is done

Steps whose outputs already exist are skipped, because the two network steps
take 10-20 minutes each. Use --force for a clean rebuild.
"""

import argparse
import os
import subprocess
import sys
import time

STEPS = [
    ("universe",  "src/universe.py",
     ["data/universe.csv", "data/universe_common.csv"],
     "~30s   scan all four venues for tradeable perps"),

    ("select",    "src/select_universe.py",
     ["data/selected.csv"],
     "~1s    apply the venue/liquidity filters"),

    ("fetch",     "src/fetch_funding.py",
     ["data/funding/binanceusdm.csv", "data/funding/bybit.csv",
      "data/funding/okx.csv", "data/funding/hyperliquid.csv"],
     "10-20m pull 180d of funding history  <-- the slow one"),

    ("normalise", "src/normalise.py",
     ["data/funding_normalised.csv"],
     "~10s   convert every rate to % per day"),

    ("spreads",   "src/spreads.py",
     ["data/spread_panel.csv.gz", "data/spread_summary.csv"],
     "~25s   build the 240 cross-venue spread series"),

    ("dynamics",  "src/dynamics.py",
     ["data/event_study.csv", "data/spread_stability.csv"],
     "~5s    event study: what a wide spread actually pays"),

    ("prices",    "src/fetch_prices.py",
     ["data/prices/binanceusdm.csv", "data/prices/bybit.csv",
      "data/prices/okx.csv", "data/prices/hyperliquid.csv"],
     "10-20m hourly closes for the basis measurement  <-- slow"),

    ("basis",     "src/basis.py",
     ["data/basis_risk.csv"],
     "~20s   basis drift vs the funding edge"),

    ("depth",     "src/fetch_depth.py",
     ["data/depth_snapshots.csv"],
     "~5m    order book snapshots (live, not history)"),

    ("liquidity", "src/liquidity.py",
     ["data/liquidity_cost.csv", "data/edge_by_size.csv"],
     "~10s   size-dependent cost, re-test the edge"),

    ("backtest",  "src/backtest.py",
     ["data/backtest_trades.csv", "data/backtest_summary.csv"],
     "~15s   out-of-sample simulation with all costs"),

    ("risk",      "src/risk.py",
     ["data/risk_metrics.csv", "data/risk_liquidation.csv",
      "data/outright_moves.csv"],
     "~20s   margin, VaR, concentration, capital"),

    ("figures",   "src/figures.py",
     ["output/figures/fig1_normalisation.png",
      "output/figures/fig5_risk.png"],
     "~10s   report charts"),

    ("workbook",  "src/build_workbook.py",
     ["output/Caerus_Week2_Analysis.xlsx"],
     "~15s   submission workbook, 7 tabs + assumptions"),

    ("report",    "src/build_report.py",
     ["output/Caerus_Week2_Report.pdf"],
     "~10s   executive report PDF"),
]

NAMES = [s[0] for s in STEPS]


def outputs_exist(outs) -> bool:
    return all(os.path.exists(p) and os.path.getsize(p) > 0 for p in outs)


def check_root():
    """Guard against running from the wrong directory.

    Every script uses paths relative to the working directory, so running from
    inside src/ silently creates a second data/ folder in there. That has
    already happened once in this project; this stops it happening again.
    """
    if not os.path.isdir("src") or not os.path.exists("src/universe.py"):
        print("ERROR: run this from the PROJECT ROOT, not from src/.\n")
        print(f"  you are in : {os.getcwd()}")
        print("  expected   : the folder containing src/ and requirements.txt\n")
        print("  fix        : cd ~/PycharmProjects/Caerus_week2 && "
              "python run_all.py")
        sys.exit(1)


def show_list():
    print("\nPipeline:\n")
    for i, (name, script, outs, desc) in enumerate(STEPS, 1):
        mark = "done" if outputs_exist(outs) else "    "
        print(f"  [{mark}] {i}. {name:<10s} {desc}")
        for p in outs:
            flag = "ok " if os.path.exists(p) else "-- "
            size = f"{os.path.getsize(p)/1e6:.1f} MB" if os.path.exists(p) else ""
            print(f"            {flag}{p:<38s} {size}")
    print()


def run_step(name, script, outs) -> bool:
    print("\n" + "=" * 74)
    print(f"  STEP: {name}   ({script})")
    print("=" * 74, flush=True)
    t0 = time.time()
    result = subprocess.run([sys.executable, script])
    elapsed = time.time() - t0

    if result.returncode != 0:
        print(f"\n  {name} FAILED after {elapsed:.0f}s "
              f"(exit {result.returncode}). Stopping.")
        return False

    missing = [p for p in outs if not os.path.exists(p)]
    if missing:
        print(f"\n  {name} exited cleanly but did not produce: {missing}")
        print("  Stopping — later steps would read nothing.")
        return False

    print(f"\n  {name} done in {elapsed:.0f}s")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="re-run steps even if their outputs exist")
    ap.add_argument("--from", dest="start", choices=NAMES,
                    help="start from this step")
    ap.add_argument("--only", choices=NAMES, help="run only this step")
    ap.add_argument("--list", action="store_true",
                    help="show the pipeline and exit")
    args = ap.parse_args()

    check_root()

    if args.list:
        show_list()
        return

    if args.only:
        todo = [s for s in STEPS if s[0] == args.only]
    else:
        start = NAMES.index(args.start) if args.start else 0
        todo = STEPS[start:]

    os.makedirs("data", exist_ok=True)

    print(f"Running {len(todo)} step(s): {', '.join(s[0] for s in todo)}")
    if not args.force:
        print("(completed steps are skipped — use --force to rebuild)")

    t_start = time.time()
    ran, skipped = [], []

    for name, script, outs, _ in todo:
        if not args.force and outputs_exist(outs) and not args.only:
            print(f"\n  SKIP {name:<10s} outputs already present")
            skipped.append(name)
            continue
        if not os.path.exists(script):
            print(f"\n  ERROR: {script} not found.")
            sys.exit(1)
        if not run_step(name, script, outs):
            sys.exit(1)
        ran.append(name)

    print("\n" + "=" * 74)
    print(f"PIPELINE COMPLETE in {time.time() - t_start:.0f}s")
    print("=" * 74)
    if ran:
        print(f"  ran     : {', '.join(ran)}")
    if skipped:
        print(f"  skipped : {', '.join(skipped)}")
    print()
    show_list()


if __name__ == "__main__":
    main()
