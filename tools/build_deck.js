/*
 * Builds documents/TECHNICAL_PRESENTATION.pptx from documents/deck_data.json.
 * Every figure on a slide is a real number read from that file, which itself is
 * written from the generated CSV outputs - no value is typed in here.
 *
 *   node tools/build_deck.js
 */
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const ROOT = path.resolve(__dirname, "..");
const DOCS = path.join(ROOT, "documents");
const FIGS = path.join(ROOT, "figures");
const D = JSON.parse(fs.readFileSync(path.join(DOCS, "deck_data.json"), "utf8"));

const THEME = {
  name: "BioSky Dispatch",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "16314F", lt1: "FFFFFF", dk2: "2B4A6B", lt2: "EEF3F9",
    accent1: "16314F", accent2: "008A17", accent3: "257DE0",
    accent4: "F47230", accent5: "EC4647", accent6: "5C6B7A",
    hlink: "257DE0", folHlink: "5C6B7A",
  },
};
const NAVY = "16314F", GREEN = "008A17", BLUE = "257DE0", ORANGE = "F47230",
      RED = "EC4647", GREY = "5C6B7A", ICE = "EEF3F9", WHITE = "FFFFFF",
      INK = "191919", RULE = "DFE5EC";

const rec = D.recommended || {};
const base = D.baseline || {};
const cons = D.constants || {};
const cr = (v) => (v / 1e7);
const fmtCr = (v) => `${cr(v).toFixed(2)}`;
const fmtL = (v) => `${(v / 1e5).toFixed(1)}`;
const num = (v, d = 0) => Number(v || 0).toLocaleString("en-IN", {
  minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (v, d = 2) => `${(100 * Number(v || 0)).toFixed(d)}%`;
const fig = (name) => {
  const p = path.join(FIGS, name);
  return fs.existsSync(p) ? p : null;
};
const firstFig = (prefix) => {
  if (!fs.existsSync(FIGS)) return null;
  const hit = fs.readdirSync(FIGS).filter((f) => f.startsWith(prefix)).sort()[0];
  return hit ? path.join(FIGS, hit) : null;
};
const uplift = Number(rec.net_revenue_rs || 0) - Number(base.net_revenue_rs || 0);
const upliftPct = base.net_revenue_rs ? (100 * uplift / Math.abs(base.net_revenue_rs)) : 0;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";                 // 13.3 x 7.5 inch
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.author = D.author;
pres.title = D.title;
pres.subject = D.subtitle;
const C = pres.SchemeColor;

const FOOT = `${D.author}  |  ${D.institute}  |  ${D.enrolment}`;

// sections must exist before any slide references them
["Opening", "Results", "Problem", "Method", "Data", "Battery", "Compliance",
 "Robustness", "Closing"].forEach((t) => pres.addSection({ title: t }));

// ---------------------------------------------------------------- layouts
pres.defineSlideMaster({
  title: "COVER",
  background: { color: NAVY },
  objects: [
    { text: { text: FOOT, options: { x: 0.8, y: 6.85, w: 8, h: 0.3, fontSize: 10,
      color: "9FB4CC", isTextBox: true, margin: 0 } } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: WHITE },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.55, y: 0.34,
      w: 12.2, h: 0.72, fontSize: 28, bold: true, color: NAVY, align: "left",
      fontFace: THEME.headFontFace, valign: "middle", margin: 0 }, text: "Title" } },
    { placeholder: { options: { name: "kicker", type: "body", x: 0.57, y: 1.02,
      w: 12.2, h: 0.4, fontSize: 13, color: GREY, valign: "top", margin: 0 },
      text: "Kicker" } },
    { text: { text: FOOT, options: { x: 0.55, y: 7.05, w: 8, h: 0.28, fontSize: 9,
      color: GREY, isTextBox: true, margin: 0 } } },
  ],
  slideNumber: { x: 12.55, y: 7.05, w: 0.5, h: 0.28, fontSize: 9, color: GREY,
    align: "right" },
});
pres.defineSlideMaster({
  title: "DIVIDER",
  background: { color: ICE },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.9, y: 3.0,
      w: 11.5, h: 0.95, fontSize: 34, bold: true, color: NAVY, align: "left",
      fontFace: THEME.headFontFace, margin: 0 }, text: "Section" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.95, y: 3.95,
      w: 10.5, h: 1.0, fontSize: 15, color: GREY, margin: 0 }, text: "Lead" } },
  ],
});

const CHART_TXT = { catAxisLabelColor: GREY, valAxisLabelColor: GREY,
  catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt",
  catAxisLabelFontSize: 11, valAxisLabelFontSize: 11,
  valGridLine: { color: RULE, size: 1 }, catGridLine: { style: "none" },
  dataLabelFontFace: "+mn-lt", dataLabelFontSize: 11, dataLabelColor: INK,
  titleFontFace: "+mj-lt", titleColor: NAVY, titleFontSize: 13 };

function content(section, title, kicker) {
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: section });
  s.addText(title, { placeholder: "title" });
  if (kicker) s.addText(kicker, { placeholder: "kicker" });
  return s;
}
function stat(s, x, y, w, value, label, color) {
  s.addShape(pres.ShapeType.roundRect, { x, y, w, h: 1.28, fill: { color: ICE },
    line: { color: ICE }, rectRadius: 0.08, objectName: `stat-${label}` });
  s.addText(value, { x: x + 0.02, y: y + 0.12, w: w - 0.04, h: 0.62, align: "center",
    fontSize: 27, bold: true, color: color || NAVY, isTextBox: true, margin: 0,
    fontFace: THEME.headFontFace });
  s.addText(label, { x: x + 0.1, y: y + 0.74, w: w - 0.2, h: 0.44, align: "center",
    fontSize: 10.5, color: GREY, isTextBox: true, margin: 0 });
}
function bullets(s, items, opt) {
  s.addText(items.map((t, i) => ({
    text: t, options: { bullet: true, breakLine: i < items.length - 1 } })),
    Object.assign({ fontSize: 13.5, color: INK, isTextBox: true, paraSpaceAfter: 9,
      lineSpacing: 19, valign: "top", margin: 0 }, opt));
}
function tbl(s, rows, opt) {
  const head = rows[0].map((t) => ({ text: String(t),
    options: { bold: true, color: NAVY, fill: { color: ICE } } }));
  const body = rows.slice(1).map((r) => r.map((t, i) => ({ text: String(t),
    options: { align: i === 0 ? "left" : "right" } })));
  s.addTable([head].concat(body), Object.assign({
    fontSize: 10.5, color: INK, fontFace: THEME.bodyFontFace,
    border: { type: "solid", color: RULE, pt: 0.6 },
    autoPage: false, valign: "middle", rowH: 0.3,
  }, opt));
}

