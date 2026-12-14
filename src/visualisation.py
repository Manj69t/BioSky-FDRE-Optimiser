"""
Static, high-resolution figures (matplotlib).  The interactive versions live in
the Streamlit dashboard; these are the ones embedded in the presentation and the
report.

Colour roles are fixed once here and reused everywhere, so the same quantity is
always the same colour across the figures, the deck and the dashboard.  The
series palette is a validated colourblind-safe set; navy and white carry the
frame (titles, axes, background) to match the house style of the deck.
"""
from __future__ import annotations

import logging
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import FuncFormatter

import config

log = logging.getLogger(__name__)

NAVY = "#16314f"
INK = "#191919"
INK_SOFT = "#5c6b7a"
GRID = "#dfe5ec"
SURFACE = "#ffffff"
C_BLUE = "#257de0"
C_ORANGE = "#f47230"
C_AQUA = "#00b894"
C_GREEN = "#008a17"
C_RED = "#ec4647"
C_GREY = "#9aa7b4"
PEAK_BAND = "#eef3f9"

ROLE = {
    "fdre": NAVY, "fdre_actual": NAVY, "fdre_plan": C_BLUE,
    "dam": C_BLUE, "rtm": C_AQUA, "buy": C_ORANGE, "sell": C_GREEN,
    "charge": C_GREEN, "discharge": C_ORANGE, "soc": NAVY,
    "penalty": C_RED, "wear": C_GREY, "curtail": C_GREY,
    "generation": C_GREEN, "forecast": C_ORANGE,
}

plt.rcParams.update({
    "figure.dpi": 140, "savefig.dpi": 200, "savefig.bbox": "tight",
    "font.size": 9.5, "axes.titlesize": 11.5, "axes.titleweight": "semibold",
    "axes.labelsize": 9.5, "axes.edgecolor": GRID, "axes.labelcolor": INK,
    "axes.titlecolor": NAVY, "text.color": INK,
    "xtick.color": INK_SOFT, "ytick.color": INK_SOFT,
    "xtick.labelsize": 8.5, "ytick.labelsize": 8.5,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.7,
    "grid.alpha": 0.9, "legend.frameon": False, "legend.fontsize": 8.5,
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE,
    "axes.spines.top": False, "axes.spines.right": False,
    "lines.linewidth": 2.0, "lines.solid_capstyle": "round",
})

_CR = FuncFormatter(lambda v, _: f"{v / 1e7:,.1f}" if abs(v) >= 1e6 else f"{v:,.0f}")
_MN = FuncFormatter(lambda v, _: f"{v / 1e6:,.1f}")


def _shade_peak(ax, blocks: np.ndarray, peak: np.ndarray) -> None:
    """Shade the peak windows of a within-day axis."""
    on = False
    start = 0
    for i, p in enumerate(peak):
        if p and not on:
            start, on = blocks[i], True
        elif not p and on:
            ax.axvspan(start - 0.5, blocks[i] - 0.5, color=PEAK_BAND, zorder=0, lw=0)
            on = False
    if on:
        ax.axvspan(start - 0.5, blocks[-1] + 0.5, color=PEAK_BAND, zorder=0, lw=0)


def _save(fig, path: Path) -> Path:
    fig.savefig(path)
    plt.close(fig)
    log.debug("figure %s", path.name)
    return path


