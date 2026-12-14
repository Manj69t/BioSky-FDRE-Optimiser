# BioSky FDRE Dispatch Decision Optimiser

A rolling-horizon mixed-integer dispatch optimiser for a hybrid renewable plant with a
co-located battery, supplying a buyer under an FDRE contract and trading the balance on
the IEX day-ahead and real-time markets. It plans each day before the DAM gate, locks its
DAM bids when the DAM actual prices are published, revises the FDRE and RTM quantities of
block `b` until the start of block `b-6`, simulates physical execution against actual
generation and actual prices, and settles every block under the slab-based DSM.

```
pip install -r requirements.txt
python main.py                       # full pipeline: audit, 3 models, validation, outputs, figures
streamlit run dashboard/app.py       # interactive dashboard on the generated files
python -m pytest                     # test suite, including the causality tests
```

---

## Contents

1. [Problem statement](#problem-statement)
2. [Results](#results)
3. [Features](#features)
4. [System architecture](#system-architecture)
5. [Methodology](#methodology)
6. [Mathematical formulation](#mathematical-formulation)
7. [Installation](#installation)
8. [Dataset placement](#dataset-placement)
9. [Configuration](#configuration)
10. [Running the simulation](#running-the-simulation)
11. [Launching the dashboard](#launching-the-dashboard)
12. [Running the tests](#running-the-tests)
13. [Output files](#output-files)
14. [Assumptions](#assumptions)
15. [Limitations](#limitations)
16. [Troubleshooting](#troubleshooting)

---

## Problem statement

An FDRE contract fixes a contracted quantity `C` for every 15-minute block. Generation
above `C` is surplus: it may charge the battery or be sold on the exchange. Generation
below `C` leaves a gap: cover it from the battery, buy it on the exchange, or take a
penalised deviation. Each decision has its own gate closure and is taken on forecasts that
later prove wrong.

Five obligations bind, and all of them are checked automatically on the output files:

| # | Obligation |
|---|---|
| 1 | **FDRE first** - when generation is at or below `C`, none of it may be sold |
| 2 | **Renewable-only charging** - the battery charges only from the plant, never from the market |
| 3 | **One direction per block** - buy or sell, across DAM and RTM combined, never both |
| 4 | **Sell only surplus** - only above-contract energy may be sold |
| 5 | **Peak supply** - monthly FDRE energy in peak blocks must EXCEED 90% of contracted peak energy |

---

## Results

One month of data: 30 days, 2,880 blocks of 15 minutes. Every figure below is read from the
generated CSV files; `outputs/headline_results.csv` is the canonical copy.

<!-- RESULTS:START -->
| Metric | Model A (rule-based) | Model B (deterministic MILP) | **Model C (forecast-aware)** |
|---|---|---|---|
| Monthly net revenue | Rs 30.22 cr | Rs 30.38 cr | Rs 30.62 cr |
| FDRE energy revenue | Rs 42.37 cr | Rs 42.14 cr | Rs 42.13 cr |
| Market position, net | Rs -11.38 cr | Rs -11.15 cr | Rs -10.83 cr |
| DSM penalties | Rs 59.6 lakh | Rs 47.4 lakh | Rs 53.1 lakh |
| Battery wear cost (assumed basis) | Rs 16.9 lakh | Rs 13.7 lakh | Rs 14.4 lakh |
| FDRE energy delivered | 94,159 MWh | 93,643 MWh | 93,619 MWh |
| Curtailed generation | 2,602 MWh | 4,942 MWh | 4,476 MWh |
| Monthly peak supply ratio | 97.3% | 94.3% | 93.7% |
| Battery equivalent full cycles | 18.79 | 15.21 | 16.04 |
| **Rule violations** | **0** | **0** | **0** |
| Uplift against the baseline | - | **+0.52%** | **+1.32%** |
<!-- RESULTS:END -->

`Model C` is the recommended model: it is the highest-revenue strategy among those that are
fully compliant. The uplift over the rule-based baseline is **small, and that is
structural rather than a modelling failure**. With generation at 56% of contracted energy,
almost every block has unused contract headroom and almost every sub-tariff market price is
a profitable purchase, which a price threshold already captures. The monthly peak
obligation cannot be met from generation at all and has to be bought, which removes most
discretion inside peak windows. And because delivery is capped by the locked schedule, the
generation a block may contribute is capped at the level committed when the schedule
locked - so a purchase cannot be traded against generation that turns up later. What the
optimiser does add is lower deviation exposure, the obligation met exactly instead of
over-delivered, and a battery cycled against a price signal rather than against the first
shortfall.

---

## Features

* **Three comparable strategies** behind one simulator, one optimisation model builder, one
  settlement function and one validator, so the comparison is like for like.
* **Exact slab DSM inside the optimiser.** The penalty is convex and increasing, so it is
  represented with three continuous band variables per settlement stream - no approximation
  and no binaries.
* **Hard information wall.** One object owns the month of data and hands out a value only
  when the caller states the epoch it is asking from; a forbidden read raises.
* **A causality test that can fail.** The month is re-simulated with future actual
  generation and future RTM prices rewritten, and every earlier decision must come out
  bit-identical. A companion test proves the perturbation does change later blocks.
* **Independent validation.** 37 checks that re-read the written CSVs, replay the day-ahead
  files plus the revision log to reconstruct the settled schedule, and re-derive every
  obligation, penalty and cash flow without importing the optimiser.
* **A Pyomo cross-check.** The same model, restated declaratively, must agree with the fast
  sparse assembler to 1e-6 relative on four epoch types.
* **A water value for stored energy**, computed by finite difference every block, which is
  what prices the battery's "now or later" decision.
* **Two feedback controllers** that make the monthly peak obligation hold in realisation
  rather than only in the plan.
* **An ablation that rejects features.** Every candidate piece of forecast intelligence was
  run over the full month and kept or dropped on measured revenue and compliance.
* **A 7-page Streamlit dashboard** that reads only the generated files.

---

## System architecture

```
BioSky-FDRE-Optimiser/
├── main.py                  end-to-end pipeline
├── config.py                EVERY constant, in one place
├── requirements.txt
├── README.md
├── PROJECT_STATUS.md
├── src/
│   ├── data_loader.py       load and canonicalise the data pack onto a global block index
│   ├── data_validation.py   phase-1 data audit and quality report
│   ├── forecasting.py       causal bias, persistence, residual quantiles, RTM gap filling
│   ├── information.py       information sets, gate closures, the single epoch builder
│   ├── optimisation.py      THE rolling-horizon MILP (HiGHS)
│   ├── pyomo_reference.py   the same model in Pyomo, for cross-checking
│   ├── day_ahead.py         Stage A and Stage B
│   ├── rolling_horizon.py   Stage C
│   ├── execution.py         Stage D physical dispatch and block settlement
│   ├── battery.py           SoC model, wear cost, battery KPIs
│   ├── dsm.py               slab deviation settlement
│   ├── baseline.py          Model A, the rule-based benchmark
│   ├── strategies.py        the three models and the ablation variants
│   ├── schedule_book.py     the locked schedule and the revision log
│   ├── simulator.py         the month-long driver
│   ├── validation.py        independent checks on the written files
│   ├── reporting.py         summaries, KPIs, comparisons
│   ├── sensitivity.py       scenario sweeps with the official case untouched
│   ├── visualisation.py     static figures
│   ├── documents.py         technical report (PDF) and the deck's data
│   ├── traceability.py      requirement traceability table
│   └── outputs.py           file writing
├── dashboard/app.py         Streamlit dashboard
├── tools/build_deck.js      technical presentation (pptxgenjs)
├── data/                    the company data pack goes here (not redistributed)
├── outputs/                 generated CSVs, the submission files among them
├── figures/                 generated PNGs
├── documents/               report, deck, assumptions, traceability, interview prep
└── tests/                   pytest suite
```

The flow is a single pass over the month:

```
data pack -> information set -> rolling MILP -> execution -> settlement -> validation
                   ^                  |
                   |                  v
             gate closures      schedule book + revision log
```

---

## Methodology

**Why MILP on a rolling horizon.** Every obligation and the objective are linear in the
block quantities. Only "one direction per block" needs a binary, and only in the 6.6% of
blocks where surplus can exist. The battery couples all 2,880 blocks through one state
while information arrives block by block, which is what model-predictive control exists
for: at each epoch the remaining-horizon problem is solved on the information available at
that instant, only the decisions that epoch may change are implemented, and the rest of the
plan is discarded. The LP relaxation is tight, so HiGHS solves each epoch in about 30 ms
and a month runs in under two minutes.

**The four stages.**

| Stage | When | What it may read | What it fixes |
|---|---|---|---|
| A | start of block 41 of day D-1 | forecasts only | a preliminary plan for day D |
| B | immediately after | plus the DAM actual prices for day D | the DAM quantities, locked; output 1 is written |
| C | start of every block t | actuals up to t-1 | FDRE and RTM for t+6 onwards |
| D | block t executes | the actuals of block t | the battery, curtailment, settlement |

**The three strategies.**

* **Model A - rule-based baseline.** FDRE first, charge at the first surplus, discharge at
  the first shortfall, buy the remaining gap when the cheaper market is below the tariff or
  the block is a peak block, sell the rest of the surplus in the DAM. No look-ahead and no
  valuation of stored energy.
* **Model B - deterministic MILP.** The rolling-horizon model on the raw day-ahead
  forecasts: economic battery dispatch against the water value of stored energy, exact slab
  DSM in the objective, the pro-rated monthly peak obligation and a terminal value for
  end-of-horizon energy.
* **Model C - forecast-aware MILP.** Model B plus the one piece of causal forecast
  intelligence that was measured to pay: the generation residual is autocorrelated at about
  0.5 even across the six-block gate, so the most recently observed residuals are carried
  into the near horizon with the measured autocorrelation as the decay profile. An
  hour-of-day bias correction, an expected-value commitment level and a pre-peak SoC
  reserve were all implemented, measured over the full month and rejected -
  `outputs/ablation_comparison.csv`.

---

## Mathematical formulation

Per block `t` of the horizon: `fg` generation to FDRE, `ch` generation into the battery,
`ds` discharge to FDRE, `sd`/`sr` DAM/RTM sales as delivered, `bd`/`br` DAM/RTM purchases
(which clear in full), `soc` state of charge after the block, `fd` FDRE energy delivered,
`u` binary = 1 if the block sells.

```
generation balance   fg + ch + sd + sr  <=  g(t)
FDRE identity        fd + waste = fg + ds + bd + br,          fd <= C
locked schedule      fd + SUM_k s_k = F_locked(t)             (s_k = DSM bands)
sell only surplus    sd + sr  <=  max(0, g(t) - C) * u(t)
one direction        bd + br  <=  C * (1 - u(t))
surplus not reused   sd + sr + ch  <=  max(0, g(t) - C) + M * (1 - u(t))
purchase sizing      bd + br + ds - ch  <=  max(0, C - g_hat(t))
SoC recursion        soc(t) = soc(t-1) + [eta * ch(t) * dt - ds(t) * dt / eta] / Q
SoC window           0 <= soc(t) <= 1,   ch <= P_charge,   ds <= P_discharge
peak obligation      SUM_{t in peak} pk(t) * dt + shortfall  >=  target
                     pk(t) <= g_safe(t) + bd + br + ds,       pk(t) <= fd(t)
```

```
maximise   SUM_t [ tariff * fd * dt + p_dam * sd * dt + p_rtm * sr * dt
                   - p_dam * bd * dt - p_rtm * br * dt
                   - SUM_k rate_k * ref_k * s_k * dt            (slab DSM)
                   - wear * ds * dt ]                           (battery wear)
         + V_terminal * Q * soc(T)
         - soft-constraint prices on the peak obligation, the peak schedule floor,
           the end-of-day SoC target and over-committed purchases
```

The battery recursion is the one in the brief, with efficiency applied once on each leg:

```
SoC(t) = SoC(t-1) + [ eta * E_ch(t) - E_dis(t) / eta ] / Q_bess
```

so delivering 1 MWh out of the pack consumes 1.0753 MWh of stored energy, which itself
required 1.1565 MWh of generation; the round-trip efficiency is 86.49%.

Double counting is impossible by construction: every MWh enters exactly one generation
balance and exactly one delivery identity, purchases appear only in the delivery identity
and sales only in the generation balance. The reported economics are the **realised
settlement** of executed blocks, never a plan's objective value.

---

## Installation

```bash
git clone <this repository>
cd BioSky-FDRE-Optimiser
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate
pip install -r requirements.txt
```

Python 3.11 to 3.13. All solvers are open source and run locally - HiGHS through SciPy's
bundled bindings, and through `highspy` for the Pyomo cross-check. No commercial licence is
required. All paths in the project are relative, so it runs unchanged on Windows.

---

## Dataset placement

The company data pack is **not** redistributed with this repository. Put the three CSV
files in `data/` with these names:

| File | Columns |
|---|---|
| `data/fdre_forecast.csv` | `ts`, `forecast_power` - day-ahead generation forecast, MW |
| `data/fdre_live.csv` | `ts`, `ttl_power` - actual generation, MW |
| `data/price_forecast.csv` | `date`, `from`, `dam_forecast`, `rtm_forecast`, `dam_actual`, `rtm_actual` - Rs/MWh |

Names and column expectations live in `config.py` (`FILE_GEN_FORECAST`, `FILE_GEN_ACTUAL`,
`FILE_PRICES`). The loader asserts a uniform 15-minute grid, no duplicate timestamps and a
whole number of 96-block days, and fails loudly rather than guessing.

---

## Configuration

Every constant is in `config.py`, grouped and commented: time structure, gate closures,
contract, battery, DSM slabs, the parameters that are **assumed** rather than given, rule
interpretation switches, and solver settings. Nothing numeric is hard-coded anywhere else,
and the whole configuration is written into `outputs/run_metadata.json` with every run so a
result can always be traced back to the constants that produced it.

The switches worth knowing about:

| Constant | Default | Effect |
|---|---|---|
| `FDRE_DELIVERY_CAPPED_BY_SCHEDULE` | `True` | delivery may not exceed the locked FDRE schedule (section 5 of the brief) |
| `STRICT_SURPLUS_NETTING` | `True` | in a selling block, charging competes with the sale for the same surplus |
| `BESS_WEAR_COST_RS_PER_MWH` | `500` | **assumed**, derived in `documents/ASSUMPTIONS.md`, swept 0-2000 |
| `REOPT_EVERY_BLOCKS` | `1` | re-optimise every block; larger is faster and still compliant |
| `ROLLING_HORIZON_BLOCKS` | `96` | look-ahead of the rolling optimisation |
| `PEAK_MARGIN` | `0.02` | safety margin above the contractual 90% |

---

## Running the simulation

```bash
python main.py                                  # everything
python main.py --days 5                         # quick smoke run on the first 5 days
python main.py --models A,C                     # a subset of the strategies
python main.py --no-sensitivity --no-ablation    # core run only, about 5 minutes
python main.py --verbose                        # debug logging
```

The pipeline is: data audit, the three strategies, independent validation of each, choosing
the recommended model (highest revenue among the fully compliant), the mandatory submission
files, the ablation, the sensitivity sweep, the figures, and a headline results table
printed to the console. It exits non-zero if the submitted outputs carry any violation.

Documents are built on top of a completed run:

```bash
python -c "import src.documents as d; d.build_report(); d.export_deck_data()"
node tools/build_deck.js        # then: documents/TECHNICAL_PRESENTATION.pptx
```

Measured runtime on two cores: about 11 s for Model A, about 100 s for each MILP strategy
(2,881 epochs, roughly 30 ms per epoch including the water-value solve), under 5 minutes for
the core pipeline and about 25 minutes with the ablation and the full sensitivity sweep.

---

## Launching the dashboard

```bash
streamlit run dashboard/app.py
```

Seven pages: executive overview, dispatch analysis with a date selector and peak shading,
battery intelligence including the water value, market analysis, forecast and revision
analysis, compliance and validation with CSV downloads, and model comparison with the
ablation and the sensitivity sweep. Every number is read from `outputs/`; a page with a
missing file says so rather than inventing a figure.

---

## Running the tests

```bash
python -m pytest            # whole suite
python -m pytest -q -k dsm  # just the DSM slab arithmetic
```

What is covered: the slab DSM including the brief's worked example (Rs 11,812.50), the
battery recursion and metrics, the epoch model's formulation, block-level execution and the
settlement identity, every contractual rule on a real three-day simulation for all three
strategies, the Pyomo cross-check, and the causality tests - the guarded readers, the
perturbation test on future actuals, and the guard that proves the perturbation is not
vacuous.

---

## Output files

### Mandatory submission files (assignment section 7)

| File | Contents |
|---|---|
| `outputs/day_ahead/day_ahead_<date>.csv` | one per day: `date, block, peak_flag, gen_forecast, fdre_schedule, dam_sell, dam_buy, rtm_sell, rtm_buy, bess_charge, bess_discharge, bess_soc_planned` |
| `outputs/revision_log.csv` | `decision_block, target_block, item, old_quantity, new_quantity, reason` |
| `outputs/actual_execution.csv` | `date, block, gen_actual, fdre_actual, dam_sell_actual, dam_buy_actual, rtm_sell_actual, rtm_buy_actual, bess_charge_actual, bess_discharge_actual, bess_soc_actual, curtailed, fdre_shortfall, market_deviation, dsm_penalty_rs, net_revenue_rs` |

Column names, units and order are exactly as specified, and the schemas are asserted by the
validator. Supplementary columns are kept in separate files so they cannot interfere with
automated evaluation.

### Supplementary

`daily_summary.csv`, `monthly_summary.csv`, `settlement_breakdown.csv`,
`final_locked_schedule.csv`, `battery_performance.csv`, `model_comparison.csv`,
`ablation_comparison.csv`, `validation_report.csv`, `forecast_evaluation.csv`,
`revision_analysis.csv`, `sensitivity_analysis.csv`, `block_diagnostics.csv`,
`headline_results.csv`, `run_metadata.json`, `data_quality_report.xlsx` plus its per-sheet
CSVs, `day_ahead_preliminary/` (the Stage A plans), and `models/model_<key>/` with each
strategy's own full set.

---

## Assumptions

Full list with derivations in **`documents/ASSUMPTIONS.md`**. The ones that matter:

* **Battery wear cost of Rs 500 per MWh discharged is assumed, not given** - derived from
  Rs 1.0 crore/MWh usable capex, 60% attributable to cycling, 12,000 equivalent full cycles
  - and swept from Rs 0 to Rs 2,000.
* **Day-ahead planning happens at the start of block 41 of the previous day** (10:00, the
  IEX day-ahead gate). The SoC handed to midnight is therefore a planned SoC, never the
  actual SoC of a future block.
* **Delivery is capped by the locked FDRE schedule**, from "energy above the locked quantity
  is curtailed or goes to the BESS". This is the most consequential interpretation in the
  project and it is a switch in `config.py`.
* **Surplus is not sold and charged at the same time** - the strict reading, which can only
  reduce revenue.
* **The missing RTM price forecast for 22-23 November** is filled causally from the trailing
  realised price of the same block of day, never from the missing days themselves.
* **Equivalent full cycles** = discharged energy at the battery terminals / usable capacity.

---

## Limitations

One month of data, so every trailing estimator starts cold. Market depth is assumed
infinite because the brief states that all bids clear in full. Uncertainty enters through
causal quantiles and feedback controllers rather than a scenario tree. RTM quantities are
committed on the day-ahead RTM price forecast, whose MAE is Rs 952/MWh. The sensitivity
scenarios re-optimise every 4 blocks rather than every block, which makes them less
responsive but never non-compliant.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `FileNotFoundError: data/fdre_live.csv` | the data pack is not in `data/` - see [Dataset placement](#dataset-placement) |
| `timestamp grid is not uniform 15-min` | a row is missing or duplicated in a source CSV; the loader names the first break |
| `ValueError: ... missing columns [...]` | a source CSV has different headers; map them in `config.py` |
| `no HiGHS interface available to Pyomo` | `pip install highspy`; only the cross-check test needs it, the pipeline does not |
| The run is slower than expected | raise `REOPT_EVERY_BLOCKS` to 2 or 4, or use `--no-sensitivity --no-ablation`; two cores is the tested floor |
| A dashboard page says a file has not been produced | `Source_Code/outputs/` is empty or holds only part of a run, so there is nothing to show. The dashboard now prefers any folder that contains `actual_execution.csv` (including the bundled `Outputs/`); otherwise run `python main.py`. It never fabricates data |
| `ModuleNotFoundError: No module named 'config'` from the dashboard | it was started from the wrong folder, or with `python` instead of `streamlit`. Run `streamlit run dashboard/app.py` from the project root (the folder containing `config.py`) |
| `python app.py` prints "This is a Streamlit application" | correct - Streamlit apps need the Streamlit runtime; use `streamlit run dashboard/app.py` |
| `main.py` exits non-zero | the submitted outputs carry a violation; `outputs/validation_report.csv` names the rule, the blocks and the worst error |
| The deck build fails on `deck_data.json` | run `python -c "import src.documents as d; d.export_deck_data()"` after a completed run |

---

*Prepared by Manjeet Singh, B.Tech Energy Engineering, Indian Institute of Technology Delhi
(2023ES10280). The company data pack is not redistributed; see `.gitignore`.*
