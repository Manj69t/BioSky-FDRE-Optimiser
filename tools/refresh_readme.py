"""
Rewrite the results table in README.md from the generated outputs, so the
headline numbers in the documentation can never drift from the simulation.

    python tools/refresh_readme.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

START = "<!-- RESULTS:START -->"
END = "<!-- RESULTS:END -->"

ROWS = [
    ("Monthly net revenue", "net_revenue_rs", lambda v: f"Rs {v / 1e7:,.2f} cr"),
    ("FDRE energy revenue", "fdre_revenue_rs", lambda v: f"Rs {v / 1e7:,.2f} cr"),
    ("Market position, net", "market_net_revenue_rs", lambda v: f"Rs {v / 1e7:,.2f} cr"),
    ("DSM penalties", "dsm_penalty_rs", lambda v: f"Rs {v / 1e5:,.1f} lakh"),
    ("Battery wear cost (assumed basis)", "bess_wear_cost_rs", lambda v: f"Rs {v / 1e5:,.1f} lakh"),
    ("FDRE energy delivered", "fdre_delivered_mwh", lambda v: f"{v:,.0f} MWh"),
    ("Curtailed generation", "curtailed_mwh", lambda v: f"{v:,.0f} MWh"),
    ("Monthly peak supply ratio", "peak_supply_ratio", lambda v: f"{100 * v:.1f}%"),
    ("Battery equivalent full cycles", "bess_equivalent_full_cycles", lambda v: f"{v:.2f}"),
    ("**Rule violations**", "constraint_violations", lambda v: f"**{int(v)}**"),
    ("Uplift against the baseline", "uplift_vs_baseline_pct",
     lambda v: "-" if abs(v) < 1e-9 else f"**+{v:.2f}%**" if v > 0 else f"{v:.2f}%"),
]


def main() -> int:
    comp = pd.read_csv(config.OUTPUT_DIR / "model_comparison.csv")
    names = {"A": "Model A (rule-based)", "B": "Model B (deterministic MILP)",
             "C": "**Model C (forecast-aware)**"}
    keys = list(comp["strategy"])
    lines = ["| Metric | " + " | ".join(names.get(k, k) for k in keys) + " |",
             "|---" * (len(keys) + 1) + "|"]
    for label, col, fmt in ROWS:
        if col not in comp.columns:
            continue
        cells = []
        for _, r in comp.iterrows():
            v = r[col]
            cells.append("-" if pd.isna(v) else fmt(float(v)))
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    table = "\n".join(lines)

    path = ROOT / "README.md"
    text = path.read_text(encoding="utf-8")
    block = f"{START}\n{table}\n{END}"
    if START in text and END in text:
        text = re.sub(re.escape(START) + r".*?" + re.escape(END), block, text,
                      flags=re.S)
    else:  # first run: replace the hand-written table
        text = re.sub(r"\| Metric \| Model A.*?\n\n", block + "\n\n", text, flags=re.S)
    path.write_text(text, encoding="utf-8")
    print("README results table refreshed from outputs/model_comparison.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
