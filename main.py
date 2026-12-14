"""
BioSky FDRE Dispatch Decision Optimiser - end-to-end run.

    pip install -r requirements.txt
    python main.py                 # full pipeline (all models, validation, outputs)
    python main.py --days 5        # quick smoke run on the first 5 days
    python main.py --no-sensitivity --no-ablation
    python main.py --models A,C

Everything is written under outputs/ and figures/.
"""
from __future__ import annotations

import argparse
import json
import logging
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

import config
from src import outputs as out_mod
from src import reporting, sensitivity
from src.data_loader import load_dataset
from src.data_validation import build_report
from src.forecasting import RtmPriceForecaster
from src.simulator import Simulator
from src.strategies import ABLATION, ALL_STRATEGIES, MODEL_A, MODEL_B, MODEL_C
from src.validation import validate

log = logging.getLogger("main")


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)-22s %(message)s",
        datefmt="%H:%M:%S", stream=sys.stdout)
    logging.getLogger("matplotlib").setLevel(logging.WARNING)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="FDRE dispatch decision optimiser")
    p.add_argument("--days", type=int, default=None, help="limit the simulation to the first N days")
    p.add_argument("--models", type=str, default="A,B,C", help="comma-separated strategy keys")
    p.add_argument("--no-sensitivity", action="store_true")
    p.add_argument("--no-ablation", action="store_true")
    p.add_argument("--no-figures", action="store_true")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    setup_logging(args.verbose)
    t_start = time.perf_counter()
    np.random.seed(config.RANDOM_SEED)

    paths = out_mod.ensure_dirs()
    config.FIGURE_DIR.mkdir(parents=True, exist_ok=True)
    config.DOCUMENT_DIR.mkdir(parents=True, exist_ok=True)

    # ---------------- phase 1: data audit --------------------------------
    log.info("phase 1 - loading and auditing the data pack")
    df = load_dataset()
    if args.days:
        df = df.iloc[: args.days * config.BLOCKS_PER_DAY].reset_index(drop=True)
        log.warning("running a REDUCED horizon of %d days", args.days)
    report = build_report(df)
    with pd.ExcelWriter(paths["root"] / "data_quality_report.xlsx") as xl:
        for name, frame in report.items():
            frame.to_excel(xl, sheet_name=name[:31], index=False)
    for name, frame in report.items():
        frame.to_csv(paths["root"] / f"data_{name}.csv", index=False)
    log.info("data audit written (%d blocks, %d days)", len(df), len(df) // config.BLOCKS_PER_DAY)

    # ---------------- phase 2: run the strategies ------------------------
    keys = [k.strip() for k in args.models.split(",") if k.strip()]
    results, summaries, validations = {}, [], {}
    for key in keys:
        strat = ALL_STRATEGIES[key]
        log.info("phase 2 - running %s", strat.name)
        res = Simulator(df, strat).run()
        results[key] = res
        out_mod.write_model_outputs(res)
        log.info("phase 3 - validating %s against its own output files", key)
        rep = validate(res.execution, res.day_ahead, res.revisions, df, res.final_schedule)
        validations[key] = rep
        rep.to_frame().to_csv(paths["models"] / f"model_{key}" / "validation_report.csv", index=False)
        if rep.total_violations:
            log.error("%s: %d VIOLATIONS", key, rep.total_violations)
            for c in rep.checks:
                if c.violations:
                    log.error("   %-60s violations=%d max_error=%.3g", c.rule, c.violations, c.max_error)
        else:
            log.info("%s: zero violations across %d checks", key, len(rep.checks))
        summaries.append(reporting.monthly_summary(res, rep.total_violations))

    # ---------------- phase 4: pick the recommended model ----------------
    comparison = reporting.model_comparison(summaries, baseline_key="A" if "A" in keys else keys[0])
    comparison.to_csv(paths["root"] / "model_comparison.csv", index=False)
    eligible = [s for s in summaries
                if s["constraint_violations"] == 0 and s["peak_obligation_met"]]
    if not eligible:
        log.error("no strategy is fully compliant - submitting the least non-compliant")
        eligible = summaries
    recommended = max(eligible, key=lambda s: s["net_revenue_rs"])
    rec_key = recommended["strategy"]
    log.info("phase 4 - recommended model: %s (net Rs %.0f)", rec_key,
             recommended["net_revenue_rs"])
    rec = results[rec_key]

    # ---------------- phase 5: mandatory submission outputs --------------
    out_mod.write_submission(rec, df)
    reporting.daily_summary(rec.diagnostics, rec.execution).to_csv(
        paths["root"] / "daily_summary.csv", index=False)
    pd.DataFrame(summaries).to_csv(paths["root"] / "monthly_summary.csv", index=False)
    reporting.settlement_breakdown(rec.diagnostics).to_csv(
        paths["root"] / "settlement_breakdown.csv", index=False)
    pd.DataFrame([reporting.battery_report(r.execution, r.diagnostics)
                  | {"strategy": k} for k, r in results.items()]).to_csv(
        paths["root"] / "battery_performance.csv", index=False)
    validations[rec_key].to_frame().to_csv(paths["root"] / "validation_report.csv", index=False)
    rtm = RtmPriceForecaster(df)
    reporting.forecast_evaluation(df, rtm.series(len(df))).to_csv(
        paths["root"] / "forecast_evaluation.csv", index=False)
    reporting.revision_analysis(rec.revisions).to_csv(
        paths["root"] / "revision_analysis.csv", index=False)
    rec.diagnostics.to_csv(paths["root"] / "block_diagnostics.csv", index=False)

    # ---------------- phase 6: ablation ---------------------------------
    if not args.no_ablation:
        log.info("phase 6 - ablation of the forecast-intelligence features")
        rows = [reporting.monthly_summary(results[k]) | {"variant": ALL_STRATEGIES[k].name}
                for k in keys]
        for label, strat in ABLATION.items():
            res = Simulator(df, strat).run()
            rep = validate(res.execution, res.day_ahead, res.revisions, df, res.final_schedule)
            rows.append(reporting.monthly_summary(res, rep.total_violations) | {"variant": label})
            log.info("  %-28s net Rs %12.0f  peak %.4f  violations %d", label,
                     rows[-1]["net_revenue_rs"], rows[-1]["peak_supply_ratio"],
                     rep.total_violations)
        pd.DataFrame(rows).to_csv(paths["root"] / "ablation_comparison.csv", index=False)

    # ---------------- phase 7: sensitivity ------------------------------
    if not args.no_sensitivity:
        log.info("phase 7 - sensitivity analysis (hypothetical scenarios, not the submission)")
        sens = sensitivity.run(df, ALL_STRATEGIES[rec_key])
        sens.to_csv(paths["root"] / "sensitivity_analysis.csv", index=False)

    # ---------------- phase 8: figures ----------------------------------
    if not args.no_figures:
        log.info("phase 8 - figures")
        from src import visualisation
        visualisation.build_all(df, results, rec_key, paths["root"], config.FIGURE_DIR)

    # ---------------- phase 9: headline results table -------------------
    runtime = time.perf_counter() - t_start
    headline = build_headline(results, summaries, validations, rec_key, runtime)
    headline.to_csv(paths["root"] / "headline_results.csv", index=False)
    (paths["root"] / "run_metadata.json").write_text(json.dumps({
        "recommended_model": rec_key,
        "blocks": len(df),
        "days": len(df) // config.BLOCKS_PER_DAY,
        "total_runtime_s": round(runtime, 2),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "solver": "HiGHS (via scipy.optimize.milp / linprog)",
        "config": {k: (v if isinstance(v, (int, float, str, bool, list)) else str(v))
                   for k, v in config.as_dict().items()},
    }, indent=2))

    print("\n" + "=" * 78)
    print(f"  HEADLINE RESULTS - recommended model: {rec_key}")
    print("=" * 78)
    print(headline.to_string(index=False))
    print("=" * 78)
    print(f"  total pipeline runtime: {runtime:.1f} s")
    tv = validations[rec_key].total_violations
    print(f"  constraint violations in the submitted outputs: {tv}")
    print("=" * 78 + "\n")
    return 0 if tv == 0 else 1


def build_headline(results, summaries, validations, rec_key, runtime) -> pd.DataFrame:
    s = {x["strategy"]: x for x in summaries}
    rec = s[rec_key]
    base = s.get("A")
    rows = [
        ("Monthly net revenue (Rs)", f"{rec['net_revenue_rs']:,.0f}"),
        ("FDRE revenue (Rs)", f"{rec['fdre_revenue_rs']:,.0f}"),
        ("DAM net revenue (Rs)", f"{rec['dam_net_revenue_rs']:,.0f}"),
        ("RTM net revenue (Rs)", f"{rec['rtm_net_revenue_rs']:,.0f}"),
        ("DSM penalties (Rs)", f"{rec['dsm_penalty_rs']:,.0f}"),
        ("Battery wear cost (Rs)", f"{rec['bess_wear_cost_rs']:,.0f}"),
        ("Monthly peak supply ratio", f"{rec['peak_supply_ratio'] * 100:.3f}% (obligation > 90%)"),
        ("Peak obligation met", str(rec["peak_obligation_met"])),
        ("Battery equivalent full cycles", f"{rec['bess_equivalent_full_cycles']:.2f}"),
        ("Battery throughput (MWh)", f"{rec['bess_throughput_mwh']:,.1f}"),
        ("Total curtailed energy (MWh)", f"{rec['curtailed_mwh']:,.1f}"),
        ("Baseline (Model A) net revenue (Rs)",
         f"{base['net_revenue_rs']:,.0f}" if base else "n/a"),
        ("Optimised net revenue (Rs)", f"{rec['net_revenue_rs']:,.0f}"),
        ("Economic improvement over baseline",
         f"{100 * (rec['net_revenue_rs'] - base['net_revenue_rs']) / abs(base['net_revenue_rs']):.2f}%"
         if base else "n/a"),
        ("Total constraint violations", str(validations[rec_key].total_violations)),
        ("Simulation execution time (s)", f"{rec['runtime_s']:.1f}"),
        ("Total pipeline runtime (s)", f"{runtime:.1f}"),
    ]
    return pd.DataFrame(rows, columns=["metric", "value"])


if __name__ == "__main__":
    raise SystemExit(main())