# ----------------------------------------------------------------------
def fig_day_dispatch(result, df: pd.DataFrame, day_index: int, fig_dir: Path) -> Path:
    """Mandatory visualisation 1: one day, planned vs actual, with SoC beneath."""
    lo = day_index * config.BLOCKS_PER_DAY
    hi = lo + config.BLOCKS_PER_DAY
    e = result.execution.iloc[lo:hi].reset_index(drop=True)
    d = result.diagnostics.iloc[lo:hi].reset_index(drop=True)
    plan = result.day_ahead[day_index].reset_index(drop=True)
    date = plan["date"].iloc[0]
    b = plan["block"].to_numpy()
    peak = plan["peak_flag"].to_numpy().astype(bool)

    fig, axes = plt.subplots(3, 1, figsize=(11.5, 9.2), sharex=True,
                             gridspec_kw={"height_ratios": [2.1, 1.5, 1.1], "hspace": 0.18})
    ax = axes[0]
    _shade_peak(ax, b, peak)
    ax.plot(b, d["gen_forecast"], color=ROLE["forecast"], ls="--", lw=1.6,
            label="Generation forecast")
    ax.plot(b, e["gen_actual"], color=ROLE["generation"], lw=2.0, label="Generation actual")
    ax.plot(b, plan["fdre_schedule"], color=ROLE["fdre_plan"], ls=":", lw=2.0,
            label="FDRE day-ahead plan")
    ax.plot(b, d["sched_fdre"], color=C_GREY, lw=1.4, label="FDRE locked after revisions")
    ax.plot(b, e["fdre_actual"], color=ROLE["fdre_actual"], lw=2.4, label="FDRE delivered")
    ax.axhline(config.FDRE_CONTRACT_MW, color=C_RED, lw=1.2, ls="-.",
               label=f"Contract {config.FDRE_CONTRACT_MW:.0f} MW")
    ax.set_ylabel("MW")
    ax.set_title(f"Dispatch on {date}  -  planned against actual  (shaded = peak windows)")
    top = max(float(e["gen_actual"].max()), config.FDRE_CONTRACT_MW,
              float(d["gen_forecast"].max()))
    ax.set_ylim(0, top * 1.42)
    ax.legend(ncol=3, loc="upper left", fontsize=8, framealpha=0.0)

    ax = axes[1]
    _shade_peak(ax, b, peak)
    ax.plot(b, plan["dam_buy"] + plan["rtm_buy"], color=ROLE["buy"], ls="--", lw=1.5,
            label="Market purchase, planned")
    ax.plot(b, e["dam_buy_actual"] + e["rtm_buy_actual"], color=ROLE["buy"], lw=2.2,
            label="Market purchase, cleared")
    ax.plot(b, plan["dam_sell"] + plan["rtm_sell"], color=ROLE["sell"], ls="--", lw=1.5,
            label="Market sale, planned")
    ax.plot(b, e["dam_sell_actual"] + e["rtm_sell_actual"], color=ROLE["sell"], lw=2.2,
            label="Market sale, delivered")
    ax.plot(b, e["curtailed"], color=ROLE["curtail"], lw=1.3, label="Curtailed")
    ax.set_ylabel("MW")
    ax.set_title("Market quantities and curtailment")
    mq = max(1.0, float(max((e["dam_buy_actual"] + e["rtm_buy_actual"]).max(),
                            (plan["dam_buy"] + plan["rtm_buy"]).max(),
                            e["curtailed"].max())))
    ax.set_ylim(0, mq * 1.45)
    ax.legend(ncol=3, loc="upper left", fontsize=8, framealpha=0.0)

    ax = axes[2]
    _shade_peak(ax, b, peak)
    ax.plot(b, plan["bess_soc_planned"] * 100, color=C_BLUE, ls="--", lw=1.6,
            label="SoC planned")
    ax.plot(b, e["bess_soc_actual"] * 100, color=ROLE["soc"], lw=2.4, label="SoC actual")
    ax2 = ax.twiny()
    ax2.set_xticks([])
    ax.bar(b, e["bess_charge_actual"], color=ROLE["charge"], width=0.8, alpha=0.35,
           label="Charge (MW)")
    ax.bar(b, -e["bess_discharge_actual"], color=ROLE["discharge"], width=0.8, alpha=0.45,
           label="Discharge (MW)")
    ax.set_ylabel("% / MW")
    ax.set_xlabel("Block of day (15-minute blocks)")
    ax.set_title("Battery state of charge and power")
    ax.set_ylim(-config.BESS_MAX_DISCHARGE_MW * 2.6, 118)
    ax.legend(ncol=4, loc="lower left", fontsize=8, framealpha=0.0)
    ax.set_xlim(0.5, config.BLOCKS_PER_DAY + 0.5)
    return _save(fig, fig_dir / f"fig01_day_dispatch_{date}.png")


