"""
Requirement traceability: every requirement of the assignment mapped to the
code that implements it, the check that proves it and the file it lands in.
Generates documents/REQUIREMENT_TRACEABILITY.{csv,md}.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

import config

# (section, requirement, implementation, validation, output)
ROWS: list[tuple[str, str, str, str, str]] = [
    ("1", "Plan FDRE, DAM, RTM and BESS a day ahead from forecasts, before the DAM gate",
     "src/day_ahead.py run_day_ahead, Stage A on forecasts only",
     "tests/test_rules.py::test_day_ahead_files_cover_every_day; "
     "validation 'Day-ahead file present for every day'",
     "outputs/day_ahead/day_ahead_<date>.csv, outputs/day_ahead_preliminary/"),
    ("1", "Revise FDRE and RTM in-day respecting the six-block lock",
     "src/rolling_horizon.py run_revision; src/schedule_book.py raises on a locked write",
     "validation 'FDRE/RTM sell/RTM buy revision respects the 6-block lock'; "
     "tests/test_rules.py::test_revision_log_respects_the_six_block_lock",
     "outputs/revision_log.csv"),
    ("1", "Respect every obligation of section 3 in every block",
     "src/optimisation.py build_model constraints (a)-(m); src/execution.py dispatch LP",
     "src/validation.py obligations 1-5, independent of the optimiser",
     "outputs/validation_report.csv"),
    ("1", "Simulate SoC and the actual FDRE, DAM and RTM quantities against actuals",
     "src/execution.py execute_block; src/battery.py soc_step",
     "validation 'BESS energy balance matches the SoC recursion', "
     "'Inter-day SoC continuity'",
     "outputs/actual_execution.csv"),
    ("1", "Report revenue, FDRE compliance and BESS use; answer the bonus question",
     "src/reporting.py monthly_summary / battery_report; documents/",
     "validation 'Net revenue recomputed independently'",
     "outputs/monthly_summary.csv, outputs/battery_performance.csv, "
     "documents/TECHNICAL_REPORT.pdf"),
    ("2", "A value may be used only if it was available at the time of the decision",
     "src/information.py InformationSet - guarded readers plus one epoch builder",
     "tests/test_information_timing.py - guarded readers and a perturbation test "
     "on future actual generation and RTM prices",
     "outputs/validation_report.csv"),
    ("2", "The RTM actual price of a block must not be used to choose that block's quantity",
     "InformationSet.rtm_price returns the day-ahead forecast only, gap-filled causally",
     "tests/test_information_timing.py::test_rtm_actual_price_is_never_used_as_a_forecast",
     "-"),
    ("2", "No actual generation of a future block may be used at all",
     "InformationSet.actual_generation raises LeakError for g >= known_until",
     "tests/test_information_timing.py::"
     "test_future_actuals_do_not_change_earlier_decisions",
     "-"),
    ("3.1", "FDRE first: no market sale when generation <= contracted quantity",
     "constraint (e) sells <= surplus * u, surplus = max(0, gen - C)",
     "validation 'Obligation 1'; tests/test_execution_and_settlement.py",
     "outputs/validation_report.csv"),
    ("3.2", "The BESS can be charged only from the plant's generation, never from the market",
     "charging appears only in the generation balance (a); purchases enter only the "
     "FDRE delivery identity (b)",
     "validation 'Obligation 2' - charge + sells + curtailed <= generation",
     "outputs/validation_report.csv"),
    ("3.3", "One direction per block, across DAM and RTM combined",
     "constraint (f) with the binary u; execution branches on allow_sell",
     "validation 'Obligation 3'; tests/test_optimiser.py",
     "outputs/validation_report.csv"),
    ("3.4", "Only energy generated above the contracted quantity may be sold",
     "constraint (e); STRICT_SURPLUS_NETTING also stops the same surplus being "
     "charged and sold",
     "validation 'Obligation 4' and '4b'",
     "outputs/validation_report.csv"),
    ("3.5", "Monthly FDRE supply in peak blocks must EXCEED 90% of contracted peak energy",
     "constraint (m) on conservative deliverable peak energy, a deficit-aware "
     "pro-rata target and the adaptive quantile controller in "
     "simulator.update_peak_controller",
     "validation 'Obligation 5' recomputed from the execution file",
     "outputs/validation_report.csv, figures/fig07_peak_compliance.png"),
    ("3", "Neither the FDRE schedule nor the energy delivered may exceed C(t)",
     "bounds ub[fd] = C and ub on the schedule; execution caps delivery at the "
     "locked schedule",
     "validation 'FDRE delivery/schedule never exceeds the contracted quantity'",
     "outputs/validation_report.csv"),
    ("3", "BESS discharge and bought energy can serve FDRE only",
     "ds, bd and br appear only in the FDRE delivery identity (b)",
     "validation 'Energy conservation - FDRE delivery is backed by physical sources'",
     "outputs/validation_report.csv"),
    ("3", "All market bids clear in full at the actual price of that market and block",
     "src/execution.py - locked buys are fixed and settled at the actual price",
     "validation 'Market purchases clear in full at the locked quantity'",
     "outputs/actual_execution.csv"),
    ("4", "Day-before plan, then DAM actual prices, then the DAM lock",
     "config.DA_PLAN_BLOCK = 41 (10:00 IEX gate); Stage A then Stage B then "
     "ScheduleBook.lock_dam",
     "validation 'No DAM quantity revised after the DAM lock'",
     "outputs/day_ahead/, outputs/revision_log.csv"),
    ("4", "Block b can be revised until the start of b-6, using actuals up to b-7",
     "ScheduleBook.set enforces target >= decision + 6; the rolling loop revises "
     "t+6 onwards with known_until = t",
     "validation lock checks; tests/test_information_timing.py",
     "outputs/revision_log.csv"),
    ("5", "All constants in one block, nothing hard-coded elsewhere",
     "config.py; every module reads config",
     "manual review; config.as_dict() is written into run_metadata.json",
     "outputs/run_metadata.json"),
    ("5", "SoC(t) = SoC(t-1) + (eta*E_ch - E_dis/eta)/Q, efficiency on both legs",
     "src/battery.py soc_step / soc_trajectory; constraint (i)",
     "tests/test_battery.py; validation 'BESS energy balance'",
     "outputs/actual_execution.csv"),
    ("5", "SoC carries over between days and is never reset",
     "Simulator.soc_at reads the realised SoC of block t-1 across day boundaries",
     "validation 'Inter-day SoC continuity (no daily reset)'; "
     "tests/test_rules.py::test_soc_carries_over_between_days",
     "figures/fig04_soc_month.png"),
    ("5", "Power limits respected; no simultaneous charge and discharge",
     "bounds on ch and ds, battery.max_charge_mw / max_discharge_mw; the execution "
     "LP solves the charge-only and discharge-only branches",
     "validation 'BESS charge/discharge power limit', "
     "'No simultaneous BESS charge and discharge'",
     "outputs/validation_report.csv"),
    ("5", "Progressive slab DSM: 0-5% free, 5-10% at 10%, above 10% at 100%",
     "src/dsm.py penalty_rs and piecewise_breakpoints; represented exactly in the "
     "MILP as three convex band variables per stream",
     "tests/test_dsm.py - 13 cases including the brief's worked example "
     "(Rs 11,812.50); validation 'DSM penalty recomputed independently'",
     "outputs/actual_execution.csv (dsm_penalty_rs)"),
    ("5", "FDRE, DAM and RTM deviations measured separately, against the locked quantity",
     "src/execution.py _settle; three independent reference rates",
     "validation 'DSM penalty recomputed independently'",
     "outputs/block_diagnostics.csv (dsm_fdre_rs, dsm_dam_rs, dsm_rtm_rs)"),
    ("5", "A block with a zero scheduled quantity carries no deviation",
     "dsm.penalty_rs returns 0 when the schedule is zero",
     "tests/test_dsm.py::test_zero_schedule_carries_no_penalty",
     "-"),
    ("6", "Develop one working optimiser, with the method justified",
     "src/optimisation.py - rolling-horizon MILP on HiGHS; justification in the "
     "module docstring and the report",
     "tests/test_optimiser.py; tests/test_pyomo_cross_check.py agrees with an "
     "independent Pyomo statement of the same model",
     "documents/TECHNICAL_REPORT.pdf"),
    ("6", "Assert all obligations, SoC and power limits, the locks and the time ordering; "
     "expected violations zero",
     "src/validation.py, 37 checks on the written files",
     "the report itself",
     "outputs/validation_report.csv"),
    ("6", "Settle FDRE revenue, market revenue and cost, DSM and BESS wear, per day and "
     "for the month, plus the peak ratio",
     "src/execution.py _settle; src/reporting.py daily_summary / monthly_summary",
     "validation 'Net revenue recomputed independently'",
     "outputs/daily_summary.csv, outputs/monthly_summary.csv, "
     "outputs/settlement_breakdown.csv"),
    ("7.1", "Day-ahead schedule, one CSV per day, 12 named fields",
     "Simulator.save_day_ahead_snapshot writes DA_COLUMNS in order",
     "validation 'Output 1 schema (exact columns, exact order)'",
     "outputs/day_ahead/day_ahead_<date>.csv"),
    ("7.2", "Revision log: every change to an unlocked FDRE or RTM quantity after the "
     "DAM lock, and no other change",
     "ScheduleBook.set logs only changed values on snapshotted blocks",
     "validation 'Revision log contains no no-op rows', "
     "'Revision log replays to the schedule used in execution'",
     "outputs/revision_log.csv"),
    ("7.3", "Actual execution: 16 named fields, one row per block",
     "Simulator.run writes EXEC_COLUMNS in order",
     "validation 'Output 3 schema', 'No missing or duplicate blocks'",
     "outputs/actual_execution.csv"),
    ("7", "Visualisation: one day planned against actual with SoC beneath",
     "src/visualisation.py fig_day_dispatch; dashboard page 2",
     "visual inspection",
     "figures/fig01_day_dispatch_<date>.png"),
    ("7", "Visualisation: daily net revenue split into FDRE, market and penalties",
     "src/visualisation.py fig_daily_revenue; dashboard page 1",
     "reconciles with outputs/daily_summary.csv",
     "figures/fig02_daily_revenue.png"),
    ("8", "Bonus: was BESS utilisation optimised, and how",
     "the water value of stored energy (finite difference on the opening SoC) prices "
     "every charge and discharge decision in src/execution.py; "
     "config.TERMINAL_SOC_VALUE_RS_MWH and END_OF_DAY_SOC_TARGET set the "
     "end-of-horizon and end-of-day targets",
     "tests/test_optimiser.py::test_water_value_matches_a_direct_finite_difference, "
     "::test_battery_arbitrages_a_price_spread; "
     "tests/test_execution_and_settlement.py::test_water_value_drives_the_battery",
     "outputs/battery_performance.csv, figures/fig09_battery_economics.png, "
     "documents/TECHNICAL_REPORT.pdf section 10"),
    ("9", "Technical presentation: approach, method, results, bonus answer",
     "src/documents.py build_presentation",
     "slide-by-slide visual inspection",
     "documents/TECHNICAL_PRESENTATION.pptx / .pdf"),
    ("9", "Source code with a README explaining how to run it end to end",
     "README.md; `pip install -r requirements.txt` then `python main.py`",
     "a clean-directory run",
     "README.md"),
    ("9", "Output files: day-ahead schedules, revision log, actual execution",
     "src/outputs.py write_submission",
     "src/validation.py schema checks",
     "outputs/"),
    ("9", "Summary report: monthly net revenue, FDRE compliance, BESS use, assumptions",
     "src/documents.py build_report",
     "every KPI is read from the generated CSVs, so it cannot drift",
     "documents/TECHNICAL_REPORT.pdf"),
]

EXTRA_ROWS: list[tuple[str, str, str, str, str]] = [
    ("extra", "Three comparable strategies on identical data availability and settlement",
     "src/strategies.py; one shared simulator, one shared optimisation model",
     "outputs/model_comparison.csv; each model validated separately",
     "outputs/models/model_<key>/"),
    ("extra", "Measured contribution of each forecast-intelligence feature",
     "src/strategies.py ABLATION; full month-long run per variant",
     "each variant is validated; rejected features are reported as rejected",
     "outputs/ablation_comparison.csv"),
    ("extra", "Sensitivity analysis, with the official case untouched",
     "src/sensitivity.py with a context manager that patches and restores config",
     "the base-case row of each group reproduces the submission",
     "outputs/sensitivity_analysis.csv, figures/fig10_sensitivity.png"),
    ("extra", "Interactive dashboard reading the real output files",
     "dashboard/app.py; `streamlit run dashboard/app.py`",
     "every page degrades to a warning when a file is missing; no synthetic data",
     "-"),
]


def build() -> pd.DataFrame:
    cols = ["assignment_section", "requirement", "implementation",
            "validation", "output"]
    return pd.DataFrame(ROWS + EXTRA_ROWS, columns=cols)


def write(out_dir: Path | None = None) -> dict[str, Path]:
    out_dir = Path(out_dir or config.DOCUMENT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    df = build()
    csv = out_dir / "REQUIREMENT_TRACEABILITY.csv"
    df.to_csv(csv, index=False)
    md = out_dir / "REQUIREMENT_TRACEABILITY.md"
    lines = ["# Requirement traceability",
             "",
             "Every requirement of the assignment, the code that implements it, the check "
             "that proves it and the file it lands in. Rows marked `extra` go beyond the "
             "brief.",
             ""]
    for section in df["assignment_section"].unique():
        sub = df[df["assignment_section"] == section]
        lines.append(f"## Section {section}" if section != "extra" else "## Beyond the brief")
        lines.append("")
        lines.append("| Requirement | Implementation | Validation | Output |")
        lines.append("|---|---|---|---|")
        for r in sub.itertuples(index=False):
            lines.append(f"| {r.requirement} | {r.implementation} | {r.validation} "
                         f"| {r.output} |")
        lines.append("")
    md.write_text("\n".join(lines), encoding="utf-8")
    return {"csv": csv, "md": md}