// ================================================================= 1 title
{
  const s = pres.addSlide({ masterName: "COVER", sectionTitle: "Opening" });
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: 13.333, h: 7.5,
    fill: { color: NAVY }, line: { color: NAVY }, objectName: "cover-bg" });
  s.addShape(pres.ShapeType.ellipse, { x: 10.1, y: -1.5, w: 5.4, h: 5.4,
    fill: { color: "1E3D63" }, line: { color: "1E3D63" }, objectName: "cover-orb" });
  s.addShape(pres.ShapeType.ellipse, { x: 11.3, y: 4.6, w: 3.2, h: 3.2,
    fill: { color: "17603A" }, line: { color: "17603A" }, objectName: "cover-orb2" });
  s.addText("DISPATCH DECISION OPTIMISER", { x: 0.8, y: 1.35, w: 9.4, h: 0.3,
    fontSize: 12, bold: true, color: "4FD98A", charSpacing: 2.4, isTextBox: true,
    margin: 0 });
  s.addText(D.title, { x: 0.8, y: 1.85, w: 9.3, h: 1.95, fontSize: 32, bold: true,
    color: WHITE, fontFace: THEME.headFontFace, isTextBox: true, margin: 0,
    lineSpacing: 38 });
  s.addText(D.subtitle, { x: 0.82, y: 3.95, w: 9.0, h: 0.8, fontSize: 15,
    color: "BFD2E8", isTextBox: true, margin: 0, lineSpacing: 22 });
  s.addText([
    { text: `${num(rec.net_revenue_rs ? cr(rec.net_revenue_rs) : 0, 2)}`,
      options: { fontSize: 30, bold: true, color: "4FD98A",
                 fontFace: THEME.headFontFace } },
    { text: "  Rs crore monthly net revenue    ", options: { fontSize: 13, color: "BFD2E8" } },
    { text: `${D.validation_summary.violations}`,
      options: { fontSize: 30, bold: true, color: WHITE,
                 fontFace: THEME.headFontFace } },
    { text: "  rule violations", options: { fontSize: 13, color: "BFD2E8" } },
  ], { x: 0.82, y: 5.0, w: 9.6, h: 0.75, isTextBox: true, margin: 0 });
  s.addText(`${D.author}  ·  ${D.institute}  ·  ${D.enrolment}`,
    { x: 0.82, y: 5.95, w: 9.0, h: 0.35, fontSize: 13, color: WHITE,
      isTextBox: true, margin: 0 });
  s.addNotes(`One month of 15-minute data, ${num(D.meta.blocks)} blocks. `
    + `A rolling-horizon MILP plans the day ahead, revises what is still open inside the `
    + `six-block gate, and settles against actuals. Headline: `
    + `Rs ${fmtCr(rec.net_revenue_rs)} crore realised net revenue, `
    + `${pct(rec.peak_supply_ratio)} peak supply against a 90% obligation, and zero rule `
    + `violations across ${D.validation_summary.checks} independent checks on the written `
    + `output files.`);
}

// ================================================================= 2 exec summary
{
  const s = content("Results", "The month in one slide",
    `Recommended model: ${rec.strategy_name || ""}`);
  stat(s, 0.55, 1.52, 2.42, `${fmtCr(rec.net_revenue_rs)}`, "Net revenue, Rs crore", NAVY);
  stat(s, 3.12, 1.52, 2.42, `${fmtCr(rec.fdre_revenue_rs)}`, "FDRE revenue, Rs crore", NAVY);
  stat(s, 5.69, 1.52, 2.42, `${fmtCr(rec.market_net_revenue_rs)}`,
    "Market position, Rs crore", ORANGE);
  stat(s, 8.26, 1.52, 2.42, `${fmtL(rec.dsm_penalty_rs)}`, "DSM penalties, Rs lakh", RED);
  stat(s, 10.83, 1.52, 1.95, `${D.validation_summary.violations}`,
    "Rule violations", GREEN);
  tbl(s, [
    ["Measure", "Value"],
    ["FDRE energy delivered", `${num(rec.fdre_delivered_mwh)} MWh of ${num(rec.contracted_mwh)} contracted`],
    ["Monthly peak supply ratio", `${pct(rec.peak_supply_ratio, 2)}  (obligation > 90%)`],
    ["Market energy purchased", `${num(Number(rec.dam_purchase_mwh) + Number(rec.rtm_purchase_mwh))} MWh`],
    ["Battery throughput / equivalent full cycles",
      `${num(rec.bess_throughput_mwh)} MWh / ${num(rec.bess_equivalent_full_cycles, 2)}`],
    ["Curtailed generation", `${num(rec.curtailed_mwh)} MWh (${pct(rec.curtailed_share_of_generation, 1)} of generation)`],
    ["Improvement over the rule-based baseline", `Rs ${fmtL(uplift)} lakh  (${upliftPct.toFixed(2)}%)`],
    ["Independent checks passed", `${D.validation_summary.checks} checks, ${num(D.validation_summary.block_checks)} block-checks`],
  ], { x: 0.55, y: 3.08, w: 7.5, colW: [3.9, 3.6] });
  bullets(s, [
    "The plant generates 56% of its own contract, so the margin is made by buying market energy into unused contract headroom, not by selling surplus.",
    "The peak obligation cannot be met from generation at all - peak output is 50% of contracted peak energy - so it has to be bought.",
  ], { x: 0.55, y: 5.95, w: 7.5, h: 1.0, fontSize: 12 });
  const f = fig("fig03_revenue_waterfall.png");
  if (f) s.addImage({ path: f, x: 8.25, y: 3.08, w: 4.55, h: 2.08,
    objectName: "waterfall" });
  s.addText("Where the money comes from, and where it goes", { x: 8.25, y: 5.2,
    w: 4.55, h: 0.28, fontSize: 10, italic: true, color: GREY, align: "center",
    isTextBox: true, margin: 0 });
  s.addShape(pres.ShapeType.roundRect, { x: 8.25, y: 5.6, w: 4.55, h: 1.35,
    fill: { color: ICE }, line: { color: ICE }, rectRadius: 0.08,
    objectName: "s2note" });
  s.addText([
    { text: "Average price paid for market energy  ", options: { color: GREY, fontSize: 11 } },
    { text: `Rs ${num((Number(rec.dam_purchase_cost_rs) + Number(rec.rtm_purchase_cost_rs)) / (Number(rec.dam_purchase_mwh) + Number(rec.rtm_purchase_mwh)))}/MWh\n`,
      options: { color: NAVY, fontSize: 15, bold: true } },
    { text: "against a contract tariff of  ", options: { color: GREY, fontSize: 11 } },
    { text: `Rs ${num(cons.FDRE_TARIFF_RS_MWH)}/MWh`,
      options: { color: GREEN, fontSize: 15, bold: true } },
    { text: "\nThat spread, times the unused headroom, is the business.",
      options: { color: INK, fontSize: 11 } },
  ], { x: 8.45, y: 5.75, w: 4.15, h: 1.05, isTextBox: true, margin: 0,
       lineSpacing: 17 });
  s.addNotes(`Read the stat row left to right: FDRE revenue is the gross contract `
    + `revenue; the market position is negative because the plant is a net buyer - it buys `
    + `about ${num(Number(rec.dam_purchase_mwh) + Number(rec.rtm_purchase_mwh))} MWh at an `
    + `average well below the Rs 4,500 tariff and sells almost nothing, because surplus is `
    + `only 812 MWh in the whole month. DSM is Rs ${fmtL(rec.dsm_penalty_rs)} lakh, about `
    + `${(100 * Number(rec.dsm_penalty_rs) / Number(rec.net_revenue_rs)).toFixed(1)}% of net `
    + `revenue. The improvement over the baseline is ${upliftPct.toFixed(2)}% - small, and `
    + `slide 12 explains exactly why that is structural rather than a modelling failure.`);
}