def fig_daily_revenue(daily: pd.DataFrame, fig_dir: Path) -> Path:
    """Mandatory visualisation 2: daily net revenue split by component."""
    fig, ax = plt.subplots(figsize=(11.5, 4.6))
    x = np.arange(len(daily))
    fdre = daily["fdre_revenue_rs"].to_numpy()
    mkt = (daily["dam_sell_rs"] + daily["rtm_sell_rs"]
           - daily["dam_buy_rs"] - daily["rtm_buy_rs"]).to_numpy()
    pen = -daily["dsm_rs"].to_numpy()
    wear = -daily["wear_rs"].to_numpy()
    ax.bar(x, fdre / 1e6, color=NAVY, width=0.74, label="FDRE revenue")
    neg = mkt < 0
    ax.bar(x[~neg], mkt[~neg] / 1e6, bottom=fdre[~neg] / 1e6, color=C_GREEN, width=0.74,
           label="Market, net positive")
    ax.bar(x[neg], mkt[neg] / 1e6, color=C_ORANGE, width=0.74, label="Market, net cost")
    ax.bar(x, pen / 1e6, color=C_RED, width=0.74, label="DSM penalty")
    ax.bar(x, wear / 1e6, bottom=pen / 1e6, color=C_GREY, width=0.74, label="Battery wear")
    ax.plot(x, daily["net_revenue_rs"].to_numpy() / 1e6, color=INK, lw=2.0, marker="o",
            ms=4.5, mfc=SURFACE, mew=1.6, label="Net revenue")
    ax.set_xticks(x[::2])
    ax.set_xticklabels([str(s)[-5:] for s in daily["date"]][::2], rotation=0)
    ax.axhline(0, color=INK_SOFT, lw=0.9)
    ax.set_ylabel("Rs million")
    ax.set_xlabel("Day")
    ax.set_title("Daily net revenue, split into FDRE, market and penalties")
    ax.legend(ncol=6, loc="upper center", bbox_to_anchor=(0.5, -0.17))
    return _save(fig, fig_dir / "fig02_daily_revenue.png")


