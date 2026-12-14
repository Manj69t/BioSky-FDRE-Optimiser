"""
BioSky dispatch-optimiser dashboard.

    streamlit run dashboard/app.py

Every number on every page is read from the CSV files that main.py wrote.  There
is no synthetic data and no hard-coded result anywhere in this file: if a file is
missing the page says so instead of inventing a figure.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

def _find_project_root() -> Path:
    """
    Locate the project root (the folder holding config.py) from wherever this
    file happens to sit.  The dashboard is shipped both inside the project and
    as a standalone copy in the deliverables bundle, so the root is searched for
    rather than assumed.
    """
    here = Path(__file__).resolve()
    for folder in [here.parent, *here.parents]:
        if (folder / "config.py").exists():
            return folder
        sibling = folder / "Source_Code"          # deliverables bundle layout
        if (sibling / "config.py").exists():
            return sibling
    raise SystemExit(
        "Could not find config.py.\n"
        "Run the dashboard from the project root:\n"
        "    streamlit run dashboard/app.py\n"
        "In the deliverables bundle that is the Source_Code folder."
    )


ROOT = _find_project_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402


def _find_outputs() -> Path:
    """
    The generated CSVs live in <project>/outputs after a run, and in
    deliverables/Outputs in the packaged bundle.  Use whichever exists and
    actually has results in it.
    """
    candidates = [config.OUTPUT_DIR, ROOT / "outputs", ROOT.parent / "Outputs"]
    # a folder only counts if it holds the main result file; a half-finished
    # run (or a stray CSV) must not shadow the complete results in the bundle
    for c in candidates:
        if (c / "actual_execution.csv").is_file():
            return c
    for c in candidates:
        if c.is_dir() and any(c.glob("*.csv")):
            return c
    return config.OUTPUT_DIR


OUT = _find_outputs()
NAVY, INK, INK_SOFT, GRID = "#16314f", "#191919", "#5c6b7a", "#dfe5ec"
BLUE, ORANGE, AQUA, GREEN, RED, GREY = "#257de0", "#f47230", "#00b894", "#008a17", "#ec4647", "#9aa7b4"
PEAK_BAND = "rgba(37,125,224,0.07)"

if not st.runtime.exists():                      # started with `python app.py`
    raise SystemExit(
        "This is a Streamlit application, not a plain script.\n"
        "Start it with:\n"
        f"    streamlit run {Path(__file__).name}\n"
        "from the project root (the folder containing config.py)."
    )

st.set_page_config(page_title="BioSky Dispatch Optimiser",
                   page_icon="??", layout="wide", initial_sidebar_state="expanded")

st.markdown(f"""
<style>
  .stApp {{ background:#f7f9fb; }}
  section[data-testid="stSidebar"] {{ background:{NAVY}; }}
  section[data-testid="stSidebar"] * {{ color:#eef3f9 !important; }}
  h1,h2,h3 {{ color:{NAVY} !important; font-weight:650; letter-spacing:-.01em; }}
  div[data-testid="stMetric"] {{
      background:#fff; border:1px solid {GRID}; border-radius:10px;
      padding:14px 16px; box-shadow:0 1px 2px rgba(22,49,79,.05); }}
  div[data-testid="stMetricLabel"] p {{ color:{INK_SOFT}; font-size:.78rem;
      text-transform:uppercase; letter-spacing:.04em; }}
  div[data-testid="stMetricValue"] {{ color:{NAVY}; font-size:1.5rem; }}
  .pill {{ display:inline-block; padding:3px 10px; border-radius:999px;
      font-size:.74rem; font-weight:600; }}
  .ok {{ background:#e6f6ea; color:#0a6b23; }}
  .bad {{ background:#fdeaea; color:#9c1c1c; }}
  .cap {{ color:{INK_SOFT}; font-size:.82rem; }}
  .stDataFrame {{ border:1px solid #dfe5ec; border-radius:8px; }}
</style>""", unsafe_allow_html=True)

LAYOUT = dict(
    paper_bgcolor="white", plot_bgcolor="white",
    font=dict(family="Inter, Segoe UI, system-ui, sans-serif", size=12, color=INK),
    title=dict(font=dict(size=15, color=NAVY)),
    margin=dict(l=56, r=24, t=52, b=46),
    xaxis=dict(gridcolor=GRID, zeroline=False, linecolor=GRID),
    yaxis=dict(gridcolor=GRID, zeroline=False, linecolor=GRID),
    legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(size=11)),
    hovermode="x unified",
)


def style(fig: go.Figure, height: int = 420, **kw) -> go.Figure:
    opts = {**LAYOUT, "height": height}
    for k, v in kw.items():
        if k == "title" and isinstance(v, str):          # keep the title font, set its text
            opts["title"] = {**LAYOUT["title"], "text": v}
        else:                                            # caller overrides the default
            opts[k] = v
    fig.update_layout(**opts)
    return fig


# ----------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def load_csv(name: str) -> pd.DataFrame | None:
    p = OUT / name
    if not p.exists():
        return None
    return pd.read_csv(p)


@st.cache_data(show_spinner=False)
def load_day_ahead() -> pd.DataFrame | None:
    folder = OUT / "day_ahead"
    if not folder.exists():
        return None
    files = sorted(folder.glob("day_ahead_*.csv"))
    if not files:
        return None
    return pd.concat([pd.read_csv(f) for f in files], ignore_index=True)


@st.cache_data(show_spinner=False)
def load_model(key: str, name: str) -> pd.DataFrame | None:
    p = OUT / "models" / f"model_{key}" / name
    return pd.read_csv(p) if p.exists() else None


def need(obj, what: str) -> bool:
    if obj is None or (hasattr(obj, "empty") and obj.empty):
        st.warning(f"`{what}` has not been produced yet. Run `python main.py` first.")
        return False
    return True


def rs(v: float) -> str:
    if abs(v) >= 1e7:
        return f"Rs {v / 1e7:,.2f} cr"
    if abs(v) >= 1e5:
        return f"Rs {v / 1e5:,.2f} L"
    return f"Rs {v:,.0f}"


def peak_shapes(blocks: np.ndarray, peak: np.ndarray) -> list[dict]:
    out, on, start = [], False, 0
    for i, p in enumerate(peak):
        if p and not on:
            start, on = blocks[i], True
        elif not p and on:
            out.append(dict(type="rect", xref="x", yref="paper", x0=start - .5,
                            x1=blocks[i] - .5, y0=0, y1=1, fillcolor=PEAK_BAND,
                            line_width=0, layer="below"))
            on = False
    if on:
        out.append(dict(type="rect", xref="x", yref="paper", x0=start - .5,
                        x1=blocks[-1] + .5, y0=0, y1=1, fillcolor=PEAK_BAND,
                        line_width=0, layer="below"))
    return out


# ----------------------------------------------------------------------
st.sidebar.markdown("### BioSky Energy")
st.sidebar.markdown("**Dispatch Decision Optimiser**")
st.sidebar.caption("Hybrid renewable plant with co-located BESS - FDRE contract, "
                   "IEX DAM and RTM")
PAGES = ["Executive overview", "Dispatch analysis", "Battery intelligence",
         "Market analysis", "Forecast and revisions", "Compliance and validation",
         "Model comparison"]
page = st.sidebar.radio("Section", PAGES, label_visibility="collapsed")
st.sidebar.divider()
meta = OUT / "run_metadata.json"
if meta.exists():
    import json
    m = json.loads(meta.read_text())
    st.sidebar.caption(f"Recommended model **{m.get('recommended_model')}**  \n"
                       f"{m.get('days')} days / {m.get('blocks')} blocks  \n"
                       f"pipeline {m.get('total_runtime_s')} s  \n"
                       f"solver {m.get('solver')}")
st.sidebar.caption(f"Contract {config.FDRE_CONTRACT_MW:.0f} MW at "
                   f"Rs {config.FDRE_TARIFF_RS_MWH:,.0f}/MWh  \n"
                   f"BESS {config.BESS_CAPACITY_MWH:.0f} MWh / "
                   f"{config.BESS_MAX_CHARGE_MW:.0f} MW, "
                   f"{config.BESS_EFFICIENCY:.2f} per leg")

monthly = load_csv("monthly_summary.csv")
daily = load_csv("daily_summary.csv")
execn = load_csv("actual_execution.csv")
diag = load_csv("block_diagnostics.csv")
da = load_day_ahead()
rev = load_csv("revision_log.csv")
valid = load_csv("validation_report.csv")
comp = load_csv("model_comparison.csv")
batt = load_csv("battery_performance.csv")
water = load_csv("settlement_breakdown.csv")
sens = load_csv("sensitivity_analysis.csv")
abla = load_csv("ablation_comparison.csv")


def recommended_row() -> pd.Series | None:
    if monthly is None or monthly.empty:
        return None
    if meta.exists():
        import json
        key = json.loads(meta.read_text()).get("recommended_model")
        hit = monthly[monthly["strategy"] == key]
        if len(hit):
            return hit.iloc[0]
    return monthly.sort_values("net_revenue_rs").iloc[-1]


# ======================================================================
if page == "Executive overview":
    st.title("Executive overview")
    if need(monthly, "monthly_summary.csv") and need(daily, "daily_summary.csv"):
        r = recommended_row()
        st.caption(f"Recommended strategy: **{r['strategy_name']}**")
        c = st.columns(4)
        c[0].metric("Monthly net revenue", rs(r["net_revenue_rs"]))
        c[1].metric("FDRE revenue", rs(r["fdre_revenue_rs"]))
        c[2].metric("Market, net", rs(r["market_net_revenue_rs"]))
        c[3].metric("DSM penalties", rs(-r["dsm_penalty_rs"]))
        c = st.columns(4)
        c[0].metric("Battery wear cost", rs(-r["bess_wear_cost_rs"]))
        ok = bool(r["peak_obligation_met"])
        c[1].metric("Peak supply ratio", f"{r['peak_supply_ratio'] * 100:.2f}%",
                    delta=f"{(r['peak_supply_ratio'] - config.PEAK_SUPPLY_MIN_RATIO) * 100:+.2f} pp vs 90%")
        c[2].metric("Battery equivalent cycles", f"{r['bess_equivalent_full_cycles']:.2f}")
        viol = r.get("constraint_violations")
        c[3].metric("Constraint violations", "0" if pd.isna(viol) else f"{int(viol)}")
        st.markdown(
            f"<span class='pill {'ok' if ok else 'bad'}'>"
            f"{'Peak obligation met' if ok else 'Peak obligation NOT met'}</span>&nbsp;"
            f"<span class='pill {'ok' if (pd.isna(viol) or viol == 0) else 'bad'}'>"
            f"{'Zero rule violations' if (pd.isna(viol) or viol == 0) else 'Rule violations present'}</span>",
            unsafe_allow_html=True)
        if comp is not None and "uplift_vs_baseline_pct" in comp:
            base = comp[comp["strategy"] == "A"]
            if len(base):
                up = float(r["net_revenue_rs"] - base.iloc[0]["net_revenue_rs"])
                st.metric("Improvement over the rule-based baseline", rs(up),
                          delta=f"{100 * up / abs(base.iloc[0]['net_revenue_rs']):+.2f}%")

        st.subheader("Daily revenue")
        d = daily.copy()
        mkt = (d["dam_sell_rs"] + d["rtm_sell_rs"] - d["dam_buy_rs"] - d["rtm_buy_rs"])
        fig = go.Figure()
        fig.add_bar(x=d["date"], y=d["fdre_revenue_rs"] / 1e6, name="FDRE revenue",
                    marker_color=NAVY)
        fig.add_bar(x=d["date"], y=mkt / 1e6, name="Market, net", marker_color=GREEN)
        fig.add_bar(x=d["date"], y=-d["dsm_rs"] / 1e6, name="DSM penalty", marker_color=RED)
        fig.add_bar(x=d["date"], y=-d["wear_rs"] / 1e6, name="Battery wear", marker_color=GREY)
        fig.add_scatter(x=d["date"], y=d["net_revenue_rs"] / 1e6, name="Net revenue",
                        mode="lines+markers", line=dict(color=INK, width=2.5),
                        marker=dict(size=7, line=dict(color="white", width=2)))
        fig.update_layout(barmode="relative")
        st.plotly_chart(style(fig, 430, yaxis_title="Rs million", xaxis_title="Day"),
                        use_container_width=True)

        if need(water, "settlement_breakdown.csv"):
            st.subheader("Settlement waterfall")
            w = water[water["component"] != "Net revenue"]
            net = float(water.loc[water["component"] == "Net revenue", "amount_rs"].iloc[0])
            fig = go.Figure(go.Waterfall(
                orientation="v",
                measure=["relative"] * len(w) + ["total"],
                x=list(w["component"]) + ["Net revenue"],
                y=list(w["amount_rs"] / 1e6) + [net / 1e6],
                text=[f"{v:+,.1f}" for v in w["amount_rs"] / 1e6] + [f"{net / 1e6:,.1f}"],
                textposition="outside",
                increasing=dict(marker=dict(color=GREEN)),
                decreasing=dict(marker=dict(color=RED)),
                totals=dict(marker=dict(color=NAVY)),
                connector=dict(line=dict(color=GRID))))
            st.plotly_chart(style(fig, 440, yaxis_title="Rs million"),
                            use_container_width=True)

# ======================================================================
elif page == "Dispatch analysis":
    st.title("Dispatch analysis")
    if need(execn, "actual_execution.csv") and need(da, "day_ahead/*.csv") and need(diag, "block_diagnostics.csv"):
        dates = sorted(execn["date"].unique())
        col = st.columns([2, 1, 1])
        date = col[0].selectbox("Date", dates, index=0)
        show_plan = col[1].toggle("Show day-ahead plan", value=True)
        show_locked = col[2].toggle("Show locked schedule", value=True)
        e = execn[execn["date"] == date].reset_index(drop=True)
        p = da[da["date"] == date].reset_index(drop=True)
        g = diag[diag["date"] == date].reset_index(drop=True)
        b = p["block"].to_numpy()
        shapes = peak_shapes(b, p["peak_flag"].to_numpy().astype(bool))

        k = st.columns(5)
        k[0].metric("Generation", f"{e['gen_actual'].sum() * config.DT_HOURS:,.0f} MWh")
        k[1].metric("FDRE delivered", f"{e['fdre_actual'].sum() * config.DT_HOURS:,.0f} MWh")
        k[2].metric("Purchased", f"{(e['dam_buy_actual'] + e['rtm_buy_actual']).sum() * config.DT_HOURS:,.0f} MWh")
        k[3].metric("Curtailed", f"{e['curtailed'].sum() * config.DT_HOURS:,.0f} MWh")
        k[4].metric("Net revenue", rs(e["net_revenue_rs"].sum()))

        fig = make_subplots(rows=3, cols=1, shared_xaxes=True,
                            row_heights=[.44, .30, .26], vertical_spacing=.06,
                            subplot_titles=("FDRE and generation (MW)",
                                            "Market quantities and curtailment (MW)",
                                            "Battery (% and MW)"))
        fig.add_scatter(x=b, y=g["gen_forecast"], name="Generation forecast", row=1, col=1,
                        line=dict(color=ORANGE, dash="dash", width=1.8))
        fig.add_scatter(x=b, y=e["gen_actual"], name="Generation actual", row=1, col=1,
                        line=dict(color=GREEN, width=2.2))
        if show_plan:
            fig.add_scatter(x=b, y=p["fdre_schedule"], name="FDRE day-ahead plan", row=1, col=1,
                            line=dict(color=BLUE, dash="dot", width=2))
        if show_locked:
            fig.add_scatter(x=b, y=g["sched_fdre"], name="FDRE locked", row=1, col=1,
                            line=dict(color=GREY, width=1.6))
        fig.add_scatter(x=b, y=e["fdre_actual"], name="FDRE delivered", row=1, col=1,
                        line=dict(color=NAVY, width=2.8))
        fig.add_hline(y=config.FDRE_CONTRACT_MW, line=dict(color=RED, dash="dashdot", width=1.2),
                      row=1, col=1)
        fig.add_scatter(x=b, y=e["dam_buy_actual"] + e["rtm_buy_actual"], row=2, col=1,
                        name="Purchase cleared", line=dict(color=ORANGE, width=2.2))
        if show_plan:
            fig.add_scatter(x=b, y=p["dam_buy"] + p["rtm_buy"], row=2, col=1,
                            name="Purchase planned",
                            line=dict(color=ORANGE, dash="dash", width=1.4))
        fig.add_scatter(x=b, y=e["dam_sell_actual"] + e["rtm_sell_actual"], row=2, col=1,
                        name="Sale delivered", line=dict(color=GREEN, width=2.2))
        fig.add_scatter(x=b, y=e["curtailed"], row=2, col=1, name="Curtailed",
                        line=dict(color=GREY, width=1.4))
        fig.add_bar(x=b, y=e["bess_charge_actual"], row=3, col=1, name="Charge",
                    marker_color=GREEN, opacity=.45)
        fig.add_bar(x=b, y=-e["bess_discharge_actual"], row=3, col=1, name="Discharge",
                    marker_color=ORANGE, opacity=.55)
        if show_plan:
            fig.add_scatter(x=b, y=p["bess_soc_planned"] * 100, row=3, col=1,
                            name="SoC planned", line=dict(color=BLUE, dash="dash", width=1.6))
        fig.add_scatter(x=b, y=e["bess_soc_actual"] * 100, row=3, col=1, name="SoC actual",
                        line=dict(color=NAVY, width=2.6))
        fig.update_layout(shapes=shapes, barmode="relative")
        fig.update_xaxes(title_text="Block of day", row=3, col=1)
        st.plotly_chart(style(fig, 840), use_container_width=True)
        st.caption("Shaded bands are the peak windows 05:00-07:00 and 21:00-23:00.")
        with st.expander("Block table for this day"):
            st.dataframe(e, use_container_width=True, height=320)

# ======================================================================
elif page == "Battery intelligence":
    st.title("Battery intelligence")
    if need(execn, "actual_execution.csv") and need(batt, "battery_performance.csv"):
        import json
        key = json.loads(meta.read_text()).get("recommended_model") if meta.exists() else None
        row = batt[batt["strategy"] == key] if key else batt
        row = row.iloc[0] if len(row) else batt.iloc[0]
        c = st.columns(5)
        c[0].metric("Charged", f"{row['charge_energy_mwh']:,.0f} MWh")
        c[1].metric("Discharged", f"{row['discharge_energy_mwh']:,.0f} MWh")
        c[2].metric("Throughput", f"{row['throughput_mwh']:,.0f} MWh")
        c[3].metric("Equivalent full cycles", f"{row['equivalent_full_cycles']:.2f}")
        c[4].metric("Round-trip losses", f"{row['round_trip_losses_mwh']:,.0f} MWh")
        c = st.columns(5)
        c[0].metric("Mean SoC", f"{row['soc_mean'] * 100:.1f}%")
        c[1].metric("Minimum SoC", f"{row['soc_min'] * 100:.1f}%")
        c[2].metric("Maximum SoC", f"{row['soc_max'] * 100:.1f}%")
        c[3].metric("Wear cost", rs(row["wear_cost_rs"]))
        c[4].metric("Peak-hour share of discharge", f"{row['peak_discharge_share'] * 100:.1f}%")
        st.caption(f"Charging paid an average of Rs {row.get('avg_price_when_charging_rs_mwh', 0):,.0f}/MWh "
                   f"and discharging displaced energy worth Rs "
                   f"{row.get('avg_price_when_discharging_rs_mwh', 0):,.0f}/MWh. "
                   f"Equivalent full cycles = discharged energy / usable capacity "
                   f"({config.BESS_CAPACITY_MWH:.0f} MWh). Wear cost is an ASSUMED "
                   f"Rs {config.BESS_WEAR_COST_RS_PER_MWH:,.0f}/MWh discharged, not a "
                   f"company-provided parameter.")

        x = np.arange(len(execn)) / config.BLOCKS_PER_DAY
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[.6, .4],
                            vertical_spacing=.07,
                            subplot_titles=("State of charge across the month",
                                            "Charge and discharge power"))
        fig.add_scatter(x=x, y=execn["bess_soc_actual"] * 100, row=1, col=1, name="SoC",
                        line=dict(color=NAVY, width=1.4), fill="tozeroy",
                        fillcolor="rgba(22,49,79,0.08)")
        fig.add_scatter(x=x, y=execn["bess_charge_actual"], row=2, col=1, name="Charge",
                        line=dict(color=GREEN, width=0.9), fill="tozeroy")
        fig.add_scatter(x=x, y=-execn["bess_discharge_actual"], row=2, col=1,
                        name="Discharge", line=dict(color=ORANGE, width=0.9), fill="tozeroy")
        fig.update_xaxes(title_text="Day of month", row=2, col=1)
        st.plotly_chart(style(fig, 560), use_container_width=True)

        if diag is not None:
            st.subheader("What the optimiser thought a stored MWh was worth")
            price = np.minimum(diag["dam_price"], diag["rtm_price"])
            fig = go.Figure()
            fig.add_scatter(x=price, y=diag["water_value_rs_mwh"], mode="markers",
                            marker=dict(size=4, color=BLUE, opacity=.3), name="Blocks")
            fig.add_hline(y=config.FDRE_TARIFF_RS_MWH, line=dict(color=NAVY, dash="dash"),
                          annotation_text="FDRE tariff")
            st.plotly_chart(style(fig, 400, xaxis_title="Cheaper market price in the block (Rs/MWh)",
                                  yaxis_title="Water value (Rs per MWh of SoC)",
                                  hovermode="closest"), use_container_width=True)
            st.caption("The water value is the marginal value of stored energy that the "
                       "rolling optimiser computed at the start of each block, by finite "
                       "difference on the opening state of charge. It is what the execution "
                       "stage prices the battery against, and it is the direct answer to the "
                       "bonus question: energy is kept whenever its future value beats the "
                       "margin available now.")
        st.subheader("Optimised against greedy battery operation")
        if batt is not None and len(batt) > 1:
            cols = ["strategy", "charge_energy_mwh", "discharge_energy_mwh",
                    "equivalent_full_cycles", "round_trip_losses_mwh", "soc_mean",
                    "peak_discharge_share", "wear_cost_rs"]
            st.dataframe(batt[[c for c in cols if c in batt.columns]].round(3),
                         use_container_width=True)

# ======================================================================
elif page == "Market analysis":
    st.title("Market analysis")
    if need(diag, "block_diagnostics.csv"):
        d = diag.copy()
        c = st.columns(4)
        c[0].metric("Mean DAM actual", f"Rs {d['dam_price'].mean():,.0f}/MWh")
        c[1].metric("Mean RTM actual", f"Rs {d['rtm_price'].mean():,.0f}/MWh")
        buy_mwh = (d["sched_dam_buy"] + d["sched_rtm_buy"]).sum() * config.DT_HOURS
        cost = (d["dam_buy_rs"] + d["rtm_buy_rs"]).sum()
        c[2].metric("Average price paid", f"Rs {cost / max(buy_mwh, 1e-9):,.0f}/MWh")
        c[3].metric("FDRE tariff", f"Rs {config.FDRE_TARIFF_RS_MWH:,.0f}/MWh")
        st.caption("The spread between the average price paid and the FDRE tariff is the "
                   "margin the optimiser harvests by buying market energy into unused "
                   "contract headroom.")
        hour = (d["block"] - 1) // (60 // config.TIME_BLOCK_MIN)
        prof = d.assign(hour=hour).groupby("hour")[["dam_price", "rtm_price",
                                                    "dam_forecast"]].mean()
        fig = go.Figure()
        fig.add_scatter(x=prof.index, y=prof["dam_price"], name="DAM actual",
                        line=dict(color=BLUE, width=2.4))
        fig.add_scatter(x=prof.index, y=prof["rtm_price"], name="RTM actual",
                        line=dict(color=AQUA, width=2.4))
        fig.add_scatter(x=prof.index, y=prof["dam_forecast"], name="DAM forecast",
                        line=dict(color=ORANGE, width=1.6, dash="dash"))
        fig.add_hline(y=config.FDRE_TARIFF_RS_MWH, line=dict(color=NAVY, dash="dash"),
                      annotation_text="FDRE tariff")
        for h0, h1 in config.PEAK_HOURS:
            fig.add_vrect(x0=h0, x1=h1, fillcolor=PEAK_BAND, line_width=0, layer="below")
        st.plotly_chart(style(fig, 400, xaxis_title="Hour of day",
                              yaxis_title="Rs/MWh"), use_container_width=True)

        colL, colR = st.columns(2)
        fig = go.Figure()
        for name, col, c_ in (("DAM", "dam_price", BLUE), ("RTM", "rtm_price", AQUA)):
            s = np.sort(d[col].to_numpy())[::-1]
            fig.add_scatter(x=100 * np.arange(len(s)) / len(s), y=s, name=name,
                            line=dict(color=c_, width=2.2))
        fig.add_hline(y=config.FDRE_TARIFF_RS_MWH, line=dict(color=NAVY, dash="dash"))
        colL.plotly_chart(style(fig, 380, title="Price duration curves",
                                xaxis_title="% of blocks at or above",
                                yaxis_title="Rs/MWh"), use_container_width=True)
        fig = go.Figure()
        fig.add_scatter(x=d["dam_price"], y=d["sched_dam_buy"], mode="markers",
                        marker=dict(size=4, color=ORANGE, opacity=.35), name="DAM buy")
        fig.add_scatter(x=d["dam_price"], y=d["sched_dam_sell"], mode="markers",
                        marker=dict(size=4, color=GREEN, opacity=.5), name="DAM sell")
        fig.add_vline(x=config.FDRE_TARIFF_RS_MWH, line=dict(color=NAVY, dash="dash"))
        colR.plotly_chart(style(fig, 380, title="Quantity against price",
                                xaxis_title="DAM actual price (Rs/MWh)",
                                yaxis_title="MW", hovermode="closest"),
                          use_container_width=True)

# ======================================================================
elif page == "Forecast and revisions":
    st.title("Forecast and revision analysis")
    fe = load_csv("forecast_evaluation.csv")
    ra = load_csv("revision_analysis.csv")
    if need(diag, "block_diagnostics.csv"):
        res = (diag["gen_actual"] - diag["gen_forecast"]).to_numpy()
        c = st.columns(4)
        c[0].metric("Generation MAE", f"{np.abs(res).mean():.2f} MW")
        c[1].metric("Generation bias", f"{res.mean():+.2f} MW")
        c[2].metric("Generation RMSE", f"{np.sqrt((res ** 2).mean()):.2f} MW")
        c[3].metric("Revisions logged", f"{0 if rev is None else len(rev):,}")
        colL, colR = st.columns(2)
        fig = go.Figure(go.Histogram(x=res, nbinsx=50, marker_color=BLUE))
        fig.add_vline(x=res.mean(), line=dict(color=RED, width=2),
                      annotation_text=f"bias {res.mean():+.1f} MW")
        colL.plotly_chart(style(fig, 380, title="Generation forecast residuals",
                                xaxis_title="Actual - forecast (MW)",
                                yaxis_title="Blocks", hovermode="closest"),
                          use_container_width=True)
        r0 = res - res.mean()
        v = float(np.var(r0))
        lags = np.arange(1, 25)
        acf = [float(np.mean(r0[:-k] * r0[k:]) / v) for k in lags]
        fig = go.Figure(go.Bar(x=lags, y=acf, marker_color=AQUA))
        fig.add_vline(x=config.RTM_LOCK_BLOCKS, line=dict(color=RED, dash="dash"),
                      annotation_text="6-block gate")
        colR.plotly_chart(style(fig, 380, title="Residual autocorrelation",
                                xaxis_title="Lag (blocks)", yaxis_title="Correlation"),
                          use_container_width=True)
        st.caption("The residual is still correlated at the six-block gate, which is why "
                   "carrying the most recent residual forward into the revision has value.")
        if fe is not None:
            st.subheader("Forecast accuracy")
            st.dataframe(fe, use_container_width=True)
        if rev is not None and len(rev):
            st.subheader("Revisions")
            colL, colR = st.columns([1, 1])
            per_item = rev.groupby("item").size().reset_index(name="revisions")
            fig = go.Figure(go.Bar(x=per_item["item"], y=per_item["revisions"],
                                   marker_color=NAVY))
            colL.plotly_chart(style(fig, 340, title="Revisions by item",
                                    yaxis_title="Rows"), use_container_width=True)
            lead = rev["target_block"] - rev["decision_block"]
            fig = go.Figure(go.Histogram(x=lead, nbinsx=40, marker_color=BLUE))
            fig.add_vline(x=config.FDRE_LOCK_BLOCKS, line=dict(color=RED, dash="dash"),
                          annotation_text="lock")
            colR.plotly_chart(style(fig, 340, title="Revision lead time",
                                    xaxis_title="target - decision (blocks)",
                                    yaxis_title="Rows", hovermode="closest"),
                              use_container_width=True)
            if ra is not None:
                st.dataframe(ra, use_container_width=True)
            with st.expander("Revision log"):
                st.dataframe(rev, use_container_width=True, height=360)
            st.download_button("Download revision_log.csv",
                               rev.to_csv(index=False).encode(),
                               "revision_log.csv", "text/csv")

# ======================================================================
elif page == "Compliance and validation":
    st.title("Compliance and validation")
    if need(valid, "validation_report.csv"):
        total = int(valid["violations"].sum())
        c = st.columns(3)
        c[0].metric("Checks run", f"{len(valid)}")
        c[1].metric("Total violations", f"{total}")
        c[2].metric("Blocks examined", f"{int(valid['blocks_checked'].sum()):,}")
        st.markdown(f"<span class='pill {'ok' if total == 0 else 'bad'}'>"
                    f"{'All checks pass' if total == 0 else f'{total} violations'}"
                    f"</span>", unsafe_allow_html=True)
        st.dataframe(valid, use_container_width=True, height=560)
        st.caption("The validator re-reads the written CSV files and re-derives every "
                   "obligation, the DSM penalty and the revenue independently of the "
                   "optimiser, and it replays the day-ahead files plus the revision log "
                   "to confirm they reconstruct the schedule that execution settled against.")
        if execn is not None and diag is not None:
            dt = config.DT_HOURS
            pk = diag["peak_flag"].to_numpy().astype(bool)
            deliv = np.cumsum(np.where(pk, execn["fdre_actual"].to_numpy() * dt, 0.0))
            contract = np.cumsum(np.where(pk, config.FDRE_CONTRACT_MW * dt, 0.0))
            ratio = np.divide(deliv, contract, out=np.zeros_like(deliv), where=contract > 0)
            fig = go.Figure()
            fig.add_scatter(x=np.arange(len(ratio)) / config.BLOCKS_PER_DAY, y=100 * ratio,
                            name="Cumulative peak supply", line=dict(color=NAVY, width=2.4))
            fig.add_hline(y=100 * config.PEAK_SUPPLY_MIN_RATIO,
                          line=dict(color=RED, dash="dash"),
                          annotation_text="obligation 90%")
            fig.update_yaxes(range=[70, 110])
            st.plotly_chart(style(fig, 380, title="Monthly peak-supply obligation tracking",
                                  xaxis_title="Day of month",
                                  yaxis_title="% of contracted peak energy"),
                            use_container_width=True)
        st.subheader("Download the submission files")
        cols = st.columns(3)
        for i, (label, frame) in enumerate([
                ("actual_execution.csv", execn), ("revision_log.csv", rev),
                ("daily_summary.csv", daily), ("monthly_summary.csv", monthly),
                ("validation_report.csv", valid), ("model_comparison.csv", comp)]):
            if frame is not None:
                cols[i % 3].download_button(f"Download {label}",
                                            frame.to_csv(index=False).encode(),
                                            label, "text/csv", key=f"dl{i}")
        if da is not None:
            st.download_button("Download all day-ahead schedules (concatenated)",
                               da.to_csv(index=False).encode(),
                               "day_ahead_all_days.csv", "text/csv")

# ======================================================================
elif page == "Model comparison":
    st.title("Model comparison")
    if need(comp, "model_comparison.csv"):
        show = ["strategy", "strategy_name", "net_revenue_rs", "fdre_revenue_rs",
                "market_net_revenue_rs", "dsm_penalty_rs", "bess_wear_cost_rs",
                "peak_supply_ratio", "bess_equivalent_full_cycles", "curtailed_mwh",
                "constraint_violations", "runtime_s"]
        if "uplift_vs_baseline_pct" in comp:
            show.append("uplift_vs_baseline_pct")
        st.dataframe(comp[[c for c in show if c in comp.columns]].round(3),
                     use_container_width=True)
        colL, colR = st.columns(2)
        fig = go.Figure(go.Bar(x=comp["strategy"], y=comp["net_revenue_rs"] / 1e6,
                               marker_color=[NAVY if s == "C" else BLUE if s == "B" else ORANGE
                                             for s in comp["strategy"]],
                               text=[f"{v:,.1f}" for v in comp["net_revenue_rs"] / 1e6],
                               textposition="outside"))
        colL.plotly_chart(style(fig, 400, title="Monthly net revenue",
                                yaxis_title="Rs million"), use_container_width=True)
        fig = go.Figure()
        fig.add_bar(x=comp["strategy"], y=comp["dsm_penalty_rs"] / 1e6, name="DSM penalty",
                    marker_color=RED)
        fig.add_bar(x=comp["strategy"], y=comp["bess_wear_cost_rs"] / 1e6,
                    name="Battery wear", marker_color=GREY)
        colR.plotly_chart(style(fig, 400, title="Penalties and wear",
                                yaxis_title="Rs million", barmode="group"),
                          use_container_width=True)
        if abla is not None:
            st.subheader("Ablation: what each piece of forecast intelligence contributes")
            cols = ["variant", "net_revenue_rs", "dsm_penalty_rs", "peak_supply_ratio",
                    "curtailed_mwh", "constraint_violations"]
            st.dataframe(abla[[c for c in cols if c in abla.columns]].round(3),
                         use_container_width=True)
            st.caption("Each row is a full month-long simulation under identical data "
                       "availability, market rules and initial conditions.")
        if sens is not None:
            st.subheader("Sensitivity analysis")
            st.caption("Hypothetical scenarios. The official submission case is the "
                       "'base case' row of each group and is never modified.")
            param = st.selectbox("Parameter", sorted(sens["parameter"].unique()))
            s = sens[sens["parameter"] == param]
            fig = go.Figure(go.Bar(x=s["scenario"], y=s["net_revenue_rs"] / 1e6,
                                   marker_color=NAVY,
                                   text=[f"{v:,.1f}" for v in s["net_revenue_rs"] / 1e6],
                                   textposition="outside"))
            st.plotly_chart(style(fig, 400, yaxis_title="Rs million"),
                            use_container_width=True)
            st.dataframe(s.round(3), use_container_width=True)
