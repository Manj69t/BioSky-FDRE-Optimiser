# PROJECT_STATUS

Living record of what is done, what was run, what broke and what is left.
Regenerate the numbers with `python main.py`; `outputs/run_metadata.json` and
`outputs/headline_results.csv` are the canonical copies.

---

## Status: complete and validated

| Priority (from the brief) | State |
|---|---|
| 1. Correctness, zero contractual violations | **done** - 0 violations / 37 independent checks, for all three strategies |
| 2. Information timing and gate compliance | **done** - guarded readers, one epoch builder, perturbation test + non-vacuity test |
| 3. Complete working monthly simulation | **done** - 2,880 blocks, 2,881 decision epochs per MILP strategy |
| 4. Correct economic accounting | **done** - settlement re-derived independently from the written files |
| 5. Revenue optimisation | **done** - Rs 30.44 cr, +0.72% over the rule-based baseline |
| 6. Battery utilisation optimisation | **done** - water-value dispatch, 19.2 equivalent full cycles, bonus answered |
| 7. Baseline comparison and uncertainty | **done** - 3 strategies + 5 ablation variants, each validated |
| 8. Visualisation and documentation | **done** - 12 figures, 7-page dashboard, report, deck, traceability |
| 9. Additional advanced features | **done** - Pyomo cross-check, 29-scenario sensitivity sweep, adaptive peak controllers |

---

## Completed tasks

1. **Phase 1 data audit.** 2,880 blocks, 30 days, uniform 15-minute grid, no duplicates.
   Found: generation is 56.0% of contracted energy and 50.1% of contracted peak energy;
   surplus exists in 190 blocks (812 MWh); the RTM price forecast is missing for all 96
   blocks of 22 and 23 November; 683 block-market prices sit at the Rs 10,000 cap; the
   generation forecast is biased low by 3.9 MW with residual autocorrelation 0.72 at lag 1
   and about 0.5 at the six-block gate.
2. **Central configuration.** Every constant in `config.py`, with the assumed parameters
   held in their own section and the rule-interpretation switches documented.
3. **Core model.** One rolling-horizon MILP builder on HiGHS; exact slab DSM as three band
   variables per stream; binaries only where surplus can exist.
4. **Information wall.** `InformationSet` with guarded readers and a single epoch builder.
5. **Four stages.** Day-ahead Stage A and Stage B with the DAM lock, Stage C revisions
   inside the six-block gate, Stage D physical execution and settlement.
6. **Schedule book and revision log** that raises on a write to a locked block.
7. **Three strategies** plus five ablation variants, all through one simulator.
8. **Independent validator**, 37 checks, including the replay of outputs 1 and 2 to
   reconstruct the schedule output 3 settled against.
9. **Pyomo cross-check**, agreeing to 1e-6 relative on four epoch types.
10. **Test suite**, 50+ tests, including the causality tests and the non-vacuity guard.
11. **Mandatory outputs** in the exact required schemas, plus supplementary files.
12. **Figures** (12), **dashboard** (7 pages), **technical report** (PDF), **presentation**
    (PPTX + PDF), **assumptions**, **requirement traceability** (42 rows), **interview
    preparation**.
13. **Sensitivity analysis**, 29 scenarios, official case untouched.

---

## Files created

* Code: `config.py`, `main.py`, 21 modules under `src/`, `dashboard/app.py`,
  `tools/build_deck.js`, 7 test modules under `tests/`.
* Generated outputs: 30 day-ahead CSVs + 30 preliminary ones, `revision_log.csv`,
  `actual_execution.csv`, `final_locked_schedule.csv`, `daily_summary.csv`,
  `monthly_summary.csv`, `settlement_breakdown.csv`, `battery_performance.csv`,
  `model_comparison.csv`, `ablation_comparison.csv`, `validation_report.csv`,
  `forecast_evaluation.csv`, `revision_analysis.csv`, `sensitivity_analysis.csv`,
  `block_diagnostics.csv`, `headline_results.csv`, `run_metadata.json`,
  `data_quality_report.xlsx` + per-sheet CSVs, and `models/model_{A,B,C}/` with each
  strategy's full set.
* Figures: `figures/fig01..fig11` (12 PNGs at 200 dpi).
* Documents: `TECHNICAL_REPORT.pdf`, `TECHNICAL_PRESENTATION.pptx` and `.pdf`,
  `ASSUMPTIONS.md`, `REQUIREMENT_TRACEABILITY.{md,csv}`, `INTERVIEW_PREPARATION.md`,
  `deck_data.json`.

---

## Tests executed

`python -m pytest` - all passing.

| Module | Covers |
|---|---|
| `test_dsm.py` | slab arithmetic, the brief's Rs 11,812.50 example, 0/5/10/15/20/100% deviation, zero schedule, over-delivery, convexity, market reference rates, the piecewise form |
| `test_battery.py` | SoC recursion, both-leg efficiency, round trip 86.49%, power limits against pack state, trajectory, EFC definition, wear basis |
| `test_optimiser.py` | contract cap, buy/no-buy on price, surplus-only selling, one direction, charge/discharge exclusivity, SoC window and recursion, price-spread arbitrage, locked schedules not rewritten, peak obligation forcing purchases, water value bounded and matching a direct finite difference |
| `test_execution_and_settlement.py` | energy balance, all five obligations at block level for both execution modes, purchased energy cannot charge the battery, water value drives the battery, settlement identity, shortfall reported not hidden |
| `test_rules.py` | zero violations on a real 3-day run for all three strategies, every check examined something, revision lead times, no DAM revision after the lock, day-ahead coverage, inter-day SoC continuity, peak obligation met |
| `test_information_timing.py` | guarded readers raise, RTM actual never used as a forecast, future actuals do not change earlier decisions (Models B and C), and the perturbation is not vacuous |
| `test_pyomo_cross_check.py` | fast assembler == Pyomo statement on four epoch types |