def fig_waterfall(breakdown: pd.DataFrame, fig_dir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    comp = breakdown[breakdown["component"] != "Net revenue"].reset_index(drop=True)
    net = float(breakdown.loc[breakdown["component"] == "Net revenue", "amount_rs"].iloc[0])
    vals = comp["amount_rs"].to_numpy() / 1e6
    starts = np.concatenate([[0.0], np.cumsum(vals)[:-1]])
    colours = [C_GREEN if v >= 0 else C_RED for v in vals]
    colours[0] = NAVY
    x = np.arange(len(vals))
    ax.bar(x, vals, bottom=starts, color=colours, width=0.68)
    for xi, (s, v) in enumerate(zip(starts, vals)):
        ax.text(xi, s + v + (0.6 if v >= 0 else -1.8), f"{v:+,.1f}",
                ha="center", va="bottom" if v >= 0 else "top", fontsize=8, color=INK)
    ax.bar([len(vals)], [net / 1e6], color=NAVY, width=0.68)
    ax.text(len(vals), net / 1e6 + 0.6, f"{net / 1e6:,.1f}", ha="center", fontsize=8.5,
            color=NAVY, fontweight="bold")
    ax.set_xticks(np.arange(len(vals) + 1))
    ax.set_xticklabels(list(comp["component"]) + ["Net revenue"], rotation=28, ha="right")
    ax.axhline(0, color=INK_SOFT, lw=0.9)
    ax.set_ylabel("Rs million")
    ax.set_title("Monthly settlement waterfall")
    return _save(fig, fig_dir / "fig03_revenue_waterfall.png")


def fig_soc_month(result, df: pd.DataFrame, fig_dir: Path) -> Path:
    e = result.execution
    fig, axes = plt.subplots(2, 1, figsize=(11.5, 5.4), sharex=True,
                             gridspec_kw={"height_ratios": [1.6, 1.0], "hspace": 0.12})
    x = np.arange(len(e)) / config.BLOCKS_PER_DAY
    axes[0].plot(x, e["bess_soc_actual"] * 100, color=NAVY, lw=1.3)
    axes[0].fill_between(x, 0, e["bess_soc_actual"] * 100, color=NAVY, alpha=0.08)
    axes[0].set_ylabel("SoC (%)")
    axes[0].set_ylim(0, 103)
    axes[0].set_title("Battery state of charge across the month (SoC carries over between days)")
    axes[1].fill_between(x, 0, e["bess_charge_actual"], color=C_GREEN, lw=0, label="Charge")
    axes[1].fill_between(x, 0, -e["bess_discharge_actual"], color=C_ORANGE, lw=0,
                         label="Discharge")
    axes[1].set_ylabel("MW")
    axes[1].set_xlabel("Day of month")
    axes[1].legend(ncol=2, loc="upper right")
    return _save(fig, fig_dir / "fig04_soc_month.png")


def fig_forecast_quality(df: pd.DataFrame, fig_dir: Path) -> Path:
    res = (df["gen_act"] - df["gen_fc"]).to_numpy()
    hours = df["ts"].dt.hour.to_numpy()
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.8))
    axes[0].scatter(df["gen_fc"], df["gen_act"], s=6, alpha=0.35, color=C_BLUE, lw=0)
    lim = [0, max(df["gen_fc"].max(), df["gen_act"].max()) * 1.03]
    axes[0].plot(lim, lim, color=INK_SOFT, lw=1.2, ls="--")
    axes[0].set_xlabel("Forecast (MW)")
    axes[0].set_ylabel("Actual (MW)")
    axes[0].set_title("Generation forecast against actual")
    axes[1].hist(res, bins=46, color=C_BLUE, alpha=0.85)
    axes[1].axvline(0, color=INK_SOFT, lw=1.1)
    axes[1].axvline(res.mean(), color=C_RED, lw=1.6,
                    label=f"bias {res.mean():+.1f} MW")
    axes[1].set_xlabel("Actual - forecast (MW)")
    axes[1].set_ylabel("Blocks")
    axes[1].set_title("Forecast residual distribution")
    axes[1].legend()
    r = res - res.mean()
    v = float(np.var(r))
    lags = np.arange(1, 25)
    acf = [float(np.mean(r[:-k] * r[k:]) / v) for k in lags]
    axes[2].bar(lags, acf, color=C_AQUA, width=0.72)
    axes[2].axvline(config.RTM_LOCK_BLOCKS, color=C_RED, lw=1.4, ls="--",
                    label=f"{config.RTM_LOCK_BLOCKS}-block gate")
    axes[2].set_xlabel("Lag (blocks)")
    axes[2].set_ylabel("Autocorrelation")
    axes[2].set_title("Residual autocorrelation")
    axes[2].legend()
    return _save(fig, fig_dir / "fig05_forecast_quality.png")


def fig_prices(df: pd.DataFrame, fig_dir: Path) -> Path:
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.8))
    d = df.copy()
    d["hour"] = d["ts"].dt.hour
    h = d.groupby("hour")[["dam_act", "rtm_act"]].mean()
    axes[0].plot(h.index, h["dam_act"], color=C_BLUE, marker="o", ms=3.5, label="DAM actual")
    axes[0].plot(h.index, h["rtm_act"], color=C_AQUA, marker="o", ms=3.5, label="RTM actual")
    axes[0].axhline(config.FDRE_TARIFF_RS_MWH, color=NAVY, ls="--", lw=1.4,
                    label="FDRE tariff")
    for h0, h1 in config.PEAK_HOURS:
        axes[0].axvspan(h0, h1, color=PEAK_BAND, zorder=0, lw=0)
    axes[0].set_xlabel("Hour of day")
    axes[0].set_ylabel("Rs/MWh")
    axes[0].set_title("Average price shape (shaded = peak)")
    axes[0].legend()
    for name, col, c in (("DAM", "dam_act", C_BLUE), ("RTM", "rtm_act", C_AQUA)):
        s = np.sort(df[col].to_numpy())[::-1]
        axes[1].plot(100 * np.arange(len(s)) / len(s), s, color=c, label=name)
    axes[1].axhline(config.FDRE_TARIFF_RS_MWH, color=NAVY, ls="--", lw=1.4,
                    label="FDRE tariff")
    axes[1].set_xlabel("% of blocks at or above")
    axes[1].set_ylabel("Rs/MWh")
    axes[1].set_title("Price duration curves")
    axes[1].legend()
    axes[2].scatter(df["dam_fc"], df["dam_act"], s=6, alpha=0.3, color=C_BLUE, lw=0,
                    label="DAM")
    axes[2].scatter(df["rtm_fc"], df["rtm_act"], s=6, alpha=0.3, color=C_ORANGE, lw=0,
                    label="RTM")
    lim = [0, 10200]
    axes[2].plot(lim, lim, color=INK_SOFT, lw=1.1, ls="--")
    axes[2].set_xlabel("Forecast (Rs/MWh)")
    axes[2].set_ylabel("Actual (Rs/MWh)")
    axes[2].set_title("Price forecast against actual")
    axes[2].legend()
    return _save(fig, fig_dir / "fig06_prices.png")