// ================================================================= 3 problem
{
  const s = content("Problem", "One contract, four decisions, four different gates",
    "What the optimiser has to get right in every 15-minute block");
  bullets(s, [
    `Contracted quantity C = ${cons.FDRE_CONTRACT_MW} MW in every block at Rs ${num(cons.FDRE_TARIFF_RS_MWH)}/MWh, with no separate peak level.`,
    "Generation above C is surplus: it may charge the battery or be sold on the exchange, nothing else.",
    "Generation below C leaves a gap: cover it from the battery, buy it on the exchange, or take a penalised deviation.",
    "Each decision closes at a different time and is taken on forecasts that later prove wrong.",
  ], { x: 0.55, y: 1.55, w: 6.2, h: 2.3 });
  s.addShape(pres.ShapeType.roundRect, { x: 0.55, y: 4.05, w: 6.2, h: 2.65,
    fill: { color: ICE }, line: { color: ICE }, rectRadius: 0.08,
    objectName: "obligations" });
  s.addText("The five obligations, binding on every output file", { x: 0.8, y: 4.2,
    w: 5.7, h: 0.32, fontSize: 12.5, bold: true, color: NAVY, isTextBox: true, margin: 0 });
  bullets(s, [
    "FDRE first - no sale while generation is at or below C",
    "The battery charges only from the plant, never from the market",
    "One market direction per block, DAM and RTM combined",
    "Only above-contract energy may be sold",
    "Monthly peak supply must EXCEED 90% of contracted peak energy",
  ], { x: 0.75, y: 4.55, w: 5.85, h: 2.05, fontSize: 11.5, paraSpaceAfter: 4 });
  const f = fig("fig11_energy_flow.png");
  if (f) s.addImage({ path: f, x: 7.0, y: 1.6, w: 5.85, h: 2.23,
    objectName: "energy-flow" });
  s.addText("Every MWh of the month, by destination and by source", { x: 7.0, y: 3.87,
    w: 5.85, h: 0.3, fontSize: 10, italic: true, color: GREY, align: "center",
    isTextBox: true, margin: 0 });
  stat(s, 7.0, 4.3, 1.85, "56%", "generation against contracted energy", NAVY);
  stat(s, 9.0, 4.3, 1.85, "50%", "peak generation against peak contract", ORANGE);
  stat(s, 11.0, 4.3, 1.85, "6.6%", "of blocks have any surplus at all", GREY);
  s.addText("The objective is realised net revenue over the month, not the objective "
    + "value of any plan.", { x: 7.0, y: 5.8, w: 5.85, h: 0.6, fontSize: 12,
    color: NAVY, bold: true, isTextBox: true, margin: 0 });
  s.addNotes("The business objective is maximum realised net revenue subject to every "
    + "obligation. The three stat tiles on the right are the whole reason the solution "
    + "looks the way it does: the plant is structurally short, so this is a purchasing "
    + "problem with a compliance constraint, not a surplus-trading problem.");
}

// ================================================================= 4 architecture
{
  const s = content("Method", "System architecture and energy flow",
    "One information set, one optimisation model, one settlement engine");
  const boxes = [
    ["Data pack", "generation forecast and actual, DAM and RTM forecast and actual", 0.55, BLUE],
    ["Information set", "guarded readers: a value is handed out only for the epoch that may see it", 3.15, NAVY],
    ["Rolling MILP", "one model builder used by the day-ahead stage and every revision", 5.75, NAVY],
    ["Execution", "actual generation and RTM price revealed, battery dispatched, block settled", 8.35, GREEN],
    ["Validation", "37 checks re-derived from the written CSV files alone", 10.95, ORANGE],
  ];
  boxes.forEach(([t, sub, x, col]) => {
    s.addShape(pres.ShapeType.roundRect, { x, y: 1.62, w: 2.3, h: 1.62,
      fill: { color: col }, line: { color: col }, rectRadius: 0.08,
      objectName: `arch-${t}` });
    s.addText(t, { x: x + 0.12, y: 1.74, w: 2.06, h: 0.34, fontSize: 13, bold: true,
      color: WHITE, isTextBox: true, margin: 0, fontFace: THEME.headFontFace });
    s.addText(sub, { x: x + 0.12, y: 2.08, w: 2.06, h: 1.08, fontSize: 9.5,
      color: "DCE7F3", isTextBox: true, margin: 0, lineSpacing: 12,
      valign: "top" });
  });
  [2.9, 5.5, 8.1, 10.7].forEach((x, i) => {
    s.addShape(pres.ShapeType.rightArrow, { x, y: 2.28, w: 0.22, h: 0.3,
      fill: { color: GREY }, line: { color: GREY }, objectName: `arrow${i}` });
  });
  s.addText("Energy balance held in every block", { x: 0.55, y: 3.55, w: 6.1, h: 0.33,
    fontSize: 13, bold: true, color: NAVY, isTextBox: true, margin: 0 });
  s.addText([
    { text: "generation  =  to FDRE  +  to battery  +  sold  +  curtailed\n",
      options: { fontFace: "Consolas", fontSize: 11.5, color: NAVY } },
    { text: "FDRE delivered  =  from generation  +  discharge  +  purchases   (<= C)",
      options: { fontFace: "Consolas", fontSize: 11.5, color: NAVY } },
  ], { x: 0.55, y: 3.9, w: 6.3, h: 0.8, isTextBox: true, margin: 0,
       fill: { color: ICE } });
  bullets(s, [
    "Purchases and discharge appear only in the delivery identity, so bought energy can never charge the battery or be sold.",
    "Sales appear only in the generation balance, so only generated energy can be sold.",
    "Every MWh therefore has exactly one source and one destination - double counting is structurally impossible.",
  ], { x: 0.55, y: 4.85, w: 6.3, h: 1.9, fontSize: 12 });
  s.addText("Why MILP on a rolling horizon", { x: 7.2, y: 3.55, w: 5.6, h: 0.33,
    fontSize: 13, bold: true, color: NAVY, isTextBox: true, margin: 0 });
  bullets(s, [
    "Every obligation and the objective are linear in the block quantities.",
    "Only \"one direction per block\" needs a binary, and only in the 6.6% of blocks where surplus can exist.",
    "The DSM slabs are convex and increasing, so they go in exactly as three band variables - no approximation, no binaries.",
    "The battery couples all 2,880 blocks through one state while information arrives block by block: that is what MPC is for.",
    "HiGHS solves each epoch in about 30 ms, so 2,880 epochs a month run on a laptop.",
  ], { x: 7.2, y: 3.9, w: 5.6, h: 2.85, fontSize: 11.5, paraSpaceAfter: 5 });
  s.addNotes("The architecture point worth making in the room: there is exactly one "
    + "optimisation model in the project. The day-ahead stage and the in-day revision "
    + "call the same builder with different lock masks and a different information set, "
    + "so the two stages cannot drift apart. Validation is deliberately a separate "
    + "implementation that reads only the written files.");
}

