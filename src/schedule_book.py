"""
The schedule book: the single source of truth for what is currently committed,
plus the revision log required by output 2.

A quantity may only be written for a target block that is still open at the
decision block (target >= decision + LOCK blocks).  Any attempt to write a
locked block raises, so a gate-closure bug cannot pass silently.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config

ITEMS = ("FDRE", "RTM sell", "RTM buy", "DAM sell", "DAM buy")


class LockViolation(RuntimeError):
    pass


@dataclass
class ScheduleBook:
    n: int
    fdre: np.ndarray = field(default=None)
    dam_sell: np.ndarray = field(default=None)
    dam_buy: np.ndarray = field(default=None)
    rtm_sell: np.ndarray = field(default=None)
    rtm_buy: np.ndarray = field(default=None)
    dam_locked: np.ndarray = field(default=None)
    planned: np.ndarray = field(default=None)       # a day-ahead plan exists
    snapshotted: np.ndarray = field(default=None)   # output-1 snapshot taken
    revisions: list[dict] = field(default_factory=list)
    tol: float = 1e-6

    def __post_init__(self):
        z = lambda: np.zeros(self.n)                                  # noqa: E731
        self.fdre = z() if self.fdre is None else self.fdre
        self.dam_sell, self.dam_buy = z(), z()
        self.rtm_sell, self.rtm_buy = z(), z()
        self.dam_locked = np.zeros(self.n, dtype=bool)
        self.planned = np.zeros(self.n, dtype=bool)
        self.snapshotted = np.zeros(self.n, dtype=bool)

    # ------------------------------------------------------------------
    def array(self, item: str) -> np.ndarray:
        return {"FDRE": self.fdre, "DAM sell": self.dam_sell, "DAM buy": self.dam_buy,
                "RTM sell": self.rtm_sell, "RTM buy": self.rtm_buy}[item]

    def set(self, target: int, item: str, value: float, decision_block: int,
            reason: str, enforce_lock: bool = True) -> bool:
        """
        Write one quantity.  Returns True when the write was logged as a
        revision (i.e. it changed a quantity that had already been published in
        a day-ahead snapshot).
        """
        arr = self.array(item)
        value = float(max(0.0, value))
        if enforce_lock and item in ("FDRE", "RTM sell", "RTM buy"):
            if target < decision_block + config.FDRE_LOCK_BLOCKS:
                raise LockViolation(
                    f"{item} of block {target} is locked at decision block {decision_block} "
                    f"(needs target >= {decision_block + config.FDRE_LOCK_BLOCKS})")
        if enforce_lock and item in ("DAM sell", "DAM buy") and self.dam_locked[target]:
            raise LockViolation(f"{item} of block {target} is DAM-locked")
        old = float(arr[target])
        if abs(old - value) <= self.tol:
            return False
        arr[target] = value
        if self.snapshotted[target]:
            self.revisions.append({
                "decision_block": decision_block, "target_block": target,
                "item": item, "old_quantity": round(old, 6),
                "new_quantity": round(value, 6), "reason": reason})
            return True
        return False

    def lock_dam(self, blocks: np.ndarray) -> None:
        self.dam_locked[blocks] = True

    def mark_planned(self, blocks: np.ndarray) -> None:
        self.planned[blocks] = True

    def mark_snapshotted(self, blocks: np.ndarray) -> None:
        self.snapshotted[blocks] = True

    @property
    def last_planned_block(self) -> int:
        idx = np.flatnonzero(self.planned)
        return int(idx[-1]) if len(idx) else -1

    def revision_log(self) -> pd.DataFrame:
        cols = ["decision_block", "target_block", "item", "old_quantity",
                "new_quantity", "reason"]
        if not self.revisions:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame(self.revisions)[cols]