---

## Errors encountered, and what fixed them

1. **Infeasible epochs from block 20 onwards.** The no-overbuy headroom bound was applied to
   purchases that had **already** cleared, so a later forecast could make a locked purchase
   infeasible. Fixed by softening that bound with a priced slack - it is a risk constraint,
   not a contractual one - and by adding a `waste` variable so purchased energy the schedule
   cannot absorb is paid for and earns nothing, exactly as in execution.
2. **Rule-based baseline failed the energy balance in 81 blocks, by up to 120 MW.** After a
   revision the rule rebuilt the FDRE schedule while ignoring DAM purchases that were
   already locked. Fixed by passing the locked DAM quantities into the rule so it sizes FDRE
   and RTM around them. Found by the validator, not by inspection.
3. **Peak obligation missed (0.85-0.89) by the MILP strategies while the baseline cleared
   it.** Three causes, fixed in turn: the obligation was being planned on a central
   generation forecast (added the conservative deliverable estimate); the realisation
   feedback saturated once the plan scheduled the full contract (replaced with a
   deficit-aware pro-rata target plus an adaptive quantile controller on the
   delivered-against-pace error); and the peak schedule was allowed to sit below the
   contract, which throws peak energy away since delivery is `min(schedule, available)`
   (added the peak schedule floor).
4. **Market-sale deviation penalties several times the sale revenue.** Sales were being
   committed on a bias-corrected, persistence-adjusted generation estimate. Surplus is a
   tail quantity, so a few MW of correction doubles it. Fixed by committing sales against a
   strict low quantile of the raw residual, for every strategy, as a documented risk control.
5. **An early "expected-value commitment level" capped the generation committed to the FDRE
   schedule.** That turned out to be exactly wrong: delivery is
   `min(schedule, generation + purchases + discharge)`, so holding back the commitment only
   lowers the schedule and therefore lowers delivery. The marginal analysis is in the report;
   the commitment cap is now the central estimate for every strategy.
6. **Water value occasionally negative.** The LP dual of the opening SoC balance is
   unreliable on a degenerate epoch. Replaced with a finite difference, and added a test that
   checks the reported value against a direct one.
7. **A validation check failed at exactly 1e-4.** The written CSVs are rounded to four
   decimals, so a block identity carries up to 2.5e-4 MW of rounding dust. Tolerance set to
   1e-3 MW (1 kW) with the reason documented in the code.

---

## Current assumptions

Full list in `documents/ASSUMPTIONS.md`. The load-bearing ones:

* Battery wear cost **Rs 500/MWh discharged - assumed, not given** - derived from Rs 1.0
  crore/MWh usable capex x 60% cycling share / 12,000 EFC, and swept Rs 0-2,000.
* Day-ahead planning at the start of **block 41** of the previous day (10:00 IEX gate), so
  the SoC handed to midnight is a planned SoC.
* **Delivery is capped by the locked FDRE schedule** (brief section 5). A `config.py` switch;
  the most consequential interpretation in the project.
* **Strict surplus netting**: in a selling block, charging competes with the sale for the
  same surplus.
* Missing RTM forecast for 22-23 November filled from the trailing realised price of the
  same block of day, causally.
* Terminal value of stored energy Rs 3,092/MWh of SoC, and **zero** for the horizon that
  reaches the last block of the dataset.
* Peak compliance: 2 pp safety margin, deficit-aware pro-rata target, adaptive generation
  quantile (0.02-0.45), peak schedule floor at the contract while the obligation binds.
* Equivalent full cycles = discharged energy / usable capacity.

---

## Outstanding / deliberately not done

* **Two-stage stochastic programming** for the commitment decision. The right way to value
  the battery's option to absorb a post-gate shortfall; not attempted on 30 days of data,
  where a scenario tree would be fitted on almost nothing.
* **An intraday generation forecast model.** The highest-value next step - the residual is
  still about 0.5 correlated at the six-block gate - but it needs more than one month to
  train and validate causally.
* **Price impact / market depth.** The brief states bids clear in full, so the optimiser
  faces no price impact. A real plant buying ~40,000 MWh a month would move the price.
* **Warm-started solver objects** to carry the basis between epochs; would cut the ~30 ms per
  epoch substantially.
* **Resumable state.** The simulator does not persist the information set and schedule book,
  so a run cannot resume mid-month.
* **A derived chance constraint** to replace the two tuned peak controllers, once more than
  one month of residual history is available.

---

## Next implementation step, if work resumes

1. Persist `InformationSet` and `ScheduleBook` to disk at each day boundary, so a month can
   be resumed and a single day can be re-run in isolation.
2. Replace the adaptive peak quantile with an explicit chance constraint on cumulative peak
   delivery, estimated from the residual distribution; keep the controller as the fallback.
3. Warm-start HiGHS between consecutive epochs.
4. Re-run the ablation with the intraday forecast once more data exists.