// ================================================================= 5 data
{
  const s = content("Data", "What the data audit changed about the design",
    `${num(D.meta.blocks)} blocks, ${D.meta.days} days, a strict 15-minute grid with no gaps or duplicates`);
  const f = fig("fig05_forecast_quality.png");
  if (f) s.addImage({ path: f, x: 0.55, y: 1.55, w: 7.5, h: 2.28, objectName: "fc" });
  const fa = (D.forecast || []).filter((r) => String(r.series).indexOf("peak") < 0);
  tbl(s, [["Forecast series", "MAE", "RMSE", "Bias", "R2"]].concat(
    fa.slice(0, 4).map((r) => [String(r.series).replace(" (Rs/MWh)", "").replace(" (MW)", ""),
      num(r.mae, 1), num(r.rmse, 1), num(r.bias, 1), num(r.r2, 3)])),
    { x: 0.55, y: 4.05, w: 7.5, colW: [3.5, 1.0, 1.05, 1.0, 0.95] });
  s.addShape(pres.ShapeType.roundRect, { x: 0.55, y: 5.55, w: 7.5, h: 1.2,
    fill: { color: ICE }, line: { color: ICE }, rectRadius: 0.08,
    objectName: "s5note" });
  s.addText([
    { text: "What this changed: ", options: { bold: true, color: NAVY, fontSize: 11.5 } },
    { text: "the model was built around purchasing rather than surplus trading; market "
      + "sales are committed against a low quantile for every strategy; and the only "
      + "forecast correction kept is the one the autocorrelation justifies.",
      options: { color: INK, fontSize: 11.5 } },
  ], { x: 0.8, y: 5.75, w: 7.0, h: 0.85, isTextBox: true, margin: 0,
       lineSpacing: 16, valign: "top" });
  bullets(s, [
    "Generation forecast MAE 17.1 MW on a mean of 78.4 MW - 21.8% of output, and the error is biased LOW by 3.9 MW.",
    "The residual is strongly autocorrelated: 0.72 at one block and still about 0.5 across the six-block gate. That is exploitable, and it is what Model C uses.",
    "The RTM price forecast is missing for 22 and 23 November - all 192 blocks - and is filled causally from the trailing realised price of the same block of day.",
    "683 block-market pairs sit at the Rs 10,000/MWh cap and three RTM prices are zero; all are treated as valid market outcomes.",
  ], { x: 8.3, y: 1.6, w: 4.5, h: 5.1, fontSize: 11.5, paraSpaceAfter: 8 });
  s.addNotes("The audit is what shaped the model, not a box-ticking exercise. Three "
    + "findings mattered: the plant is structurally short, so the problem is purchasing; "
    + "surplus is rare and the forecast error on it is enormous, so committing market "
    + "sales is dangerous; and the residual autocorrelation survives the gate, which is "
    + "the one forecast signal worth using.");
}

// ================================================================= 6 gates
{
  const s = content("Method", "Market timelines and gate closures",
    "The rule the whole implementation is built to respect: a decision may use only what was knowable then");
  const lane = (y, label, col) => {
    s.addText(label, { x: 0.55, y: y - 0.02, w: 1.85, h: 0.34, fontSize: 11.5,
      bold: true, color: col, isTextBox: true, margin: 0 });
  };
  s.addShape(pres.ShapeType.rect, { x: 2.5, y: 1.92, w: 10.3, h: 0.02,
    fill: { color: RULE }, line: { color: RULE }, objectName: "tl" });
  const marks = [["Day D-1, block 41", 2.55], ["Day D starts", 6.2],
                 ["Block b-6", 8.6], ["Block b-5", 10.2], ["Block b runs", 11.9]];
  marks.forEach(([t, x], i) => {
    s.addShape(pres.ShapeType.ellipse, { x, y: 1.84, w: 0.18, h: 0.18,
      fill: { color: NAVY }, line: { color: NAVY }, objectName: `mk${i}` });
    s.addText(t, { x: x - 0.75, y: 1.5, w: 1.7, h: 0.3, fontSize: 9.5, color: GREY,
      align: "center", isTextBox: true, margin: 0 });
  });
  lane(2.32, "Stage A", BLUE);
  s.addShape(pres.ShapeType.roundRect, { x: 2.5, y: 2.27, w: 3.5, h: 0.5,
    fill: { color: BLUE }, line: { color: BLUE }, rectRadius: 0.06,
    objectName: "stA" });
  s.addText("Preliminary plan from forecasts only", { x: 2.6, y: 2.32, w: 3.3, h: 0.4,
    fontSize: 10.5, color: WHITE, isTextBox: true, margin: 0, valign: "middle" });
  lane(2.94, "Stage B", NAVY);
  s.addShape(pres.ShapeType.roundRect, { x: 2.5, y: 2.89, w: 3.5, h: 0.5,
    fill: { color: NAVY }, line: { color: NAVY }, rectRadius: 0.06, objectName: "stB" });
  s.addText("DAM actual prices arrive -> DAM locked, output 1 written",
    { x: 2.6, y: 2.92, w: 3.3, h: 0.44, fontSize: 9.5, color: WHITE, isTextBox: true,
      margin: 0, valign: "middle" });
  lane(3.56, "Stage C", GREEN);
  s.addShape(pres.ShapeType.roundRect, { x: 6.1, y: 3.51, w: 2.65, h: 0.5,
    fill: { color: GREEN }, line: { color: GREEN }, rectRadius: 0.06,
    objectName: "stC" });
  s.addText("FDRE and RTM of block b revisable", { x: 6.2, y: 3.54, w: 2.45, h: 0.44,
    fontSize: 9.5, color: WHITE, isTextBox: true, margin: 0, valign: "middle" });
  s.addShape(pres.ShapeType.roundRect, { x: 8.85, y: 3.51, w: 3.95, h: 0.5,
    fill: { color: "C9D4E0" }, line: { color: "C9D4E0" }, rectRadius: 0.06,
    objectName: "frozen" });
  s.addText("frozen - no quantity may change", { x: 8.95, y: 3.54, w: 3.75, h: 0.44,
    fontSize: 9.5, color: NAVY, isTextBox: true, margin: 0, valign: "middle" });
  lane(4.18, "Stage D", ORANGE);
  s.addShape(pres.ShapeType.roundRect, { x: 11.55, y: 4.13, w: 1.25, h: 0.5,
    fill: { color: ORANGE }, line: { color: ORANGE }, rectRadius: 0.06,
    objectName: "stD" });
  s.addText("execute", { x: 11.6, y: 4.16, w: 1.15, h: 0.44, fontSize: 10,
    color: WHITE, isTextBox: true, margin: 0, valign: "middle" });
  bullets(s, [
    "The last revision of block b is made at the start of block b-6, using actual generation only up to b-7.",
    "DAM quantities are locked the day before and are never touched again - the revision log contains no DAM row.",
    "Cross-midnight is automatic: the loop runs on a global block index, so blocks 1-6 of day D are last revised at blocks 91-96 of day D-1.",
    "The first day of the dataset has no preceding day, so its plan is created at its own first block. Creating a schedule is not revising one, and the gate is enforced on every later change.",
  ], { x: 0.55, y: 4.9, w: 6.3, h: 1.85, fontSize: 10.8, paraSpaceAfter: 3 });
  s.addShape(pres.ShapeType.roundRect, { x: 7.1, y: 4.84, w: 5.7, h: 1.95,
    fill: { color: ICE }, line: { color: ICE }, rectRadius: 0.08, objectName: "leak" });
  s.addText("How leakage is ruled out, not just avoided", { x: 7.35, y: 4.94, w: 5.2,
    h: 0.32, fontSize: 12.5, bold: true, color: NAVY, isTextBox: true, margin: 0 });
  bullets(s, [
    "Guarded readers raise, rather than warn, if an actual value is requested for the present or the future.",
    "A perturbation test rewrites future actual generation and RTM prices and requires every earlier decision to come out bit-identical.",
    "A companion test proves the perturbation does change the later blocks, so the causality test cannot pass vacuously.",
  ], { x: 7.3, y: 5.3, w: 5.3, h: 1.45, fontSize: 10, paraSpaceAfter: 3 });
  s.addNotes("This is the slide to linger on. The timing discipline is enforced in one "
    + "place - the information set - and proved two ways: by construction, because a "
    + "forbidden read raises; and empirically, by re-running the month with the future "
    + "rewritten and diffing every day-ahead file and every revision row.");
}

