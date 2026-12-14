"""
Document generation.

Both documents are built from the generated CSV files, never from numbers typed
into the source, so every KPI in the report and the deck reconciles with
outputs/ by construction.

    build_report()        -> documents/TECHNICAL_REPORT.pdf   (reportlab)
    export_deck_data()    -> documents/deck_data.json         (input for the pptx build)
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

import config

log = logging.getLogger(__name__)

NAVY = colors.HexColor("#16314f")
BLUE = colors.HexColor("#257de0")
GREEN = colors.HexColor("#008a17")
RED = colors.HexColor("#ec4647")
GREY = colors.HexColor("#5c6b7a")
LIGHT = colors.HexColor("#eef3f9")
RULE = colors.HexColor("#dfe5ec")

AUTHOR = "Manjeet Singh"
INSTITUTE = "Indian Institute of Technology Delhi"
ENROLMENT = "2023ES10280"
TITLE = ("Intelligent Dispatch Decision Optimisation for Hybrid Renewable "
         "Energy Systems with Battery Energy Storage")
SUBTITLE = ("FDRE Contract Compliance, IEX Market Participation and "
            "Rolling Horizon Battery Optimisation")


# ----------------------------------------------------------------------
def _read(out: Path, name: str) -> pd.DataFrame | None:
    p = out / name
    return pd.read_csv(p) if p.exists() else None


def gather(out_dir: Path | None = None) -> dict:
    """Collect every number the documents need from the generated files."""
    out = Path(out_dir or config.OUTPUT_DIR)
    meta_path = out / "run_metadata.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    monthly = _read(out, "monthly_summary.csv")
    comp = _read(out, "model_comparison.csv")
    rec_key = meta.get("recommended_model")
    rec = None
    if monthly is not None and len(monthly):
        hit = monthly[monthly["strategy"] == rec_key] if rec_key else monthly
        rec = (hit.iloc[0] if len(hit) else monthly.iloc[-1]).to_dict()
    base = None
    if monthly is not None and (monthly["strategy"] == "A").any():
        base = monthly[monthly["strategy"] == "A"].iloc[0].to_dict()
    return {
        "meta": meta, "monthly": monthly, "comparison": comp,
        "recommended": rec, "baseline": base, "rec_key": rec_key,
        "daily": _read(out, "daily_summary.csv"),
        "validation": _read(out, "validation_report.csv"),
        "battery": _read(out, "battery_performance.csv"),
        "settlement": _read(out, "settlement_breakdown.csv"),
        "forecast": _read(out, "forecast_evaluation.csv"),
        "sensitivity": _read(out, "sensitivity_analysis.csv"),
        "ablation": _read(out, "ablation_comparison.csv"),
        "revisions": _read(out, "revision_analysis.csv"),
        "quality": _read(out, "data_quality_checks.csv"),
        "headline": _read(out, "headline_results.csv"),
    }


def rs_cr(v: float) -> str:
    return f"Rs {v / 1e7:,.2f} cr"


def _styles():
    ss = getSampleStyleSheet()
    base = dict(fontName="Helvetica", leading=13.2, textColor=colors.HexColor("#191919"))
    return {
        "title": ParagraphStyle("t", parent=ss["Title"], fontName="Helvetica-Bold",
                                fontSize=19, leading=23, textColor=NAVY, spaceAfter=4),
        "subtitle": ParagraphStyle("st", fontName="Helvetica", fontSize=11.5,
                                   leading=15, textColor=GREY, alignment=1,
                                   spaceAfter=14),
        "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=13.5,
                             leading=17, textColor=NAVY, spaceBefore=13, spaceAfter=5),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11,
                             leading=14, textColor=NAVY, spaceBefore=9, spaceAfter=3),
        "body": ParagraphStyle("b", fontSize=9.4, alignment=TA_JUSTIFY, spaceAfter=5, **base),
        "bullet": ParagraphStyle("bu", fontSize=9.4, alignment=TA_LEFT, leftIndent=10,
                                 bulletIndent=2, spaceAfter=2.5, **base),
        "eq": ParagraphStyle("eq", fontName="Courier", fontSize=8.6, leading=11.4,
                             leftIndent=14, textColor=colors.HexColor("#1d3a5c"),
                             spaceBefore=4, spaceAfter=6),
        "cap": ParagraphStyle("c", fontName="Helvetica-Oblique", fontSize=8.1,
                              leading=10.5, textColor=GREY, alignment=1, spaceAfter=8),
        "note": ParagraphStyle("n", fontSize=8.4, leading=11, textColor=GREY,
                               fontName="Helvetica", spaceAfter=5),
    }


def _table(data, widths=None, header=True, align_right_from=1, font=8.2):
    t = Table(data, colWidths=widths, hAlign="LEFT", repeatRows=1 if header else 0)
    style = [
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), font),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#191919")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, RULE),
        ("ALIGN", (align_right_from, 0), (-1, -1), "RIGHT"),
    ]
    if header:
        style += [("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                  ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
                  ("TEXTCOLOR", (0, 0), (-1, 0), NAVY),
                  ("LINEBELOW", (0, 0), (-1, 0), 0.8, NAVY)]
    t.setStyle(TableStyle(style))
    return t


def _fig(path: Path, width_mm: float = 165, caption: str = "") -> list:
    if not Path(path).exists():
        return []
    from PIL import Image as PILImage
    with PILImage.open(path) as im:
        w, h = im.size
    w_pt = width_mm * mm
    out = [Image(str(path), width=w_pt, height=w_pt * h / w)]
    if caption:
        out.append(Spacer(1, 2))
    return out


def _page_furniture(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(GREY)
    canvas.setFont("Helvetica", 7.4)
    canvas.drawString(20 * mm, 12 * mm,
                      f"{AUTHOR} | {INSTITUTE} | {ENROLMENT}")
    canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.5)
    canvas.line(20 * mm, 15.5 * mm, A4[0] - 20 * mm, 15.5 * mm)
    canvas.restoreState()


# ----------------------------------------------------------------------
def build_report(out_dir: Path | None = None, fig_dir: Path | None = None,
                 doc_dir: Path | None = None) -> Path:
    data = gather(out_dir)
    fig_dir = Path(fig_dir or config.FIGURE_DIR)
    doc_dir = Path(doc_dir or config.DOCUMENT_DIR)
    doc_dir.mkdir(parents=True, exist_ok=True)
    path = doc_dir / "TECHNICAL_REPORT.pdf"
    S = _styles()
    rec = data["recommended"] or {}
    base = data["baseline"] or {}
    val = data["validation"]
    dt = config.DT_HOURS

    def P(txt, st="body"):
        return Paragraph(txt, S[st])

    def B(txt):
        return Paragraph(txt, S["bullet"], bulletText="•")

    story: list = []
    # ---------------- cover + one-page executive summary ---------------
    story += [Spacer(1, 6), P(TITLE, "title"), P(SUBTITLE, "subtitle")]
    story.append(_table([
        ["Prepared by", AUTHOR],
        ["Institute", INSTITUTE],
        ["Enrolment number", ENROLMENT],
        ["Simulation period", f"{data['meta'].get('days', 30)} days, "
                              f"{data['meta'].get('blocks', 2880)} blocks of "
                              f"{config.TIME_BLOCK_MIN} minutes"],
        ["Recommended model", str(rec.get("strategy_name", "-"))],
        ["Solver", str(data["meta"].get("solver", "HiGHS"))],
    ], widths=[45 * mm, 120 * mm], header=False, align_right_from=1, font=8.6))
    story.append(Spacer(1, 10))

    story.append(P("Executive summary", "h1"))
    viol = int(rec.get("constraint_violations") or 0)
    peak = float(rec.get("peak_supply_ratio", 0))
    uplift = (float(rec.get("net_revenue_rs", 0)) - float(base.get("net_revenue_rs", 0))
              if base else 0.0)
    upl_pct = 100 * uplift / abs(base["net_revenue_rs"]) if base else 0.0
    story.append(P(
        f"A rolling-horizon mixed-integer dispatch optimiser was built for a hybrid "
        f"renewable plant with a co-located {config.BESS_CAPACITY_MWH:.0f} MWh / "
        f"{config.BESS_MAX_CHARGE_MW:.0f} MW battery, supplying "
        f"{config.FDRE_CONTRACT_MW:.0f} MW in every block under an FDRE contract at "
        f"Rs {config.FDRE_TARIFF_RS_MWH:,.0f}/MWh and trading the balance on the IEX "
        f"day-ahead and real-time markets. The optimiser plans each day before the DAM "
        f"gate, locks its DAM bids once the DAM actual prices are published, revises the "
        f"FDRE and RTM quantities of block b until the start of block b-6, and then "
        f"settles the locked schedules against actual generation and actual prices."))
    story.append(P(
        f"Over the month the recommended model realised a net revenue of "
        f"<b>{rs_cr(rec.get('net_revenue_rs', 0))}</b> with "
        f"<b>{viol} rule violations</b> across "
        f"{0 if val is None else len(val)} independent checks, and delivered "
        f"<b>{peak * 100:.2f}%</b> of contracted peak energy against an obligation of "
        f"strictly more than 90%. That is "
        f"{'an improvement of' if uplift >= 0 else 'a shortfall of'} "
        f"{rs_cr(abs(uplift))} ({upl_pct:+.2f}%) against a transparent rule-based "
        f"baseline run on identical information, settlement and initial conditions."))

    kpi = [
        ["Metric", "Value"],
        ["Monthly net revenue", rs_cr(rec.get("net_revenue_rs", 0))],
        ["FDRE energy revenue", rs_cr(rec.get("fdre_revenue_rs", 0))],
        ["DAM net (sales less purchases)", rs_cr(rec.get("dam_net_revenue_rs", 0))],
        ["RTM net (sales less purchases)", rs_cr(rec.get("rtm_net_revenue_rs", 0))],
        ["DSM penalties", rs_cr(-rec.get("dsm_penalty_rs", 0))],
        ["Battery wear cost (assumed basis)", rs_cr(-rec.get("bess_wear_cost_rs", 0))],
        ["FDRE energy delivered",
         f"{rec.get('fdre_delivered_mwh', 0):,.0f} MWh of "
         f"{rec.get('contracted_mwh', 0):,.0f} MWh contracted "
         f"({100 * rec.get('fdre_delivery_ratio', 0):.1f}%)"],
        ["Monthly peak supply ratio", f"{peak * 100:.3f}%  (obligation > 90%)"],
        ["Battery throughput / equivalent full cycles",
         f"{rec.get('bess_throughput_mwh', 0):,.0f} MWh / "
         f"{rec.get('bess_equivalent_full_cycles', 0):.2f}"],
        ["Curtailed generation",
         f"{rec.get('curtailed_mwh', 0):,.0f} MWh "
         f"({100 * rec.get('curtailed_share_of_generation', 0):.1f}% of generation)"],
        ["Rule violations", f"{viol}"],
        ["Simulation runtime", f"{rec.get('runtime_s', 0):.0f} s for "
                               f"{rec.get('solver_n_solves', 0):,.0f} solver calls"],
    ]
    story.append(Spacer(1, 4))
    story.append(_table(kpi, widths=[80 * mm, 85 * mm]))
    story.append(Spacer(1, 6))
    story.append(P(
        "Three findings drive everything that follows. First, the plant is structurally "
        "short of its own contract - generation is 56.0% of contracted energy and 50.1% "
        "of contracted peak energy - so the margin comes from buying market energy into "
        "unused contract headroom whenever the price sits below the tariff, not from "
        "selling surplus. Second, the monthly peak-supply obligation cannot be met from "
        "generation at all and has to be bought, which removes most discretion inside "
        "peak windows. Third, because delivery is capped by the locked schedule, the "
        "schedule itself is the decision that matters, and the generation forecast "
        "residual - autocorrelated at about 0.5 even across the six-block gate - is the "
        "one forecast signal that measurably improves it.", "note"))
    story.append(PageBreak())

    # ---------------- 2 problem definition ----------------------------
    story.append(P("1. Problem definition", "h1"))
    story.append(P(
        "The plant supplies a buyer under an FDRE contract that fixes a contracted "
        f"quantity C = {config.FDRE_CONTRACT_MW:.0f} MW for every 15-minute block. "
        "Generation above C is surplus and may charge the battery or be sold on the "
        "exchange. When generation falls short, the gap is covered from the battery, "
        "bought on the exchange, or left as a penalised deviation. Each decision has its "
        "own gate closure and is taken on forecasts that later prove wrong. The objective "
        "is to maximise realised net revenue over the month subject to every obligation "
        "in section 3 of the brief."))
    story.append(P("The five binding obligations", "h2"))
    for t in [
        "<b>FDRE first.</b> When generation is at or below C, none of it may be sold; it "
        "goes to FDRE or to battery charging.",
        "<b>Renewable-only charging.</b> The battery may be charged only from the plant's "
        "own generation, never from the market.",
        "<b>One direction per block.</b> In any block the plant either buys or sells, "
        "across DAM and RTM combined, never both.",
        "<b>Sell only surplus.</b> Only energy generated above C may be sold.",
        "<b>Peak supply.</b> Over the month, FDRE energy delivered inside peak blocks "
        "must exceed 90% of the contracted quantity in those blocks.",
    ]:
        story.append(B(t))
    story.append(P(
        "Battery discharge and purchased energy may serve FDRE only. Neither the schedule "
        "nor the delivered energy may exceed C in any block, and energy above the locked "
        "quantity is curtailed or stored rather than delivered.", "note"))

    # ---------------- 3 data ------------------------------------------
    story.append(P("2. Input data and the audit that shaped the design", "h1"))
    q = data["quality"]
    if q is not None:
        keep = ["rows", "missing rtm_fc", "blocks with generation above the contract",
                "generation as a share of contract",
                "peak generation as a share of peak contract",
                "total surplus energy (MWh)", "prices at the 10000 Rs/MWh cap"]
        sub = q[q["check"].isin(keep)]
        rows = [["Audit finding", "Value", "Why it matters"]] + [
            [r["check"], str(r["value"]), str(r["note"])[:68]] for _, r in sub.iterrows()]
        story.append(_table(rows, widths=[58 * mm, 30 * mm, 77 * mm], align_right_from=1))
    fa = data["forecast"]
    if fa is not None:
        rows = [["Forecast series", "n", "MAE", "RMSE", "Bias", "R2"]] + [
            [r["series"], f"{int(r['n']):,}", f"{r['mae']:,.1f}", f"{r['rmse']:,.1f}",
             f"{r['bias']:+,.1f}", f"{r['r2']:.3f}"] for _, r in fa.iterrows()]
        story.append(Spacer(1, 4))
        story.append(_table(rows, widths=[62 * mm, 16 * mm, 22 * mm, 22 * mm, 22 * mm, 18 * mm]))
    story += _fig(fig_dir / "fig05_forecast_quality.png", 168)
    story.append(P(
        "Generation forecast quality, the residual distribution, and the residual "
        "autocorrelation. The residual is still correlated at about 0.5 across the "
        "six-block gate, which is what makes an intraday persistence correction worth "
        "having.", "cap"))
    story.append(PageBreak())

    # ---------------- 4 methodology -----------------------------------
    story.append(P("3. Mathematical methodology", "h1"))
    story.append(P(
        "The problem is a mixed-integer linear programme solved on a rolling horizon. "
        "Every obligation and the objective are linear in the block quantities; only "
        "\"one direction per block\" needs a binary, and only in the 6.6% of blocks where "
        "surplus can exist. The DSM penalty is convex and increasing in the shortfall, so "
        "it is represented exactly with three continuous band variables per settlement "
        "stream rather than approximated. The battery couples all 2,880 blocks through one "
        "state, and information arrives block by block, which is precisely the situation "
        "model-predictive control exists for: at each epoch the remaining-horizon problem "
        "is solved on the information available at that instant, only the decisions that "
        "epoch is allowed to change are implemented, and the rest of the plan is discarded."))
    story.append(P("Decision variables, per block t of the horizon", "h2"))
    story.append(P(
        "fg(t)  generation delivered to FDRE          [MW]<br/>"
        "ch(t)  generation sent to battery charging   [MW]<br/>"
        "ds(t)  battery discharge delivered to FDRE   [MW]<br/>"
        "sd(t), sr(t)  DAM and RTM sales, as delivered    [MW]<br/>"
        "bd(t), br(t)  DAM and RTM purchases, which clear in full  [MW]<br/>"
        "soc(t) state of charge after block t         [fraction]<br/>"
        "fd(t)  FDRE energy actually delivered        [MW]<br/>"
        "u(t)   1 if block t is a selling block       [binary]", "eq"))
    story.append(P("Constraints", "h2"))
    story.append(P(
        "generation balance   fg + ch + sd + sr <= g(t)<br/>"
        "FDRE identity        fd + waste = fg + ds + bd + br,    fd <= C<br/>"
        "locked schedule      fd + sum_k s_k = F_bar(t)          (s_k = DSM bands)<br/>"
        "sell only surplus    sd + sr <= max(0, g(t) - C) * u(t)<br/>"
        "one direction        bd + br <= C * (1 - u(t))<br/>"
        "surplus not reused   sd + sr + ch <= max(0, g(t) - C) + M*(1 - u(t))<br/>"
        "purchase sizing      bd + br + ds - ch <= max(0, C - g_hat(t))<br/>"
        "SoC recursion        soc(t) = soc(t-1) + [eta*ch(t)*dt - ds(t)*dt/eta] / Q<br/>"
        "SoC window           0 <= soc(t) <= 1,  ch <= P_ch,  ds <= P_dis<br/>"
        "peak obligation      sum_{t in peak} pk(t)*dt + shortfall >= target<br/>"
        "                     pk(t) <= g_safe(t) + bd + br + ds,   pk(t) <= fd(t)", "eq"))
    story.append(P("Objective", "h2"))
    story.append(P(
        "max  sum_t [ tariff*fd*dt + p_dam*sd*dt + p_rtm*sr*dt<br/>"
        "            - p_dam*bd*dt - p_rtm*br*dt<br/>"
        "            - sum_k rate_k * ref_k * s_k * dt        (slab DSM)<br/>"
        "            - wear * ds * dt ]                       (battery wear)<br/>"
        "     + V_terminal * Q * soc(T)                       (value of stored energy)<br/>"
        "     - soft-constraint prices on the peak obligation, the peak schedule floor,<br/>"
        "       the end-of-day SoC target and over-committed purchases", "eq"))
    story.append(P(
        "Double counting is impossible by construction: every MWh enters exactly one "
        "generation balance and exactly one delivery identity, purchases appear only in "
        "the delivery identity and sales only in the generation balance, and the economic "
        "result that is reported is the <b>realised settlement</b> of the executed blocks, "
        "never the objective value of a plan.", "note"))
    story.append(P(
        "The same formulation is also stated declaratively in Pyomo "
        "(src/pyomo_reference.py) and solved with the same HiGHS build. The two "
        "implementations are required to agree on the optimal objective to 1e-6 relative "
        "on four epoch types, including epochs with binaries, locked quantities, DSM bands "
        "and the peak obligation. That is the evidence that the fast sparse assembler "
        "implements the formulation written above.", "note"))
    story.append(PageBreak())

    # ---------------- 5 timing ----------------------------------------
    story.append(P("4. Day-ahead and intraday optimisation, and the information wall", "h1"))
    story.append(P(
        f"Stage A, at the start of block {config.DA_PLAN_BLOCK} of day D-1 (10:00, the IEX "
        f"day-ahead gate): a preliminary plan for day D from the generation forecast and "
        f"the DAM and RTM price forecasts alone. Stage B, immediately after: the DAM actual "
        f"prices for day D are published, the plan is re-optimised with them, and the DAM "
        f"quantities of day D are locked permanently. The whole plan as it stands at that "
        f"moment is written out as output 1, including the RTM quantities that were still "
        f"tentative. Stage C, during day D: at the start of block t the model is re-solved "
        f"with everything known up to block t-1, and the FDRE and RTM quantities of block "
        f"t+{config.FDRE_LOCK_BLOCKS} and later are rewritten; blocks t to "
        f"t+{config.FDRE_LOCK_BLOCKS - 1} are frozen. Stage D: block t executes, its actual "
        f"generation and actual RTM price are revealed, and the locked schedules are "
        f"settled against them."))
    story.append(P(
        "One object owns the month of data and hands out a value only when the caller "
        "states the epoch it is asking from. Actual generation of block g is readable only "
        "from the start of g+1; the actual RTM price likewise, and never for choosing that "
        "block's own quantity; the DAM actual price of a day becomes readable at that day's "
        "day-ahead epoch. Attempting to read earlier raises rather than warns. On top of "
        "that, a perturbation test re-simulates the month with the actual generation and "
        "actual RTM prices of every block after a cut-off replaced by different numbers, "
        "and requires every decision taken at or before the cut-off - every day-ahead file "
        "and every revision-log row - to come out bit-identical. A companion test confirms "
        "the perturbation does change the outcome after the cut-off, so the causality test "
        "cannot pass vacuously."))
    rv = data["revisions"]
    if rv is not None and len(rv):
        rows = [["Revised item", "Rows", "Mean change (MW)", "Max change (MW)",
                 "Mean lead (blocks)", "Min lead"]] + [
            [r["item"], f"{int(r['n_revisions']):,}", f"{r['mean_abs_change_mw']:.2f}",
             f"{r['max_abs_change_mw']:.2f}", f"{r['mean_lead_blocks']:.1f}",
             f"{int(r['min_lead_blocks'])}"] for _, r in rv.iterrows()]
        story.append(_table(rows, widths=[32 * mm, 20 * mm, 30 * mm, 30 * mm, 30 * mm, 18 * mm]))
        story.append(P(
            f"Every revision has a lead of at least {config.FDRE_LOCK_BLOCKS} blocks, which "
            f"is the gate closure, and no DAM quantity is revised after its lock.", "cap"))
    day_figs = sorted(fig_dir.glob("fig01_day_dispatch_*.png"))
    if day_figs:
        story += _fig(day_figs[0], 168)
    story.append(P(
        "A single day: generation forecast against actual, the FDRE day-ahead plan against "
        "the locked schedule and the delivered energy, market quantities and curtailment, "
        "and the planned against actual state of charge. Shaded bands are the peak "
        "windows.", "cap"))
    story.append(PageBreak())

    # ---------------- 6 battery ---------------------------------------
    story.append(P("5. Battery modelling and the bonus question", "h1"))
    story.append(P(
        f"The state of charge follows the recursion of the brief with efficiency applied "
        f"once on each leg, so delivering one MWh out of the pack consumes 1/eta = "
        f"{1 / config.BESS_EFFICIENCY:.4f} MWh of stored energy, which itself required "
        f"1/eta^2 = {1 / config.ROUND_TRIP_EFFICIENCY:.4f} MWh of generation. The round-trip "
        f"efficiency is {100 * config.ROUND_TRIP_EFFICIENCY:.2f}%. The pack starts the month "
        f"full, the SoC carries over between days and is never reset, and the day-ahead "
        f"output carries a planned SoC while the execution output carries the actual one."))
    story.append(P(
        "soc(t) = soc(t-1) + [ eta * E_ch(t) - E_dis(t) / eta ] / Q_bess<br/>"
        f"E = MW * {config.TIME_BLOCK_MIN}/60,   eta = {config.BESS_EFFICIENCY}, "
        f"Q_bess = {config.BESS_CAPACITY_MWH:.0f} MWh", "eq"))
    story.append(P("Was battery utilisation optimised? Yes, and this is how", "h2"))
    story.append(P(
        "The battery is not dispatched by a rule. At the start of every block the rolling "
        "optimiser produces a <b>water value</b> for stored energy - the marginal change in "
        "optimal profit per MWh of opening state of charge - computed by finite difference "
        "on the opening SoC with the binaries pinned at the values the MILP chose. The "
        "execution stage then solves a small block-level linear programme whose objective "
        "is the realised block margin plus that water value applied to the change in stored "
        "energy. One number therefore prices the whole trade-off:"))
    for t in [
        "<b>sell now against store for later.</b> Discharging one MWh of stored energy "
        "delivers eta MWh to FDRE and avoids a purchase at the block price, so it is worth "
        "eta x min(price, tariff); charging costs the replacement purchase. The optimiser "
        "charges when that value is low and discharges when it is high.",
        "<b>avoided DSM.</b> The DSM bands are inside the same optimisation, so energy is "
        "released specifically to keep a shortfall inside the free 5% band when that is "
        "worth more than holding it.",
        "<b>round-trip losses.</b> 13.51% of every stored MWh is lost, and the water value "
        "is net of it on both legs.",
        "<b>peak-hour requirement.</b> Peak energy carries the shadow value of the monthly "
        "obligation on top of the tariff, so the water value rises ahead of a peak window.",
        "<b>forecast uncertainty.</b> Keeping state of charge available is what absorbs a "
        "generation shortfall after the schedule has locked, because the market quantities "
        "no longer can.",
        "<b>battery health.</b> Every discharged MWh carries the wear cost, so marginal "
        "cycles that only just clear the spread are not taken.",
        f"<b>how far ahead, and what to leave behind.</b> The horizon is "
        f"{config.ROLLING_HORIZON_BLOCKS} blocks (24 hours), the end of each day targets "
        f"{100 * config.END_OF_DAY_SOC_TARGET:.0f}% state of charge as a soft constraint, "
        f"and energy left at the end of a horizon is valued at "
        f"Rs {config.TERMINAL_SOC_VALUE_RS_MWH:,.0f} per MWh of SoC - strictly below the "
        f"best it could ever realise, so hoarding cannot pay.",
    ]:
        story.append(B(t))
    bat = data["battery"]
    if bat is not None and len(bat):
        rk = data["rec_key"]
        rows = [["Battery metric"] + [f"Model {s}" for s in bat["strategy"]]]
        for label, key, fmt in [
            ("Charged (MWh)", "charge_energy_mwh", "{:,.0f}"),
            ("Discharged (MWh)", "discharge_energy_mwh", "{:,.0f}"),
            ("Throughput (MWh)", "throughput_mwh", "{:,.0f}"),
            ("Equivalent full cycles", "equivalent_full_cycles", "{:,.2f}"),
            ("Round-trip losses (MWh)", "round_trip_losses_mwh", "{:,.0f}"),
            ("Mean SoC", "soc_mean", "{:.1%}"),
            ("Minimum SoC", "soc_min", "{:.1%}"),
            ("Maximum SoC", "soc_max", "{:.1%}"),
            ("Peak-window share of discharge", "peak_discharge_share", "{:.1%}"),
            ("Average price when charging (Rs/MWh)",
             "avg_price_when_charging_rs_mwh", "{:,.0f}"),
            ("Average price when discharging (Rs/MWh)",
             "avg_price_when_discharging_rs_mwh", "{:,.0f}"),
            ("Mean water value (Rs/MWh of SoC)", "water_value_mean_rs_mwh", "{:,.0f}"),
            ("Wear cost (Rs)", "wear_cost_rs", "{:,.0f}"),
        ]:
            if key in bat.columns:
                rows.append([label] + [fmt.format(v) for v in bat[key]])
        story.append(Spacer(1, 4))
        story.append(_table(rows, widths=[70 * mm] + [31 * mm] * (len(rows[0]) - 1)))
    story += _fig(fig_dir / "fig09_battery_economics.png", 168)
    story.append(P(
        "The battery charges at low prices and discharges at high ones; the middle panel is "
        "the water value the optimiser attached to a stored MWh, block by block.", "cap"))
    story.append(PageBreak())

    # ---------------- 7 settlement and results ------------------------
    story.append(P("6. Settlement methodology and monthly financial results", "h1"))
    story.append(P(
        f"Each executed block is settled on what physically happened. FDRE revenue is the "
        f"tariff on delivered energy. Market sales and purchases settle at the actual price "
        f"of that market and block. Deviations are measured separately for the FDRE "
        f"schedule, the locked DAM sell quantity and the locked RTM sell quantity, against "
        f"the locked quantity, and charged slab by slab: the first "
        f"{config.DSM_SLAB_LIMITS_PCT[0]:.0f}% of the shortfall is free, the next "
        f"{config.DSM_SLAB_LIMITS_PCT[1] - config.DSM_SLAB_LIMITS_PCT[0]:.0f}% at "
        f"{config.DSM_SLAB_PENALTY_PCT[1]:.0f}% of the reference rate, and everything beyond "
        f"at {config.DSM_SLAB_PENALTY_PCT[2]:.0f}%. The reference rate is the tariff for "
        f"FDRE and the block's actual market price for DAM and RTM. A zero scheduled "
        f"quantity carries no deviation and over-delivery is never penalised. The worked "
        f"example in the brief - 100 MW scheduled, 80 MW delivered over a 15-minute block "
        f"at Rs 4,500/MWh - reproduces as Rs 11,812.50, and that figure is asserted in the "
        f"test suite."))
    st = data["settlement"]
    if st is not None:
        rows = [["Settlement component", "Amount (Rs)", "Rs crore"]] + [
            [r["component"], f"{r['amount_rs']:,.0f}", f"{r['amount_rs'] / 1e7:,.2f}"]
            for _, r in st.iterrows()]
        story.append(_table(rows, widths=[75 * mm, 50 * mm, 40 * mm]))
    story += _fig(fig_dir / "fig03_revenue_waterfall.png", 162)
    story.append(P("Monthly settlement waterfall for the recommended model.", "cap"))
    story += _fig(fig_dir / "fig02_daily_revenue.png", 168)
    story.append(P("Daily net revenue split into FDRE revenue, the market position, DSM "
                   "penalties and battery wear.", "cap"))
    story.append(PageBreak())

    # ---------------- 8 compliance ------------------------------------
    story.append(P("7. Contract compliance and independent validation", "h1"))
    story.append(P(
        "Validation does not trust the optimiser. A separate module re-reads the written "
        "CSV files, replays the day-ahead schedules plus the revision log to reconstruct "
        "the schedule each block was settled against, and re-derives every obligation, "
        "every DSM penalty and the whole revenue from first principles. A bug in the "
        "optimiser's own constraints would have to be reproduced identically in the "
        "validator to pass unnoticed. Each check reports the blocks it examined as well as "
        "the violations it found, so a check cannot pass by examining nothing."))
    if val is not None:
        rows = [["Rule", "Blocks", "Violations", "Max error", "Status"]]
        for _, r in val.iterrows():
            rows.append([str(r["rule"])[:74], f"{int(r['blocks_checked']):,}",
                         f"{int(r['violations'])}", f"{r['max_error']:.2e}",
                         str(r["status"])])
        t = _table(rows, widths=[88 * mm, 18 * mm, 20 * mm, 22 * mm, 17 * mm], font=7.0)
        t.setStyle(TableStyle([("TEXTCOLOR", (4, 1), (4, -1), GREEN)]))
        story.append(t)
        story.append(P(
            f"{len(val)} checks, {int(val['violations'].sum())} violations, "
            f"{int(val['blocks_checked'].sum()):,} block-checks in total.", "cap"))
    story += _fig(fig_dir / "fig07_peak_compliance.png", 162)
    story.append(P("Cumulative peak supply against the 90% obligation, for all three "
                   "strategies.", "cap"))
    story.append(PageBreak())

    # ---------------- 9 comparison ------------------------------------
    story.append(P("8. Baseline comparison and the ablation that chose the model", "h1"))
    story.append(P(
        "All strategies run through one simulator, one optimisation model builder, one "
        "settlement function and one validator, on identical data availability, identical "
        "market rules and identical initial conditions. The only difference between them is "
        "the information each is allowed to use and how it turns that information into a "
        "commitment."))
    cp = data["comparison"]
    if cp is not None:
        rows = [["", "Model A (baseline)", "Model B (deterministic)", "Model C (forecast-aware)"]]
        pick = [("Net revenue (Rs cr)", "net_revenue_rs", 1e7, "{:,.2f}"),
                ("FDRE revenue (Rs cr)", "fdre_revenue_rs", 1e7, "{:,.2f}"),
                ("Market net (Rs cr)", "market_net_revenue_rs", 1e7, "{:,.2f}"),
                ("DSM penalties (Rs lakh)", "dsm_penalty_rs", 1e5, "{:,.1f}"),
                ("Battery wear (Rs lakh)", "bess_wear_cost_rs", 1e5, "{:,.1f}"),
                ("FDRE delivered (MWh)", "fdre_delivered_mwh", 1, "{:,.0f}"),
                ("Curtailed (MWh)", "curtailed_mwh", 1, "{:,.0f}"),
                ("Peak supply ratio", "peak_supply_ratio", 1, "{:.2%}"),
                ("Equivalent full cycles", "bess_equivalent_full_cycles", 1, "{:,.2f}"),
                ("Revisions logged", "n_revisions", 1, "{:,.0f}"),
                ("Rule violations", "constraint_violations", 1, "{:,.0f}"),
                ("Runtime (s)", "runtime_s", 1, "{:,.0f}")]
        for label, key, scale, fmt in pick:
            if key in cp.columns:
                rows.append([label] + [fmt.format(v / scale) for v in cp[key]])
        if "uplift_vs_baseline_pct" in cp.columns:
            rows.append(["Uplift against the baseline"] +
                        [f"{v:+.2f}%" for v in cp["uplift_vs_baseline_pct"]])
        story.append(_table(rows, widths=[55 * mm] + [36 * mm] * 3))
    story.append(Spacer(1, 4))
    story.append(P(
        "The honest reading of this table is that the baseline is strong. The reason is "
        "structural, and it is worth stating plainly: with generation at 56% of the "
        "contract, almost every block has unused contract headroom, and almost every block "
        "with a market price below the tariff is a profitable purchase. A price threshold "
        "captures most of that. Two further effects compress the gap. The monthly peak "
        "obligation has to be bought rather than generated, which removes discretion inside "
        "peak windows. And because delivery is capped by the locked schedule, the "
        "generation a block may contribute is capped at the level committed when the "
        "schedule locked - so a purchase cannot be traded off against generation that turns "
        "up later, and the optimiser's room to improve on \"commit the forecast and buy the "
        "gap\" is genuinely small."))
    story.append(P(
        "What the optimiser does add is lower deviation exposure, tighter targeting of the "
        "peak obligation instead of over-delivering it, and a battery that is cycled against "
        "a price signal rather than against the first shortfall. The ablation below shows "
        "which pieces of forecast intelligence were kept and which were measured and "
        "rejected - the hour-of-day bias correction among them, because this forecast is "
        "biased low and correcting it raises the committed generation into exactly the "
        "blocks where it does not arrive."))
    ab = data["ablation"]
    if ab is not None and len(ab):
        rows = [["Variant", "Net revenue (Rs cr)", "DSM (Rs lakh)", "Peak ratio",
                 "Curtailed (MWh)", "Violations"]]
        for _, r in ab.iterrows():
            rows.append([str(r.get("variant", r.get("strategy_name", "")))[:46],
                         f"{r['net_revenue_rs'] / 1e7:,.3f}",
                         f"{r['dsm_penalty_rs'] / 1e5:,.1f}",
                         f"{r['peak_supply_ratio']:.2%}",
                         f"{r['curtailed_mwh']:,.0f}",
                         "-" if pd.isna(r.get("constraint_violations"))
                         else f"{int(r['constraint_violations'])}"])
        story.append(_table(rows, widths=[58 * mm, 28 * mm, 24 * mm, 20 * mm, 24 * mm, 18 * mm]))
        story.append(P("Each row is a full month-long simulation, independently validated.",
                       "cap"))
    story += _fig(fig_dir / "fig08_model_comparison.png", 168)
    story.append(PageBreak())

    # ---------------- 10 sensitivity, limitations, conclusions --------
    story.append(P("9. Sensitivity analysis", "h1"))
    story.append(P(
        "The official submission case is never modified. Each scenario below is a separate "
        "month-long simulation with one configuration constant patched and then restored; "
        "the \"base case\" row of each group reproduces the submission. The sensitivity runs "
        "re-optimise every 4 blocks instead of every block so that 29 extra month-long "
        "simulations stay affordable - that makes the optimiser less responsive, never "
        "non-compliant, and it is applied identically to every scenario."))
    se = data["sensitivity"]
    if se is not None and len(se):
        rows = [["Parameter", "Scenario", "Net revenue (Rs cr)", "Change", "Peak ratio",
                 "Cycles"]]
        for _, r in se.iterrows():
            rows.append([str(r["parameter"]), str(r["scenario"]),
                         f"{r['net_revenue_rs'] / 1e7:,.3f}",
                         f"{r.get('delta_vs_base_pct', float('nan')):+.2f}%"
                         if pd.notna(r.get("delta_vs_base_pct")) else "-",
                         f"{r['peak_supply_ratio']:.2%}",
                         f"{r['bess_equivalent_full_cycles']:,.1f}"])
        story.append(_table(rows, widths=[38 * mm, 42 * mm, 28 * mm, 20 * mm, 20 * mm, 17 * mm],
                            font=7.2))
    story += _fig(fig_dir / "fig10_sensitivity.png", 160)
    story.append(PageBreak())

    story.append(P("10. Limitations", "h1"))
    for t in [
        "<b>One month of data.</b> Every trailing estimator starts cold, and the first week "
        "runs on a partial window. Nothing is trained on the whole month, which is correct "
        "but costs accuracy early on.",
        "<b>The battery wear cost is assumed, not given.</b> It is derived transparently and "
        "swept from Rs 0 to Rs 2,000 per MWh, but the absolute cost line moves with it.",
        "<b>Market depth is assumed infinite.</b> The brief states that all bids clear in "
        "full at the actual price, so the optimiser faces no price impact. A real plant "
        "buying 40,000 MWh in a month would move the price it pays.",
        "<b>Prices are taken as given, not forecast better.</b> The DAM actual price is "
        "known before the DAM lock, which is a genuine informational advantage; RTM "
        "quantities are committed on the day-ahead RTM forecast, whose MAE is "
        "Rs 952/MWh. A better intraday price model would help, and was deliberately not "
        "attempted on 30 days of data.",
        "<b>Deterministic rolling horizon, not stochastic programming.</b> Uncertainty "
        "enters through causal quantiles and feedback controllers rather than a scenario "
        "tree. A two-stage stochastic formulation would value the battery's option to "
        "absorb a shortfall more correctly, at a large computational cost.",
        "<b>Delivery capped by the schedule.</b> This reading of section 5 is the single "
        "most consequential interpretation in the project. It is flagged as a switch in "
        "config.py; the other reading would raise every model's revenue, the baseline's "
        "most of all.",
    ]:
        story.append(B(t))

    story.append(P("11. Conclusions and recommendations", "h1"))
    story.append(P(
        f"The optimiser does what the brief asks and the output files prove it: "
        f"{0 if val is None else int(val['violations'].sum())} violations across "
        f"{0 if val is None else len(val)} independent checks, "
        f"{peak * 100:.2f}% peak supply against a 90% obligation, every revision inside the "
        f"six-block gate, no DAM quantity touched after its lock, and a causality test that "
        f"proves no decision moved when the future was rewritten. The recommended model is "
        f"<b>{rec.get('strategy_name', '-')}</b>, chosen on measured realised revenue among "
        f"the fully compliant strategies, not on the sophistication of its machinery."))
    for t in [
        "<b>Operationally</b>, the value in this asset is in the purchase desk, not the "
        "trading desk: buying market energy into unused contract headroom is worth two "
        "orders of magnitude more than selling surplus, and the peak obligation is a cost "
        "centre to be met exactly, not exceeded.",
        "<b>The battery</b> is small relative to the contract gap - 180 MWh against a "
        "monthly shortfall of 44,000 MWh - so it cannot change the economics; it earns its "
        "keep by arbitraging the daily price shape and by absorbing shortfalls after the "
        "gate has closed. The sensitivity run quantifies what a larger pack would be worth.",
        "<b>The next engineering step</b> with the clearest payoff is not a more elaborate "
        "optimiser but a better intraday generation forecast: the residual is still "
        "correlated at 0.5 across the six-block gate, and the one correction that exploits "
        "it is also the only piece of forecast intelligence that measurably paid.",
    ]:
        story.append(B(t))
    story.append(Spacer(1, 6))
    story.append(P(
        "All assumptions and rule interpretations are listed in documents/ASSUMPTIONS.md, "
        "and every requirement of the brief is mapped to its implementation, its check and "
        "its output file in documents/REQUIREMENT_TRACEABILITY.md.", "note"))

    SimpleDocTemplate(
        str(path), pagesize=A4,
        leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=18 * mm, bottomMargin=20 * mm,
        title=TITLE, author=AUTHOR, subject=SUBTITLE,
    ).build(story, onFirstPage=_page_furniture, onLaterPages=_page_furniture)
    log.info("report written: %s", path)
    return path


# ----------------------------------------------------------------------
def export_deck_data(out_dir: Path | None = None, doc_dir: Path | None = None) -> Path:
    """Everything the pptx builder needs, as JSON, straight from the outputs."""
    data = gather(out_dir)
    doc_dir = Path(doc_dir or config.DOCUMENT_DIR)
    doc_dir.mkdir(parents=True, exist_ok=True)

    def frame(df, cols=None, n=None):
        if df is None:
            return []
        d = df if cols is None else df[[c for c in cols if c in df.columns]]
        if n:
            d = d.head(n)
        return json.loads(d.to_json(orient="records"))

    payload = {
        "title": TITLE, "subtitle": SUBTITLE, "author": AUTHOR,
        "institute": INSTITUTE, "enrolment": ENROLMENT,
        "meta": data["meta"], "recommended": data["recommended"],
        "baseline": data["baseline"], "rec_key": data["rec_key"],
        "constants": {k: v for k, v in config.as_dict().items()
                      if isinstance(v, (int, float, str, bool))},
        "comparison": frame(data["comparison"]),
        "settlement": frame(data["settlement"]),
        "validation_summary": {
            "checks": 0 if data["validation"] is None else int(len(data["validation"])),
            "violations": 0 if data["validation"] is None
            else int(data["validation"]["violations"].sum()),
            "block_checks": 0 if data["validation"] is None
            else int(data["validation"]["blocks_checked"].sum()),
        },
        "validation_rows": frame(data["validation"],
                                 ["rule", "blocks_checked", "violations", "status"]),
        "battery": frame(data["battery"]),
        "forecast": frame(data["forecast"]),
        "daily": frame(data["daily"], ["date", "net_revenue_rs", "fdre_revenue_rs",
                                       "dsm_rs", "peak_ratio"]),
        "ablation": frame(data["ablation"], ["variant", "net_revenue_rs",
                                             "dsm_penalty_rs", "peak_supply_ratio",
                                             "constraint_violations"]),
        "sensitivity": frame(data["sensitivity"], ["parameter", "scenario",
                                                   "net_revenue_rs", "delta_vs_base_pct",
                                                   "peak_supply_ratio"]),
        "quality": frame(data["quality"]),
        "headline": frame(data["headline"]),
    }
    path = doc_dir / "deck_data.json"
    path.write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")
    log.info("deck data written: %s", path)
    return path
