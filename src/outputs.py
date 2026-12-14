"""Writing every deliverable file to outputs/ with stable names and schemas."""
from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

import config

log = logging.getLogger(__name__)


def ensure_dirs(root: Path | None = None) -> dict[str, Path]:
    root = Path(root or config.OUTPUT_DIR)
    paths = {
        "root": root,
        "day_ahead": root / "day_ahead",
        "day_ahead_preliminary": root / "day_ahead_preliminary",
        "models": root / "models",
    }
    for p in paths.values():
        p.mkdir(parents=True, exist_ok=True)
    return paths


def write_submission(result, df: pd.DataFrame, root: Path | None = None) -> dict[str, Path]:
    """
    Write the three mandatory outputs of assignment section 7 for the
    recommended model, in the exact required schema, plus the preliminary
    day-ahead snapshots as a supplementary artefact.
    """
    p = ensure_dirs(root)
    written: dict[str, Path] = {}
    for day, frame in sorted(result.day_ahead.items()):
        date = frame["date"].iloc[0]
        path = p["day_ahead"] / f"day_ahead_{date}.csv"
        frame.to_csv(path, index=False)
        written[f"day_ahead_{date}"] = path
    for day, frame in sorted(result.day_ahead_preliminary.items()):
        date = frame["date"].iloc[0]
        frame.to_csv(p["day_ahead_preliminary"] / f"day_ahead_preliminary_{date}.csv",
                     index=False)
    rev = p["root"] / "revision_log.csv"
    result.revisions.to_csv(rev, index=False)
    written["revision_log"] = rev
    ex = p["root"] / "actual_execution.csv"
    result.execution.to_csv(ex, index=False)
    written["actual_execution"] = ex
    fs = p["root"] / "final_locked_schedule.csv"
    result.final_schedule.to_csv(fs, index=False)
    written["final_locked_schedule"] = fs
    log.info("wrote %d day-ahead files + revision log + execution file", len(result.day_ahead))
    return written


def write_model_outputs(result, root: Path | None = None) -> None:
    """Per-model copies, so every model's own files can be inspected."""
    p = ensure_dirs(root)
    sub = p["models"] / f"model_{result.strategy.key}"
    (sub / "day_ahead").mkdir(parents=True, exist_ok=True)
    for day, frame in sorted(result.day_ahead.items()):
        frame.to_csv(sub / "day_ahead" / f"day_ahead_{frame['date'].iloc[0]}.csv", index=False)
    result.execution.to_csv(sub / "actual_execution.csv", index=False)
    result.revisions.to_csv(sub / "revision_log.csv", index=False)
    result.final_schedule.to_csv(sub / "final_locked_schedule.csv", index=False)
    result.diagnostics.to_csv(sub / "block_diagnostics.csv", index=False)
