"""
Live progress of long work (reading a tender, making a bid file): what is happening, how much is done, time left.

Kept in memory: reads and bid files run inside the web process. After a restart the job starts again and so does its
progress. The time left comes from how long each kind of step has been taking on this server, so it adjusts to a slow
or a fast one. `percent` is time spent / (time spent + time left), so the bar and the time left always agree.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

# Seconds one unit of each stage takes, until this server has measured its own.
_seconds: dict[str, float] = {
    "download": 4.0, "pages": 0.5, "tables": 9.0, "scans": 12.0, "facts": 18.0, "index": 15.0,
    "forms": 10.0, "sections": 25.0, "papers": 6.0,
}
_FORGET_AFTER = 2 * 3600.0
_live: dict[str, "Progress"] = {}


@dataclass
class _Stage:
    total: int
    done: int = 0
    began: float | None = None
    last: float = 0.0
    ended: bool = False


class Progress:
    """`plan` names the stages to come, `start` enters one, `step` counts a finished unit. Safe to call from a thread."""

    def __init__(self, started: float | None = None, floor: float = 0.0, files_done: int = 0, files_total: int = 1):
        self.started = started or time.time()
        self.floor = floor
        self.files_done, self.files_total = files_done, max(files_total, 1)
        self.stages: dict[str, _Stage] = {}
        self.current: str | None = None
        self.finished = False
        self.touched = time.time()

    def plan(self, **totals: int) -> None:
        """Stages in the order they will run, with their size. A size may be corrected later; 0 leaves the stage out."""
        for name, total in totals.items():
            if name in self.stages:
                self.stages[name].total = max(total, self.stages[name].done)
            else:
                self.stages[name] = _Stage(total)

    def start(self, name: str, total: int | None = None) -> None:
        self._end(self.current)
        stage = self.stages.setdefault(name, _Stage(1))
        if total is not None:
            stage.total = max(total, 0)
        stage.began = stage.last = self.touched = time.time()
        stage.ended = False
        self.current = name

    def step(self, name: str, n: int = 1) -> None:
        if stage := self.stages.get(name):
            stage.done = min(stage.done + n, max(stage.total, stage.done))
            stage.last = self.touched = time.time()

    def add(self, name: str, n: int = 1) -> None:
        """More units turned out to be needed."""
        if stage := self.stages.get(name):
            stage.total += n

    def _end(self, name: str | None) -> None:
        stage = self.stages.get(name or "")
        if stage is None or stage.ended:
            return
        stage.ended = True
        if stage.began and stage.done:
            _seconds[name] = 0.5 * _seconds.get(name, 5.0) + 0.5 * (time.time() - stage.began) / stage.done

    def finish(self) -> None:
        self._end(self.current)
        self.finished, self.touched = True, time.time()

    def _left(self, now: float) -> float:
        left = 0.0
        for name, s in self.stages.items():
            if s.ended:
                continue
            units, usual = max(s.total - s.done, 0), _seconds.get(name, 5.0)
            if s.began is None:
                left += units * usual
                continue
            each = (now - s.began) / s.done if s.done else usual
            each = 0.5 * each + 0.5 * usual if s.done else each
            expected = units * each - (now - s.last)
            left += max(expected, units * each * 0.15)
        return left

    def snapshot(self) -> dict:
        now = time.time()
        spent, left = max(now - self.started, 0.0), self._left(now)
        share = 1.0 if self.finished else spent / (spent + left) if self.stages and spent + left > 0 else 0.0
        others = self.files_total - self.files_done - 1
        if others > 0 and not self.finished:  # the tender's other files are read after this one
            share = (self.files_done + share) / self.files_total
        self.floor = max(self.floor, 100.0 if self.finished else min(share * 100, 97.0))
        s = self.stages.get(self.current or "")
        return {
            "stage": self.current, "done": s.done if s else 0, "total": s.total if s else 0, "percent": round(self.floor),
            "elapsed_seconds": round(spent), "eta_seconds": None if self.finished or not self.stages or self.current == "retry" else max(1, round(left)),
            "file": self.files_done + 1, "files": self.files_total,
        }


def _key(kind: str, tender_id: uuid.UUID | str) -> str:
    return f"{kind}:{tender_id}"


def begin(kind: str, tender_id: uuid.UUID | str, *, files_done: int = 0, files_total: int = 1) -> Progress:
    """A new attempt at unfinished work keeps its clock, and its bar does not go back."""
    now = time.time()
    for k in [k for k, p in _live.items() if now - p.touched > _FORGET_AFTER]:
        _live.pop(k, None)
    old = _live.get(_key(kind, tender_id))
    keep = old is not None and not old.finished
    p = Progress(old.started if keep else None, old.floor if keep else 0.0, files_done, files_total)
    _live[_key(kind, tender_id)] = p
    return p


def current(kind: str, tender_id: uuid.UUID | str) -> Progress | None:
    p = _live.get(_key(kind, tender_id))
    return p if p and not p.finished else None


def end(kind: str, tender_id: uuid.UUID | str) -> None:
    if p := _live.pop(_key(kind, tender_id), None):
        p.finish()


def snapshot(kind: str, tender_id: uuid.UUID | str) -> dict | None:
    p = current(kind, tender_id)
    return p.snapshot() if p else None
