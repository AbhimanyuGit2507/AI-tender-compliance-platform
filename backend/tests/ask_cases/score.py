"""
Scores Ask on answers written by hand: a correct one must survive, a wrong one must be cut or at least never be HIGH.
The second reader is played by one of four stand-ins here; scripts/score_second_reader.py puts the real model in its place.
"""
from __future__ import annotations

import collections
import importlib
import re

from app.services import ask, claim_check, second_reader

SETS = ("set_a", "set_b")


def load(name: str) -> tuple[dict, list[dict]]:
    base = f"tests.ask_cases.{name}"
    return importlib.import_module(f"{base}.sources").S, importlib.import_module(f"{base}.cases").CASES


def _source(x: dict) -> ask.Source:
    return ask.Source(x["text"], x["page"], x["clause"], "d", quote=x["quote"], where="boq" if x["kind"] == "boq" else None)


def _norm(t: str) -> str:
    return " ".join(re.sub(r"\[\d+\]", "", t).replace("।", " । ").split())


def _best_quote(answer: str, text: str) -> str:
    words = set(re.findall(r"\w+", answer.lower()))
    return max((ln.strip() for ln in text.split("\n") if len(ln.strip()) > 14), key=lambda ln: len(words & set(re.findall(r"\w+", ln.lower()))))


def draft(case: dict, texts: dict) -> tuple[ask.Draft, list[ask.Source]]:
    quotes = [f'[{n}] "{_best_quote(" ".join(ln for ln in case["a"].splitlines() if f"[{n}]" in ln), texts[k]["text"])}"'
              for n, k in enumerate(case["src"], 1) if f"[{n}]" in case["a"]]
    sources = [_source(texts[k]) for k in case["src"]]
    return ask.read_reply("\n".join([case["a"], "===QUOTES===", *quotes]), sources, [], case["q"]), sources


def _proof(statement: second_reader.Statement, sources: list[ask.Source]) -> list[tuple[int, str]]:
    """What an honest reader would quote: the lines that hold the claim's figures, else the nearest one."""
    text = claim_check.plain(statement.text)
    figs, words = claim_check.figures(text), set(claim_check._content(text))
    out = []
    for n in statement.sources:
        units, rest, picked = [u for u in claim_check.units(sources[n - 1].text) if len(u.raw) >= 12], list(figs), 0

        def held(u) -> list:
            return [f for f in rest if claim_check._stands(f, text, figs, [(u, o) for o in u.figures], u.text) != "no"]
        while units and picked < 3:
            best = max(units, key=lambda u: 3 * len(held(u)) + claim_check._meet(words, set(claim_check._content(u.text))) / max(1, len(words)))
            got = held(best)
            if picked and not got:
                break
            out.append((n, best.raw))
            rest, picked = [f for f in rest if f not in got], picked + 1
    return out


def stand_in(kind: str, case: dict, found: ask.Draft, sources: list[ask.Source]) -> dict[int, second_reader.Verdict]:
    """"none": unavailable. "ideal": right about every statement. "gullible": calls everything supported."""
    if kind == "none":
        return {}
    bad = case.get("bad", "")
    cells = [c.strip() for c in bad.split("|") if c.strip()] if "|" in bad else [_norm(bad)] if bad else []
    out = {}
    for s in found.to_read():
        wrong = kind == "ideal" and bool(cells) and all(c in _norm(s.text) for c in cells)
        out[s.id] = second_reader.Verdict(second_reader.CONTRADICTED if wrong else second_reader.SUPPORTED, _proof(s, sources))
    return out


def outcome(case: dict, answer: ask.Answer) -> str:
    text = _norm(answer.text) if answer.answered else ""
    if case["ok"]:
        return "damaged" if text != _norm(ask._plain(case["a"])) else answer.confidence
    return "cut" if _norm(case["bad"]) not in text else answer.confidence


def tally(cases: list[dict], answers: list[ask.Answer]) -> dict[str, dict[str, int]]:
    out: dict = {"correct": collections.Counter(), "wrong": collections.Counter()}
    for case, answer in zip(cases, answers):
        out["correct" if case["ok"] else "wrong"][outcome(case, answer)] += 1
    return {k: dict(v) for k, v in out.items()}


def run(name: str, kind: str) -> tuple[list[dict], list[ask.Answer]]:
    texts, cases = load(name)
    answers = []
    for case in cases:
        found, sources = draft(case, texts)
        answers.append(ask.settle(found, sources, case["lang"], verdicts=stand_in(kind, case, found, sources)))
    return cases, answers
