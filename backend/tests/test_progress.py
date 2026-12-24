"""The bar never goes back, always agrees with the time left, and follows the speed of this server."""
import uuid

import pytest

from app.services import progress
from app.services.progress import Progress


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(progress.time, "time", lambda: now["t"])
    monkeypatch.setattr(progress, "_seconds", {"pages": 1.0, "tables": 6.0, "facts": 14.0, "index": 1.5})
    monkeypatch.setattr(progress, "_live", {})
    return now


def test_percent_grows_and_the_time_left_shrinks(clock):
    p = Progress()
    p.plan(pages=10, tables=2, facts=4, index=2)
    p.start("pages")
    seen = []
    for stage, units, each in (("pages", 10, 1), ("tables", 2, 6), ("facts", 4, 14), ("index", 2, 2)):
        p.start(stage)
        for _ in range(units):
            clock["t"] += each
            p.step(stage)
            seen.append(p.snapshot())
    percents = [s["percent"] for s in seen]
    assert percents == sorted(percents) and percents[0] < 10 and 90 <= percents[-1] <= 97
    assert seen[-1]["eta_seconds"] < seen[0]["eta_seconds"] / 10
    assert seen[3] | {"stage": "pages", "done": 4, "total": 10} == seen[3]


def test_a_stuck_step_never_reaches_the_end(clock):
    p = Progress()
    p.plan(facts=1)
    p.start("facts")
    clock["t"] += 3600
    s = p.snapshot()
    assert s["percent"] <= 97 and s["eta_seconds"] >= 1 and s["elapsed_seconds"] == 3600


def test_nothing_planned_yet_is_not_nearly_done(clock):
    p = Progress()
    clock["t"] += 3
    assert p.snapshot() | {"percent": 0, "eta_seconds": None} == p.snapshot()
    p.plan(facts=10)
    p.start("facts")
    clock["t"] += 3
    assert p.snapshot()["percent"] < 10


def test_a_slow_server_is_learned(clock):
    p = Progress()
    p.start("pages", 10)
    clock["t"] += 90
    p.step("pages", 10)
    p.start("tables", 0)
    assert progress._seconds["pages"] == pytest.approx(5.0)


def test_a_second_attempt_keeps_the_clock_and_the_bar(clock):
    tender = uuid.uuid4()
    p = progress.begin("read", tender)
    p.plan(facts=2)
    p.start("facts")
    clock["t"] += 20
    p.step("facts")
    before = progress.snapshot("read", tender)
    p.start("retry", 0)
    clock["t"] += 30
    waiting = progress.snapshot("read", tender)
    assert waiting["stage"] == "retry" and waiting["eta_seconds"] is None
    again = progress.begin("read", tender)
    again.plan(pages=5, facts=9)
    after = progress.snapshot("read", tender)
    assert after["percent"] >= before["percent"] and after["elapsed_seconds"] == 50
    progress.end("read", tender)
    assert progress.snapshot("read", tender) is None and progress.begin("read", tender).started == clock["t"]


def test_other_files_of_the_tender_hold_the_bar_back(clock):
    p = Progress(files_done=0, files_total=3)
    p.plan(pages=1)
    p.start("pages")
    clock["t"] += 100
    assert p.snapshot()["percent"] <= 33 and p.snapshot()["files"] == 3