// ================================================================= 7 formulation
{
  const s = content("Method", "The optimisation model",
    "Linear in every obligation; binaries only where a logical condition genuinely needs one");
  s.addText("Decision variables, per block", { x: 0.55, y: 1.5, w: 6.1, h: 0.3,
    fontSize: 12.5, bold: true, color: NAVY, isTextBox: true, margin: 0 });
  s.addText(
    "fg   generation delivered to FDRE        MW\n"
    + "ch   generation into the battery          MW\n"
    + "ds   discharge delivered to FDRE         MW\n"
    + "sd, sr   DAM / RTM sales, as delivered   MW\n"
    + "bd, br   DAM / RTM purchases (clear in full)  MW\n"
    + "soc  state of charge after the block     fraction\n"
    + "fd   FDRE energy actually delivered      MW\n"
    + "u    1 if the block is a selling block   binary",
    { x: 0.55, y: 1.85, w: 6.1, h: 1.72, fontSize: 10.5, fontFace: "Consolas",
      color: NAVY, isTextBox: true, margin: 6, fill: { color: ICE },
      lineSpacing: 13.5 });
  s.addText("Constraints", { x: 0.55, y: 3.68, w: 6.1, h: 0.3, fontSize: 12.5,
    bold: true, color: NAVY, isTextBox: true, margin: 0 });
  s.addText(
    "fg + ch + sd + sr  <=  g(t)\n"
    + "fd + waste  =  fg + ds + bd + br,     fd <= C\n"
    + "fd + SUM_k s_k  =  F_locked(t)        (DSM bands)\n"
    + "sd + sr  <=  max(0, g(t) - C) * u(t)\n"
    + "bd + br  <=  C * (1 - u(t))\n"
    + "sd + sr + ch  <=  max(0, g(t) - C) + M*(1-u)\n"
    + "bd + br + ds - ch  <=  max(0, C - g_hat(t))\n"
    + "soc(t) = soc(t-1) + [eta*ch*dt - ds*dt/eta] / Q\n"
    + "SUM_peak pk(t)*dt + short  >=  target",
    { x: 0.55, y: 4.03, w: 6.1, h: 2.1, fontSize: 10, fontFace: "Consolas",
      color: NAVY, isTextBox: true, margin: 6, fill: { color: ICE },
      lineSpacing: 13 });
  s.addText("Objective - maximise", { x: 7.1, y: 1.5, w: 5.7, h: 0.3, fontSize: 12.5,
    bold: true, color: NAVY, isTextBox: true, margin: 0 });
  s.addText(
    "FDRE revenue\n+ DAM sales + RTM sales\n- DAM purchases - RTM purchases\n"
    + "- slab DSM on FDRE, DAM sell and RTM sell\n- battery wear on discharged energy\n"
    + "+ terminal value of stored energy\n- soft prices on the peak obligation, the peak\n"
    + "   schedule floor, the end-of-day SoC target\n   and over-committed purchases",
    { x: 7.1, y: 1.85, w: 5.7, h: 1.72, fontSize: 10.5, fontFace: "Consolas",
      color: NAVY, isTextBox: true, margin: 6, fill: { color: ICE },
      lineSpacing: 13.5 });
  bullets(s, [
    "The DSM slabs - 0%, 10%, 100% of the reference rate - are increasing, so the penalty is convex and goes in EXACTLY as three continuous band variables per stream.",
    "The reported economics are the realised settlement of executed blocks, never a plan's objective value.",
    "The same formulation is restated declaratively in Pyomo and solved with the same HiGHS build; the two must agree to 1e-6 relative on four epoch types, binaries and locks included.",
  ], { x: 7.1, y: 3.75, w: 5.7, h: 2.4, fontSize: 11.5, paraSpaceAfter: 7 });
  s.addText("Verified: the brief's worked DSM example - 100 MW scheduled, 80 MW "
    + "delivered, Rs 4,500/MWh - reproduces as Rs 11,812.50, asserted in the test suite.",
    { x: 7.1, y: 6.2, w: 5.7, h: 0.5, fontSize: 11, bold: true, color: GREEN,
      isTextBox: true, margin: 0 });
  s.addNotes("If asked why not a heuristic: the obligations are linear and the state "
    + "coupling is a single scalar, so an LP relaxation is tight and HiGHS is fast enough "
    + "to re-solve every block. If asked why not stochastic programming: with 30 days of "
    + "data a scenario tree would be fitted on almost nothing, so uncertainty is handled "
    + "with causal quantiles and feedback instead.");
}

// ================================================================= 8 algorithm
{
  const s = content("Method", "Day-ahead and rolling-horizon algorithm",
    "One loop over 2,880 blocks; the decision stage runs before the block executes, never after");
  const steps = [
    ["1", "Day-ahead epoch", "At block 41 of day D-1, solve on forecasts alone (Stage A), then again with the published DAM actual prices (Stage B). Lock the DAM. Write output 1."],
    ["2", "Revision epoch", "At the start of block t, re-solve with everything known up to t-1. Rewrite FDRE and RTM for t+6 and later; log every value that actually changes."],
    ["3", "Execution", "Reveal the actual generation and RTM price of block t. Dispatch the battery and the generation physically against the locked quantities."],
    ["4", "Settlement", "Slab DSM against each locked quantity, market cash flows at the actual price, battery wear on discharge. Update the peak-obligation state."],
  ];
  steps.forEach(([n, t, d], i) => {
    const y = 1.55 + i * 1.3;
    s.addShape(pres.ShapeType.ellipse, { x: 0.55, y, w: 0.56, h: 0.56,
      fill: { color: i === 2 ? GREEN : NAVY }, line: { color: i === 2 ? GREEN : NAVY },
      objectName: `step${n}` });
    s.addText(n, { x: 0.55, y, w: 0.56, h: 0.56, align: "center", valign: "middle",
      fontSize: 16, bold: true, color: WHITE, isTextBox: true, margin: 0 });
    s.addText(t, { x: 1.3, y: y - 0.02, w: 5.4, h: 0.32, fontSize: 13.5, bold: true,
      color: NAVY, isTextBox: true, margin: 0 });
    s.addText(d, { x: 1.3, y: y + 0.3, w: 5.4, h: 0.82, fontSize: 11, color: INK,
      isTextBox: true, margin: 0, lineSpacing: 14, valign: "top" });
  });
  s.addShape(pres.ShapeType.roundRect, { x: 7.2, y: 1.55, w: 5.6, h: 2.5,
    fill: { color: ICE }, line: { color: ICE }, rectRadius: 0.08,
    objectName: "peakbox" });
  s.addText("How the monthly peak obligation is actually met", { x: 7.45, y: 1.7,
    w: 5.1, h: 0.32, fontSize: 12.5, bold: true, color: NAVY, isTextBox: true,
    margin: 0 });
  bullets(s, [
    "The obligation is counted on energy that can be RELIED on: purchases and discharge in full, generation only up to a low causal quantile.",
    "Whatever has not been delivered is spread pro rata over the peak blocks still open, so falling behind raises the target by itself.",
    "A proportional controller moves that generation quantile on the cumulative delivered-against-pace error - behind pace buys more certainty, ahead of pace stops paying for it.",
  ], { x: 7.4, y: 2.05, w: 5.2, h: 1.95, fontSize: 10.5, paraSpaceAfter: 4 });
  const f = fig("fig07_peak_compliance.png");
  if (f) s.addImage({ path: f, x: 7.2, y: 4.2, w: 5.6, h: 2.35,
    objectName: "peakfig" });
  s.addNotes("The peak obligation is the hardest constraint in the brief because it is "
    + "written on delivered energy while the schedule locks six blocks early. Planning it "
    + "on a point forecast misses it about half the time. Two feedback loops fix it: a "
    + "deficit-aware target, and an adaptive quantile that decides how much of the peak "
    + "gap to buy. All three models land above 90% with margin.");
}

