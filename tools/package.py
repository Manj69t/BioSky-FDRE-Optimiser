"""
Assemble the deliverables into the folder structure the brief asks for and zip it.

    python tools/package.py

Creates deliverables/ with six folders and BioSky-FDRE-Optimiser.zip next to it.
SUBMIT_THESE.md inside says which folders go to the company and which are personal.
"""
from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "deliverables"
FOLDERS = ["Submission", "Source_Code", "Outputs", "Dashboard", "Documentation",
           "Interview_Preparation"]

SUBMIT_NOTE = """# What to submit, and what is for me

## Send to the company

| Folder | Contents |
|---|---|
| `Submission/` | the three mandatory outputs of section 7: the 30 day-ahead schedules, the revision log and the actual execution file, plus the validation report and the headline results |
| `Source_Code/` | the complete, runnable project - `pip install -r requirements.txt`, then `python main.py` |
| `Outputs/` | every generated CSV, the data-quality workbook, the per-model output sets and the figures |
| `Dashboard/` | the Streamlit application. It is a Streamlit app, not a plain script: run `streamlit run dashboard/app.py` from `Source_Code/`, or double-click `Dashboard/run_dashboard.bat` on Windows. See `Dashboard/README.md`. |
| `Documentation/` | the technical presentation (PPTX and PDF), the technical report (PDF), the assumptions and the requirement traceability |

## Keep for myself

| Folder | Contents |
|---|---|
| `Interview_Preparation/` | my own preparation notes - explanations, equations, slide-by-slide script and 45 practice questions. **Not part of the submission.** |

## Note on the data pack

`Source_Code/data/` is intentionally empty apart from a `.gitkeep`. The company's dataset is
not redistributed. To run the project, drop the three CSV files into that folder with the
names given in the README under "Dataset placement".

## Publishing to GitHub

```bash
cd Source_Code
git init
git add .
git commit -m "FDRE dispatch decision optimiser: rolling-horizon MILP, validation and dashboard"
git branch -M main
git remote add origin https://github.com/<username>/BioSky-FDRE-Optimiser.git
git push -u origin main
```

`.gitignore` already excludes the data pack and the generated artefacts. If the reviewer
wants the generated outputs committed as well, delete the last three lines of `.gitignore`
before the first `git add`.
"""


DASHBOARD_NOTE = """# Running the dashboard

This is a **Streamlit** application, not a plain Python script.
`python app.py` will not work - it needs the Streamlit runtime.

## Windows

Double-click `run_dashboard.bat`, or from a terminal:

```bat
cd ..\\Source_Code
pip install -r requirements.txt
streamlit run dashboard\\app.py
```

## macOS / Linux

```bash
cd ../Source_Code
pip install -r requirements.txt
streamlit run dashboard/app.py
```

It opens at http://localhost:8501.

## Where the numbers come from

The app reads the generated CSVs. It looks for them in this order:

1. `Source_Code/outputs/` - filled when you run `python main.py`
2. `../Outputs/` - the results already included in this bundle

So it works straight out of the bundle without re-running anything. A page whose
file is missing says so rather than inventing a figure.

The copy of `app.py` in this folder is the same file as
`Source_Code/dashboard/app.py`; it finds the project root by searching upward,
so either copy can be launched.
"""

DASHBOARD_BAT = """@echo off
REM Launches the BioSky dispatch dashboard on Windows.
cd /d "%~dp0..\\Source_Code"
echo Starting the dashboard... it will open at http://localhost:8501
streamlit run dashboard\\app.py
pause
"""


def copy_tree(src: Path, dst: Path, ignore=None) -> None:
    if src.exists():
        shutil.copytree(src, dst, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(*(ignore or [])))


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    for f in FOLDERS:
        (OUT / f).mkdir(parents=True, exist_ok=True)

    # ---- Submission: only the mandatory files, plus the proof they are clean
    sub = OUT / "Submission"
    copy_tree(ROOT / "outputs" / "day_ahead", sub / "day_ahead")
    for name in ["revision_log.csv", "actual_execution.csv", "validation_report.csv",
                 "headline_results.csv", "monthly_summary.csv", "daily_summary.csv",
                 "model_comparison.csv"]:
        p = ROOT / "outputs" / name
        if p.exists():
            shutil.copy2(p, sub / name)

    # ---- Source_Code: a runnable project, without generated artefacts
    code = OUT / "Source_Code"
    for name in ["main.py", "config.py", "requirements.txt", "README.md",
                 ".gitignore", "PROJECT_STATUS.md", "pytest.ini"]:
        p = ROOT / name
        if p.exists():
            shutil.copy2(p, code / name)
    copy_tree(ROOT / "src", code / "src", ["__pycache__", "*.pyc"])
    copy_tree(ROOT / "tests", code / "tests", ["__pycache__", "*.pyc", ".pytest_cache"])
    copy_tree(ROOT / "tools", code / "tools", ["__pycache__"])
    copy_tree(ROOT / "dashboard", code / "dashboard", ["__pycache__"])
    (code / "data").mkdir(exist_ok=True)
    (code / "data" / ".gitkeep").write_text("", encoding="utf-8")
    (code / "outputs").mkdir(exist_ok=True)
    (code / "figures").mkdir(exist_ok=True)
    (code / "documents").mkdir(exist_ok=True)

    # ---- Outputs: everything generated
    copy_tree(ROOT / "outputs", OUT / "Outputs")
    copy_tree(ROOT / "figures", OUT / "Outputs" / "figures")

    # ---- Dashboard
    copy_tree(ROOT / "dashboard", OUT / "Dashboard", ["__pycache__"])
    (OUT / "Dashboard" / "README.md").write_text(DASHBOARD_NOTE, encoding="utf-8")
    (OUT / "Dashboard" / "run_dashboard.bat").write_text(DASHBOARD_BAT, encoding="utf-8")

    # ---- Documentation
    doc = OUT / "Documentation"
    for pattern in ["TECHNICAL_PRESENTATION.pptx", "TECHNICAL_PRESENTATION.pdf",
                    "TECHNICAL_REPORT.pdf", "ASSUMPTIONS.md",
                    "REQUIREMENT_TRACEABILITY.md", "REQUIREMENT_TRACEABILITY.csv"]:
        p = ROOT / "documents" / pattern
        if p.exists():
            shutil.copy2(p, doc / pattern)
    for pattern in ["fig01*", "fig02*", "fig03*", "fig07*", "fig08*", "fig09*"]:
        for p in (ROOT / "figures").glob(pattern):
            shutil.copy2(p, doc / p.name)

    # ---- Interview preparation
    p = ROOT / "documents" / "INTERVIEW_PREPARATION.md"
    if p.exists():
        shutil.copy2(p, OUT / "Interview_Preparation" / p.name)

    (OUT / "SUBMIT_THESE.md").write_text(SUBMIT_NOTE, encoding="utf-8")

    # ---- zip
    zip_path = ROOT / "BioSky-FDRE-Optimiser.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(OUT.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(OUT.parent))
    n = sum(1 for f in OUT.rglob("*") if f.is_file())
    print(f"packaged {n} files into {OUT}")
    print(f"zip: {zip_path}  ({zip_path.stat().st_size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