def fig_peak_compliance(results: dict, df: pd.DataFrame, fig_dir: Path) -> Path:
    dt = config.DT_HOURS
    peak = df["peak_flag"].to_numpy().astype(bool)
    contract = np.cumsum(np.where(peak, config.FDRE_CONTRACT_MW * dt, 0.0))
    fig, ax = plt.subplots(figsize=(10.5, 4.4))
    x = np.arange(len(df)) / config.BLOCKS_PER_DAY
    colours = {"A": C_ORANGE, "B": C_BLUE, "C": NAVY}
    for k, r in results.items():
        deliv = np.cumsum(np.where(peak, r.execution["fdre_actual"].to_numpy() * dt, 0.0))
        ratio = np.divide(deliv, contract, out=np.zeros_like(deliv), where=contract > 0)
        ax.plot(x, 100 * ratio, lw=2.0, color=colours.get(k, C_AQUA),
                label=f"Model {k}  (final {100 * ratio[-1]:.2f}%)")
    ax.axhline(100 * config.PEAK_SUPPLY_MIN_RATIO, color=C_RED, ls="--", lw=1.6,
               label="Obligation 90%")
    ax.set_ylim(70, 110)
    ax.set_xlabel("Day of month")
    ax.set_ylabel("Cumulative peak supply (% of contracted peak energy)")
    ax.set_title("Monthly peak-supply obligation tracking")
    ax.legend(loc="lower right")
    return _save(fig, fig_dir / "fig07_peak_compliance.png")


def fig_model_comparison(comparison: pd.DataFrame, fig_dir: Path) -> Path:
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.9))
    keys = comparison["strategy"].tolist()
    x = np.arange(len(keys))
    cols = [{"A": C_ORANGE, "B": C_BLUE, "C": NAVY}.get(k, C_AQUA) for k in keys]
    axes[0].bar(x, comparison["net_revenue_rs"] / 1e6, color=cols, width=0.6)
    for xi, v in zip(x, comparison["net_revenue_rs"] / 1e6):
        axes[0].text(xi, v, f"{v:,.1f}", ha="center", va="bottom", fontsize=8.5, color=INK)
    axes[0].set_xticks(x)
    axes[0].set_xticklabels([f"Model {k}" for k in keys])
    axes[0].set_ylabel("Rs million")
    axes[0].set_title("Monthly net revenue")
    axes[1].bar(x - 0.2, comparison["dsm_penalty_rs"] / 1e6, width=0.38, color=C_RED,
                label="DSM penalty")
    axes[1].bar(x + 0.2, comparison["bess_wear_cost_rs"] / 1e6, width=0.38, color=C_GREY,
                label="Battery wear")
    axes[1].set_xticks(x)
    axes[1].set_xticklabels([f"Model {k}" for k in keys])
    axes[1].set_ylabel("Rs million")
    axes[1].set_title("Penalties and wear")
    axes[1].legend()
    axes[2].bar(x, comparison["bess_equivalent_full_cycles"], color=cols, width=0.6)
    for xi, v in zip(x, comparison["bess_equivalent_full_cycles"]):
        axes[2].text(xi, v, f"{v:,.1f}", ha="center", va="bottom", fontsize=8.5, color=INK)
    axes[2].set_xticks(x)
    axes[2].set_xticklabels([f"Model {k}" for k in keys])
    axes[2].set_ylabel("Equivalent full cycles")
    axes[2].set_title("Battery utilisation")
    return _save(fig, fig_dir / "fig08_model_comparison.png")