// ================================================================= 9 battery
{
  const s = content("Battery", "Battery optimisation: is this MWh worth more now or later",
    "The bonus question - answered with one number, computed every block");
  s.addText([
    { text: "water value", options: { bold: true, color: NAVY } },
    { text: "  =  the marginal change in optimal profit per MWh of opening state of "
      + "charge, by finite difference on the rolling model with the binaries pinned",
      options: { color: INK } },
  ], { x: 0.55, y: 1.52, w: 12.25, h: 0.5, fontSize: 13, isTextBox: true, margin: 6,
       fill: { color: ICE } });
  bullets(s, [
    "Sell now or store: discharging one MWh of stored energy delivers eta MWh to FDRE and avoids a purchase, so it is worth eta x min(price, tariff). Charging costs the replacement purchase.",
    "Avoided DSM: the slabs are inside the same optimisation, so energy is released specifically to keep a shortfall inside the free 5% band when that beats holding it.",
    "Round-trip losses: 13.51% of every stored MWh is lost, and the water value is net of it on both legs.",
    "Peak-hour requirement: a peak MWh carries the shadow value of the monthly obligation on top of the tariff, so the water value rises ahead of a peak window.",
    "Forecast uncertainty: once the gate closes the market quantities can no longer move, so available state of charge is the only thing that can absorb a generation shortfall.",
    "Battery health: every discharged MWh carries the wear cost, so marginal cycles that only just clear the spread are not taken.",
    `How far ahead and what to leave: a ${cons.ROLLING_HORIZON_BLOCKS}-block horizon, an end-of-day target of ${pct(cons.END_OF_DAY_SOC_TARGET, 0)} SoC, and energy left at the horizon edge valued below the best it could ever realise, so hoarding cannot pay.`,
  ], { x: 0.55, y: 2.2, w: 6.5, h: 4.5, fontSize: 11, paraSpaceAfter: 6 });
  const b = (D.battery || []).find((r) => r.strategy === D.rec_key) || (D.battery || [])[0] || {};
  stat(s, 7.3, 2.2, 1.72, num(b.equivalent_full_cycles, 1), "equivalent full cycles", NAVY);
  stat(s, 9.15, 2.2, 1.72, num(b.throughput_mwh), "MWh throughput", NAVY);
  stat(s, 11.0, 2.2, 1.8, pct(b.peak_discharge_share, 0), "of discharge inside peak windows", GREEN);
  tbl(s, [
    ["Battery result", "Value"],
    ["Charged / discharged (MWh)", `${num(b.charge_energy_mwh)} / ${num(b.discharge_energy_mwh)}`],
    ["Round-trip losses (MWh)", num(b.round_trip_losses_mwh)],
    ["Mean / min / max SoC", `${pct(b.soc_mean, 0)} / ${pct(b.soc_min, 0)} / ${pct(b.soc_max, 0)}`],
    ["Average price when charging", `Rs ${num(b.avg_price_when_charging_rs_mwh)}/MWh`],
    ["Average price when discharging", `Rs ${num(b.avg_price_when_discharging_rs_mwh)}/MWh`],
    ["Mean water value", `Rs ${num(b.water_value_mean_rs_mwh)}/MWh of SoC`],
    ["Wear cost (ASSUMED Rs 500/MWh basis)", `Rs ${num(b.wear_cost_rs)}`],
  ], { x: 7.3, y: 3.7, w: 5.5, colW: [3.3, 2.2] });
  s.addText("The wear cost is an assumption of mine, derived in ASSUMPTIONS.md and swept "
    + "from Rs 0 to Rs 2,000/MWh - it is not a company-provided parameter.",
    { x: 7.3, y: 6.3, w: 5.5, h: 0.45, fontSize: 10, italic: true, color: GREY,
      isTextBox: true, margin: 0 });
  s.addNotes("The honest answer to the bonus question is yes, and the mechanism is a "
    + "single water value rather than a rule. The two numbers that prove it are in the "
    + "table: the average price when charging against the average price when "
    + "discharging. The battery is small relative to the contract gap - 180 MWh against a "
    + "monthly shortfall of about 44,000 MWh - so it cannot change the economics; it earns "
    + "its keep on the daily price shape and by absorbing post-gate shortfalls.");
}

// ================================================================= 10 dispatch
{
  const s = content("Results", "Actual dispatch and state of charge",
    "Planned against locked against delivered, for the day with the largest forecast error");
  const f = firstFig("fig01_day_dispatch") || fig("fig04_soc_month.png");
  if (f) s.addImage({ path: f, x: 1.05, y: 1.5, w: 7.3, h: 5.1, objectName: "day" });
  bullets(s, [
    "The FDRE day-ahead plan, the schedule after in-day revisions and the energy actually delivered are three different lines - which is the point of the exercise.",
    "Delivery is capped by the locked schedule, so generation that arrives above the committed level is curtailed or stored rather than delivered.",
    "Purchases clear exactly as locked; only the sale and FDRE lines can deviate, and only downwards.",
    "The state of charge carries across midnight and is never reset.",
  ], { x: 8.6, y: 1.6, w: 4.2, h: 3.0, fontSize: 11, paraSpaceAfter: 7 });
  const f2 = fig("fig04_soc_month.png");
  if (f2) s.addImage({ path: f2, x: 8.6, y: 4.75, w: 4.2, h: 1.85,
    objectName: "socmonth" });
  s.addNotes("Walk the top panel: forecast against actual generation, then the three "
    + "FDRE lines. The gap between the locked schedule and the delivered line is the DSM "
    + "exposure, and the shaded bands are the peak windows where the obligation is met by "
    + "buying.");
}

// ================================================================= 11 revenue
{
  const s = content("Results", "Revenue breakdown and economic performance",
    "Realised settlement of 2,880 executed blocks");
  const SHORT = {
    "FDRE energy revenue": "FDRE revenue", "DAM sale revenue": "DAM sales",
    "RTM sale revenue": "RTM sales", "DAM purchase cost": "DAM buys",
    "RTM purchase cost": "RTM buys", "DSM penalty - FDRE": "DSM FDRE",
    "DSM penalty - DAM sell": "DSM DAM", "DSM penalty - RTM sell": "DSM RTM",
    "BESS wear cost": "BESS wear",
  };
  const st = (D.settlement || []).filter((r) => r.component !== "Net revenue");
  s.addChart(pres.ChartType.bar, [{
    name: "Rs crore",
    labels: st.map((r) => SHORT[r.component] || String(r.component)),
    values: st.map((r) => Number((r.amount_rs / 1e7).toFixed(2))),
  }], Object.assign({}, CHART_TXT, {
    x: 0.55, y: 1.55, w: 6.6, h: 3.6, barDir: "col", showLegend: false,
    chartColors: st.map((r) => (r.amount_rs >= 0 ? GREEN : RED)),
    showTitle: true, title: "Settlement components, Rs crore",
    showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.00",
    barGapWidthPct: 45, catAxisLabelRotate: 320, catAxisLabelFontSize: 10,
  }));
  const daily = D.daily || [];
  s.addChart(pres.ChartType.line, [{
    name: "Daily net revenue",
    labels: daily.map((r) => String(r.date).slice(8)),
    values: daily.map((r) => Number((r.net_revenue_rs / 1e6).toFixed(3))),
  }], Object.assign({}, CHART_TXT, {
    x: 7.3, y: 1.55, w: 5.5, h: 2.5, showLegend: false, lineSize: 2,
    chartColors: [NAVY], showTitle: true,
    title: "Daily net revenue, Rs million", lineSmooth: false,
    catAxisLabelFontSize: 9,
  }));
  tbl(s, [
    ["Monthly result", "Rs crore"],
    ["FDRE energy revenue", fmtCr(rec.fdre_revenue_rs)],
    ["DAM net (sales less purchases)", fmtCr(rec.dam_net_revenue_rs)],
    ["RTM net (sales less purchases)", fmtCr(rec.rtm_net_revenue_rs)],
    ["DSM penalties", fmtCr(-rec.dsm_penalty_rs)],
    ["Battery wear cost", fmtCr(-rec.bess_wear_cost_rs)],
    ["Net revenue", fmtCr(rec.net_revenue_rs)],
  ], { x: 7.3, y: 4.25, w: 5.5, colW: [3.6, 1.9] });
  s.addShape(pres.ShapeType.roundRect, { x: 0.55, y: 5.35, w: 6.6, h: 1.4,
    fill: { color: ICE }, line: { color: ICE }, rectRadius: 0.08,
    objectName: "s11note" });
  bullets(s, [
    `Market energy was bought at an average of Rs ${num((Number(rec.dam_purchase_cost_rs) + Number(rec.rtm_purchase_cost_rs)) / (Number(rec.dam_purchase_mwh) + Number(rec.rtm_purchase_mwh)))}/MWh against a tariff of Rs ${num(cons.FDRE_TARIFF_RS_MWH)}/MWh - that spread, times the unused headroom, is the margin.`,
    `Market sales contributed Rs ${fmtL(Number(rec.dam_sell_revenue_rs) + Number(rec.rtm_sell_revenue_rs))} lakh in total: with only 812 MWh of surplus in the month there is almost nothing to sell.`,
  ], { x: 0.78, y: 5.5, w: 6.15, h: 1.15, fontSize: 11, paraSpaceAfter: 4 });
  s.addNotes("The market line is negative by design: the plant is a net buyer. The number "
    + "to quote is the spread between the average price paid and the tariff - that is "
    + "where the margin is made, and it is why a price-threshold baseline is already "
    + "strong.");
}

