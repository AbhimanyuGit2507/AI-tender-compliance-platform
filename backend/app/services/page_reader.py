"""
Pages of a notice in an Indian language, read from their picture. Used for scans and for files whose letters come out scrambled.

Sarvam reads them when its key is set (paid by the page, tender files only). Otherwise Tesseract does, on this server and
for free. Tesseract gets letters of these scripts right but swaps figures in Hindi and Marathi, and a wrong figure can lose
a bid, so every figure is read a second time with the English model; where the two disagree the figure is reported.
"""
from __future__ import annotations

import asyncio
import functools
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

import structlog

from app.services.languages import LANGUAGES, fold_digits

logger = structlog.get_logger(__name__)

DPI = 200            # 300 costs twice the time and reads no better
PAGE_SECONDS = 240   # a page on a very small server
_FIGURE = re.compile(r"\d")
_ENV = {"OMP_THREAD_LIMIT": "1", "PATH": os.environ.get("PATH", ""), **({"TESSDATA_PREFIX": os.environ["TESSDATA_PREFIX"]} if "TESSDATA_PREFIX" in os.environ else {})}


@dataclass
class ReadPage:
    text: str
    doubtful: list[str] = field(default_factory=list)  # figures the two readings do not agree on


@functools.lru_cache(maxsize=1)
def installed() -> frozenset[str]:
    """Languages Tesseract can read on this machine; empty when it is not installed."""
    if not shutil.which("tesseract"):
        return frozenset()
    out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, env=_ENV, timeout=20)
    return frozenset((out.stdout + out.stderr).split("\n")[1:]) - {""}


def can_read(language: str) -> bool:
    return {LANGUAGES[language].tesseract, "eng"} <= installed()


def _run(png: bytes, model: str, *extra: str) -> str:
    # nice: people using the site go before a page being read
    done = subprocess.run(["nice", "-n", "15", "tesseract", "-", "-", "-l", model, "--psm", "3", *extra],
                          input=png, capture_output=True, env=_ENV, timeout=PAGE_SECONDS)
    if done.returncode:
        raise RuntimeError(done.stderr.decode(errors="replace")[:200])
    return done.stdout.decode(errors="replace")


@dataclass
class _Word:
    line: tuple[int, int, int]
    left: int
    top: int
    right: int
    bottom: int
    conf: float
    text: str


def _words(tsv: str) -> list[_Word]:
    out = []
    for row in tsv.split("\n")[1:]:
        c = row.split("\t")
        if len(c) >= 12 and c[0] == "5" and c[11].strip():
            x, y, w, h = map(int, c[6:10])
            out.append(_Word((int(c[2]), int(c[3]), int(c[4])), x, y, x + w, y + h, float(c[10]), c[11].strip()))
    return out


def _plain_figure(text: str) -> str:
    return re.sub(r"\D", "", fold_digits(text))


def _second_look(word: _Word, english: list[_Word]) -> _Word | None:
    """The English reading of the same spot, when it is a figure."""
    best, most = None, 0
    for e in english:
        wide, high = min(word.right, e.right) - max(word.left, e.left), min(word.bottom, e.bottom) - max(word.top, e.top)
        if wide > 0 and high > 0 and wide * high > most:
            best, most = e, wide * high
    if best is None or most < 0.4 * (word.right - word.left) * (word.bottom - word.top):
        return None
    letters = len(re.findall("[A-Za-z]", best.text))
    return best if _FIGURE.search(best.text) and letters <= 2 else None


def _settle_figures(words: list[_Word], english: list[_Word]) -> list[str]:
    doubtful = []
    for w in words:
        plain = fold_digits(w.text)
        if not _FIGURE.search(plain):
            continue
        native = plain != w.text  # written in the script's own digits, which the English model cannot read
        second = None if native else _second_look(w, english)
        if second is None:
            if w.conf < (70 if native else 80):
                doubtful.append(plain)
            continue
        if _plain_figure(second.text) == _plain_figure(w.text):
            continue
        if second.conf >= 60:
            w.text = second.text if not re.search("[A-Za-z]", second.text) else w.text
        if abs(second.conf - w.conf) < 25 or second.conf < 60:
            doubtful.append(fold_digits(w.text))
    return doubtful


def _layout(words: list[_Word]) -> str:
    """Lines as they stand on the page; a wide gap in a line is a table column."""
    lines: dict[tuple[int, int, int], list[_Word]] = {}
    for w in words:
        lines.setdefault(w.line, []).append(w)
    out, block = [], None
    for key, ws in lines.items():
        if block is not None and key[:2] != block:
            out.append("")
        block = key[:2]
        height = max(1, sum(w.bottom - w.top for w in ws) / len(ws))
        line = ws[0].text
        for a, b in zip(ws, ws[1:]):
            line += ("   " if b.left - a.right > 2.5 * height else " ") + b.text
        out.append(line)
    return "\n".join(out)


def read_locally(png: bytes, language: str) -> ReadPage:
    words = _words(_run(png, f"{LANGUAGES[language].tesseract}+eng", "tsv"))
    doubtful: list[str] = []
    if any(_FIGURE.search(fold_digits(w.text)) for w in words):
        doubtful = _settle_figures(words, _words(_run(png, "eng", "tsv")))
    return ReadPage(_layout(words), sorted(set(doubtful)))


@dataclass
class PlainPage:
    text: str
    clear: bool      # the reader was sure of its words; a blurred photo is better given to a vision model


def read_locally_plain(png: bytes) -> PlainPage:
    """A page in any language, for papers whose figures the user confirms: one reading, no second look."""
    model = next((x.tesseract for x in LANGUAGES.values() if x.script == (script_of(png) or "Latin")), None)
    words = _words(_run(png, f"{model}+eng" if model and model in installed() else "eng", "tsv"))
    sure = [w.conf for w in words if len(w.text) > 2]
    return PlainPage(_layout(words), len(sure) >= 15 and sum(sure) / len(sure) >= 80)


async def read_plain(png: bytes) -> PlainPage | None:
    if "eng" not in installed():
        return None
    try:
        return await asyncio.to_thread(read_locally_plain, png)
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        logger.warning("page_reader_failed", language="any", error=str(exc)[:200])
        return None


def picture(page, dpi: int = DPI) -> bytes:
    import pymupdf
    scale = min(dpi / 72, 3000 / max(page.rect.width, page.rect.height, 1))  # a poster-size page must not fill the memory
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False).tobytes("png")


def script_of(png: bytes) -> str | None:
    """The script a page is printed in, from the shape of its letters; None when that is not clear."""
    if "osd" not in installed():
        return None
    try:
        done = subprocess.run(["nice", "-n", "15", "tesseract", "-", "-", "--psm", "0", "-l", "osd"], input=png,
                              capture_output=True, env=_ENV, timeout=60)
    except (subprocess.TimeoutExpired, OSError):
        return None
    said = (done.stdout + done.stderr).decode(errors="replace")
    script, sure = re.search(r"Script: (\w+)", said), re.search(r"Script confidence: ([\d.]+)", said)
    return script.group(1) if script and sure and float(sure.group(1)) >= 1.0 else None


async def read_page(png: bytes, language: str) -> ReadPage | None:
    """None when this page cannot be read here."""
    if not can_read(language):
        return None
    try:
        return await asyncio.to_thread(read_locally, png, language)
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        logger.warning("page_reader_failed", language=language, error=str(exc)[:200])
        return None