def fig_battery_economics(result, fig_dir: Path) -> Path:
    d = result.diagnostics
    e = result.execution
    price = np.minimum(d["dam_price"], d["rtm_price"]).to_numpy()
    ch = e["bess_charge_actual"].to_numpy()
    ds = e["bess_discharge_actual"].to_numpy()
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.9))
    bins = np.arange(0, 10500, 500)
    axes[0].hist(price[ch > 1e-6], bins=bins, color=C_GREEN, alpha=0.85, label="Charging")
    axes[0].hist(price[ds > 1e-6], bins=bins, color=C_ORANGE, alpha=0.7, label="Discharging")
    axes[0].axvline(config.FDRE_TARIFF_RS_MWH, color=NAVY, ls="--", lw=1.4,
                    label="FDRE tariff")
    axes[0].set_xlabel("Cheaper market price in the block (Rs/MWh)")
    axes[0].set_ylabel("Blocks")
    axes[0].set_title("The battery charges cheap and discharges dear")
    axes[0].legend()
    axes[1].scatter(price, d["water_value_rs_mwh"], s=5, alpha=0.25, color=C_BLUE, lw=0)
    axes[1].set_xlabel("Market price (Rs/MWh)")
    axes[1].set_ylabel("Water value of stored energy (Rs/MWh of SoC)")
    axes[1].set_title("What the optimiser thinks a stored MWh is worth")
    hours = d["block"].to_numpy()
    prof = pd.DataFrame({"block": hours, "ch": ch, "ds": ds}).groupby("block").mean()
    axes[2].fill_between(prof.index, 0, prof["ch"], color=C_GREEN, lw=0, label="Charge")
    axes[2].fill_between(prof.index, 0, -prof["ds"], color=C_ORANGE, lw=0, label="Discharge")
    for pb in (config.PEAK_BLOCKS[0], config.PEAK_BLOCKS[8]):
        axes[2].axvspan(pb - 0.5, pb + 7.5, color=PEAK_BAND, zorder=0, lw=0)
    axes[2].set_xlabel("Block of day")
    axes[2].set_ylabel("Average MW")
    axes[2].set_title("Average battery profile (shaded = peak)")
    axes[2].legend()
    return _save(fig, fig_dir / "fig09_battery_economics.png")


def fig_sensitivity(sens: pd.DataFrame, fig_dir: Path) -> Path:
    base = sens.loc[sens["scenario"].str.contains("base case"), "net_revenue_rs"]
    if not len(base):
        return fig_dir / "fig10_sensitivity.png"
    b = float(base.iloc[0])
    rows = sens[~sens["scenario"].str.contains("base case")].copy()
    rows["delta"] = (rows["net_revenue_rs"] - b) / 1e6
    rows["label"] = rows["parameter"] + ": " + rows["scenario"]
    rows = rows.reindex(rows["delta"].abs().sort_values().index)
    fig, ax = plt.subplots(figsize=(10.0, max(4.0, 0.33 * len(rows))))
    cols = [C_GREEN if v >= 0 else C_RED for v in rows["delta"]]
    ax.barh(np.arange(len(rows)), rows["delta"], color=cols, height=0.68)
    ax.set_yticks(np.arange(len(rows)))
    ax.set_yticklabels(rows["label"], fontsize=8)
    ax.axvline(0, color=INK_SOFT, lw=1.0)
    ax.set_xlabel("Change in monthly net revenue against the base case (Rs million)")
    ax.set_title("Sensitivity of the result to the open parameters")
    ax.grid(axis="y", visible=False)
    return _save(fig, fig_dir / "fig10_sensitivity.png")