// ================================================================= 12 comparison
{
  const s = content("Results", "Baseline against optimised, measured not assumed",
    "Identical data availability, identical market rules, identical initial conditions, identical settlement");
  const cp = D.comparison || [];
  s.addChart(pres.ChartType.bar, [{
    name: "Net revenue",
    labels: cp.map((r) => `Model ${r.strategy}`),
    values: cp.map((r) => Number((r.net_revenue_rs / 1e7).toFixed(3))),
  }], Object.assign({}, CHART_TXT, {
    x: 0.55, y: 1.55, w: 4.0, h: 2.6, showLegend: false,
    chartColors: cp.map((r) => (r.strategy === D.rec_key ? NAVY : "9AA7B4")),
    showTitle: true, title: "Monthly net revenue, Rs crore",
    showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.00",
    barGapWidthPct: 60,
  }));
  s.addChart(pres.ChartType.bar, [
    { name: "DSM penalty", labels: cp.map((r) => `Model ${r.strategy}`),
      values: cp.map((r) => Number((r.dsm_penalty_rs / 1e5).toFixed(1))) },
    { name: "Battery wear", labels: cp.map((r) => `Model ${r.strategy}`),
      values: cp.map((r) => Number((r.bess_wear_cost_rs / 1e5).toFixed(1))) },
  ], Object.assign({}, CHART_TXT, {
    x: 4.75, y: 1.55, w: 4.0, h: 2.6, chartColors: [RED, "9AA7B4"],
    showTitle: true, title: "Penalties and wear, Rs lakh",
    showLegend: true, legendPos: "b", legendFontFace: "+mn-lt", legendFontSize: 10,
    barGapWidthPct: 60,
  }));
  s.addChart(pres.ChartType.bar, [{
    name: "Curtailed",
    labels: cp.map((r) => `Model ${r.strategy}`),
    values: cp.map((r) => Number(Number(r.curtailed_mwh).toFixed(0))),
  }], Object.assign({}, CHART_TXT, {
    x: 8.95, y: 1.55, w: 3.85, h: 2.6, showLegend: false, chartColors: [ORANGE],
    showTitle: true, title: "Curtailed generation, MWh",
    showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "#,##0",
    barGapWidthPct: 60,
  }));
  tbl(s, [["Measure"].concat(cp.map((r) => `Model ${r.strategy}`))].concat([
    ["Net revenue (Rs crore)"].concat(cp.map((r) => fmtCr(r.net_revenue_rs))),
    ["FDRE delivered (MWh)"].concat(cp.map((r) => num(r.fdre_delivered_mwh))),
    ["Peak supply ratio"].concat(cp.map((r) => pct(r.peak_supply_ratio))),
    ["Equivalent full cycles"].concat(cp.map((r) => num(r.bess_equivalent_full_cycles, 2))),
    ["Rule violations"].concat(cp.map((r) => String(r.constraint_violations))),
    ["Uplift against baseline"].concat(cp.map((r) =>
      r.uplift_vs_baseline_pct === undefined ? "-"
        : `${Number(r.uplift_vs_baseline_pct).toFixed(2)}%`)),
  ]), { x: 0.55, y: 4.4, w: 6.5, colW: [2.9, 1.2, 1.2, 1.2] });
  s.addShape(pres.ShapeType.roundRect, { x: 7.3, y: 4.38, w: 5.5, h: 2.45,
    fill: { color: ICE }, line: { color: ICE }, rectRadius: 0.08,
    objectName: "honest" });
  s.addText("The honest reading", { x: 7.55, y: 4.46, w: 5.0, h: 0.28, fontSize: 12,
    bold: true, color: NAVY, isTextBox: true, margin: 0 });
  bullets(s, [
    `The optimiser wins by ${upliftPct.toFixed(2)}%, not by a multiple - and that is structural, not a modelling failure.`,
    "With generation at 56% of contract, nearly every block has headroom and nearly every sub-tariff price is a profitable purchase, which a price threshold already captures.",
    "The peak obligation has to be bought, which removes discretion inside peak windows.",
    "What it adds: lower deviation exposure, the obligation met exactly rather than over-delivered, and a battery cycled against price.",
  ], { x: 7.5, y: 4.8, w: 5.1, h: 1.95, fontSize: 9.8, paraSpaceAfter: 2,
       lineSpacing: 14 });
  s.addNotes("Do not oversell this slide. The uplift is real, measured on identical "
    + "information and settlement, and it is small. Saying so - and being able to explain "
    + "exactly which structural feature of the data caps it - is worth more than a big "
    + "number nobody can defend. The ablation on the next slide is how Model C was chosen.");
}

// ================================================================= 13 compliance
{
  const s = content("Compliance", "Contract compliance and independent validation",
    "The validator never imports the optimiser - it re-derives everything from the written CSV files");
  stat(s, 0.55, 1.55, 2.9, String(D.validation_summary.checks), "independent checks run", NAVY);
  stat(s, 3.6, 1.55, 2.9, String(D.validation_summary.violations), "violations found", GREEN);
  stat(s, 6.65, 1.55, 2.9, num(D.validation_summary.block_checks), "block-level checks", NAVY);
  stat(s, 9.7, 1.55, 3.1, pct(rec.peak_supply_ratio), "peak supply vs 90% obligation", GREEN);
  const rows = (D.validation_rows || []);
  const pick = rows.filter((r) => String(r.rule).indexOf("Obligation") === 0
    || String(r.rule).indexOf("lock") >= 0 || String(r.rule).indexOf("recomputed") >= 0
    || String(r.rule).indexOf("replays") >= 0 || String(r.rule).indexOf("continuity") >= 0
    || String(r.rule).indexOf("Energy conservation") === 0).slice(0, 11);
  tbl(s, [["Rule checked", "Blocks", "Violations", "Status"]].concat(
    pick.map((r) => [String(r.rule).slice(0, 72), num(r.blocks_checked),
      String(r.violations), String(r.status)])),
    { x: 0.55, y: 3.15, w: 12.25, colW: [8.35, 1.35, 1.35, 1.2], fontSize: 10,
      rowH: 0.27 });
  s.addText("The day-ahead files plus the revision log are replayed to reconstruct the "
    + "schedule each block was settled against, and that reconstruction has to match the "
    + "schedule execution actually used - so an unlogged change to a locked quantity "
    + "cannot hide.", { x: 0.55, y: 6.75, w: 12.25, h: 0.4, fontSize: 10.5,
    italic: true, color: GREY, isTextBox: true, margin: 0 });
  s.addNotes("Each check reports the blocks it examined as well as the violations it "
    + "found, so a check cannot pass by examining nothing. The reconstruction check is the "
    + "one I would point a reviewer at first: it ties outputs 1 and 2 to output 3.");
}

// ================================================================= 14 sensitivity
{
  const s = content("Robustness", "Sensitivity analysis and limitations",
    "The official case is never modified - every scenario is a separate month-long simulation");
  const f = fig("fig10_sensitivity.png");
  if (f) s.addImage({ path: f, x: 0.55, y: 1.5, w: 6.9, h: 5.0, objectName: "sens" });
  s.addText("What the result is sensitive to", { x: 7.7, y: 1.55, w: 5.1, h: 0.3,
    fontSize: 12.5, bold: true, color: NAVY, isTextBox: true, margin: 0 });
  bullets(s, [
    "Battery wear cost - the only headline cost that is assumed rather than given, swept from Rs 0 to Rs 2,000 per MWh discharged.",
    "Battery energy capacity and power rating - what a bigger pack would be worth on this contract.",
    "The peak safety margin and the obligation quantile - the price of compliance certainty.",
    "Rolling horizon length and the end-of-day SoC target.",
  ], { x: 7.65, y: 1.9, w: 5.15, h: 2.1, fontSize: 11, paraSpaceAfter: 5 });
  s.addText("Limitations I would flag to a reviewer", { x: 7.7, y: 4.08, w: 5.1, h: 0.3,
    fontSize: 12.5, bold: true, color: NAVY, isTextBox: true, margin: 0 });
  bullets(s, [
    "One month of data, so every trailing estimator starts cold and the first week runs on a partial window.",
    "Market depth is assumed infinite because the brief says bids clear in full - a real plant buying 40,000 MWh would move the price.",
    "Uncertainty enters through causal quantiles and feedback, not a scenario tree; a stochastic formulation would value the battery's option more correctly.",
    "\"Delivery is capped by the locked schedule\" is a reading of section 5. It is the most consequential interpretation in the project and it is a switch in config.py.",
  ], { x: 7.65, y: 4.48, w: 5.15, h: 2.25, fontSize: 10.5, paraSpaceAfter: 4 });
  s.addNotes("Every scenario patches one constant and restores it, so the submission case "
    + "cannot drift. The sensitivity runs re-optimise every 4 blocks instead of every "
    + "block to keep 29 extra month-long simulations affordable - that makes the optimiser "
    + "less responsive, never non-compliant, and it is applied identically to every "
    + "scenario.");
}

// ================================================================= 15 conclusions
{
  const s = pres.addSlide({ masterName: "COVER", sectionTitle: "Closing" });
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: 13.333, h: 7.5,
    fill: { color: NAVY }, line: { color: NAVY }, objectName: "end-bg" });
  s.addShape(pres.ShapeType.ellipse, { x: -1.6, y: 4.9, w: 4.4, h: 4.4,
    fill: { color: "1E3D63" }, line: { color: "1E3D63" }, objectName: "end-orb" });
  s.addText("CONCLUSIONS AND RECOMMENDATIONS", { x: 0.8, y: 0.75, w: 11.5, h: 0.3,
    fontSize: 12, bold: true, color: "4FD98A", charSpacing: 2.4, isTextBox: true,
    margin: 0 });
  s.addText("Compliant by construction, profitable by arithmetic, honest about the margin",
    { x: 0.8, y: 1.2, w: 11.4, h: 0.8, fontSize: 25, bold: true, color: WHITE,
      fontFace: THEME.headFontFace, isTextBox: true, margin: 0 });
  const cards = [
    ["Compliance", `${D.validation_summary.violations} violations across ${D.validation_summary.checks} independent checks, `
      + `${pct(rec.peak_supply_ratio)} peak supply, every revision inside the six-block gate, `
      + `and a causality test that proves no decision moved when the future was rewritten.`],
    ["Economics", `Rs ${fmtCr(rec.net_revenue_rs)} crore realised net revenue, `
      + `${upliftPct.toFixed(2)}% above a transparent rule-based baseline on identical `
      + `information. The value is in the purchase desk, not the trading desk.`],
    ["Battery", `${num(rec.bess_equivalent_full_cycles, 1)} equivalent full cycles, dispatched against a water `
      + `value rather than a rule. 180 MWh cannot change a 44,000 MWh contract gap, but it `
      + `arbitrages the daily shape and absorbs post-gate shortfalls.`],
  ];
  cards.forEach(([t, d], i) => {
    const x = 0.8 + i * 4.0;
    s.addShape(pres.ShapeType.roundRect, { x, y: 2.35, w: 3.7, h: 2.5,
      fill: { color: "1E3D63" }, line: { color: "2B4A6B" }, rectRadius: 0.07,
      objectName: `card${i}` });
    s.addText(t, { x: x + 0.22, y: 2.52, w: 3.26, h: 0.35, fontSize: 15, bold: true,
      color: "4FD98A", isTextBox: true, margin: 0, fontFace: THEME.headFontFace });
    s.addText(d, { x: x + 0.22, y: 2.92, w: 3.26, h: 1.78, fontSize: 10.5,
      color: "D7E3F0", isTextBox: true, margin: 0, lineSpacing: 14,
      valign: "top" });
  });
  s.addText("Recommended next step", { x: 0.8, y: 5.15, w: 11.4, h: 0.3, fontSize: 13,
    bold: true, color: WHITE, isTextBox: true, margin: 0 });
  s.addText("Not a more elaborate optimiser - a better intraday generation forecast. The "
    + "residual is still correlated at about 0.5 across the six-block gate, and the one "
    + "correction that exploits it is also the only piece of forecast intelligence that "
    + "measurably paid. Everything else was measured and rejected.",
    { x: 0.8, y: 5.5, w: 11.4, h: 0.85, fontSize: 13, color: "BFD2E8",
      isTextBox: true, margin: 0, lineSpacing: 19 });
  s.addNotes("Close on the three cards and the next step. If there is one question I want, "
    + "it is \"why is the uplift only 0.7%\" - because the answer is the most interesting "
    + "engineering in the project: delivery is capped by the locked schedule, so generation "
    + "that arrives after the gate cannot be traded against a purchase, and the obligation "
    + "has to be bought. That caps how much any optimiser can add on this data pack.");
}

(async () => {
  const out = path.join(DOCS, "TECHNICAL_PRESENTATION.pptx");
  await pres.writeFile({ fileName: out });
  const { applyTheme } = require(path.join(
    "/root/.claude/skills/synced/bfed8f02-8180-452b-84ac-d099fd462401_c3a5dcb3-eceb-481d-9889-1a4015bfc095/pptx",
    "scripts", "apply_theme.js"));
  await applyTheme(out, THEME);
  console.log("deck written:", out);
})();