def fig_energy_flow(result, fig_dir: Path) -> Path:
    """Where every MWh of the month came from and went to."""
    dt = config.DT_HOURS
    e = result.execution
    gen = float((e["gen_actual"] * dt).sum())
    ch = float((e["bess_charge_actual"] * dt).sum())
    ds = float((e["bess_discharge_actual"] * dt).sum())
    sells = float(((e["dam_sell_actual"] + e["rtm_sell_actual"]) * dt).sum())
    curt = float((e["curtailed"] * dt).sum())
    buys = float(((e["dam_buy_actual"] + e["rtm_buy_actual"]) * dt).sum())
    fdre = float((e["fdre_actual"] * dt).sum())
    gen_fdre = gen - ch - sells - curt
    src = [("Generation to FDRE", gen_fdre, C_GREEN), ("Battery discharge", ds, C_ORANGE),
           ("Market purchases", buys, C_BLUE)]
    use = [("Generation to FDRE", gen_fdre, C_GREEN), ("Battery charging", ch, C_AQUA),
           ("Market sales", sells, NAVY), ("Curtailed", curt, C_GREY)]
    fig, axes = plt.subplots(1, 2, figsize=(11.0, 4.2))
    for ax, data, title, total in (
            (axes[0], use, f"Generation of {gen:,.0f} MWh, by destination", gen),
            (axes[1], src, f"FDRE delivery of {fdre:,.0f} MWh, by source", fdre)):
        labels = [d[0] for d in data]
        vals = [d[1] for d in data]
        cols = [d[2] for d in data]
        y = np.arange(len(vals))
        ax.barh(y, vals, color=cols, height=0.62)
        for yi, v in zip(y, vals):
            ax.text(v, yi, f"  {v:,.0f} MWh ({100 * v / total:.1f}%)", va="center",
                    fontsize=8.0, color=INK, clip_on=False)
        ax.set_yticks(y)
        ax.set_yticklabels(labels)
        ax.invert_yaxis()
        ax.set_xlim(0, max(vals) * 1.62)
        ax.set_xlabel("MWh")
        ax.set_title(title)
        ax.grid(axis="y", visible=False)
    return _save(fig, fig_dir / "fig11_energy_flow.png")


def build_all(df: pd.DataFrame, results: dict, rec_key: str, out_dir: Path,
              fig_dir: Path) -> list[Path]:
    from src import reporting
    fig_dir = Path(fig_dir)
    fig_dir.mkdir(parents=True, exist_ok=True)
    rec = results[rec_key]
    daily = reporting.daily_summary(rec.diagnostics, rec.execution)
    made = []
    # the most informative day: the one with the largest forecast error
    err = (rec.diagnostics.assign(e=lambda x: (x.gen_actual - x.gen_forecast).abs())
           .groupby("date")["e"].mean())
    busiest = int(np.argmax(err.to_numpy()))
    for day in sorted({0, busiest}):
        made.append(fig_day_dispatch(rec, df, day, fig_dir))
    made.append(fig_daily_revenue(daily, fig_dir))
    made.append(fig_waterfall(reporting.settlement_breakdown(rec.diagnostics), fig_dir))
    made.append(fig_soc_month(rec, df, fig_dir))
    made.append(fig_forecast_quality(df, fig_dir))
    made.append(fig_prices(df, fig_dir))
    made.append(fig_peak_compliance(results, df, fig_dir))
    summaries = [reporting.monthly_summary(r) for r in results.values()]
    made.append(fig_model_comparison(reporting.model_comparison(summaries), fig_dir))
    made.append(fig_battery_economics(rec, fig_dir))
    made.append(fig_energy_flow(rec, fig_dir))
    sens_path = Path(out_dir) / "sensitivity_analysis.csv"
    if sens_path.exists():
        made.append(fig_sensitivity(pd.read_csv(sens_path), fig_dir))
    log.info("%d figures written to %s", len(made), fig_dir)
    return made
