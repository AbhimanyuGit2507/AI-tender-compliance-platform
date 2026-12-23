"""
The document model every bid pack paper is built from: plain JSON blocks, so one stored paper renders to Word
and PDF the same way and can be re-filled without asking the AI again.

Block:  {"t": "h", "level", "runs", "align"} | {"t": "p", "runs", "align", "indent", "list"}
        {"t": "table", "rows": [[runs, ...]], "header": bool, "widths": [pct], "borders": bool}
        {"t": "sign", "rows": ...} (a table that must stay on one page) | {"t": "break"}
Run:    {"x": text, "b", "i", "u"} plus, for filled text, "k":
        "fill"  a value we put in from confirmed facts or the user's answer
        "blank" something the user must still give ("key", "label")
        "hand"  left empty on purpose: written by hand while signing (date, signature, seal)
"""
from __future__ import annotations

import re
from typing import Any

BLANK_TEXT = "__________"


def run(text: str, **style: Any) -> dict:
    return {"x": text, **{k: v for k, v in style.items() if v}}


def blank(key: str, label: str, **style: Any) -> dict:
    return run(f"{BLANK_TEXT} [fill: {label}]", k="blank", key=key, label=label, **style)


def runs_of(content: Any) -> list[dict]:
    if isinstance(content, str):
        return [run(content)] if content else []
    if isinstance(content, dict):
        return [content]
    return list(content or [])


def para(content: Any = "", align: str = "", indent: int = 0, bullet: str = "") -> dict:
    b: dict = {"t": "p", "runs": runs_of(content)}
    if align:
        b["align"] = align
    if indent:
        b["indent"] = indent
    if bullet:
        b["list"] = bullet
    return b


def heading(content: Any, level: int = 1, align: str = "") -> dict:
    return {"t": "h", "level": level, "runs": runs_of(content), **({"align": align} if align else {})}


def table(rows: list[list[Any]], header: bool = True, widths: list[int] | None = None, borders: bool = True) -> dict:
    out = {"t": "table", "rows": [[runs_of(c) for c in r] for r in rows], "header": header, "borders": borders}
    if widths:
        out["widths"] = widths
    return out


def signature(rows: list[list[Any]], widths: list[int]) -> dict:
    """A borderless grid that stays on one page: the signing part of a paper."""
    return {**table(rows, header=False, widths=widths, borders=False), "t": "sign"}


_RUN = re.compile(r"\w{200,}|[\W_]{200,}")


def calm(text: str) -> str:
    """Long unbroken runs of digits, dots, spaces or empty lines cut to 200 characters: no words are lost, and no search gets slow on them."""
    return _RUN.sub(lambda m: m[0][:150] + m[0][-50:], text)


def runs_text(runs: list[dict]) -> str:
    return "".join(r.get("x", "") for r in runs)


def block_text(b: dict) -> str:
    if b["t"] in ("table", "sign"):
        return "\n".join(" | ".join(runs_text(c).replace("\n", " ") for c in row) for row in b["rows"])
    return runs_text(b.get("runs", []))


def blocks_text(blocks: list[dict]) -> str:
    return "\n".join(t for b in blocks if (t := block_text(b)))


def iter_runs(blocks: list[dict]):
    for b in blocks:
        if b["t"] in ("table", "sign"):
            for row in b["rows"]:
                for cell in row:
                    yield from cell
        else:
            yield from b.get("runs", [])


def fields_in(blocks: list[dict]) -> list[dict]:
    """Every fact this paper prints or still needs, once each, in reading order. `blank` tells which are missing."""
    seen: dict[str, dict] = {}
    for r in iter_runs(blocks):
        if r.get("key") and r.get("k") in ("blank", "fill") and r["key"] not in seen:
            seen[r["key"]] = {"key": r["key"], "label": r.get("label") or "Fill this in", "blank": r["k"] == "blank",
                              **{k: r[k] for k in ("ctx", "columns") if r.get(k)}}
    return list(seen.values())


def blanks_in(blocks: list[dict]) -> list[dict]:
    return [f for f in fields_in(blocks) if f["blank"]]


# ── Markdown → blocks (AI-written sections arrive as markdown) ───────

_INLINE = re.compile(r"\*\*\*(.+?)\*\*\*|\*\*(.+?)\*\*|__(?!_)(.+?)__(?!_)|(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])|`([^`]+)`"
                     r"|\[\[ACTION REQUIRED:\s*(.*?)\]\]", re.S)
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def slug(text: str, limit: int = 48) -> str:
    s = re.sub(r"[^\w]+", "-", (text or "").lower(), flags=re.U).strip("-_")
    return s[:limit].strip("-") or "item"


def inline(text: str, prefix: str = "text", **style: Any) -> list[dict]:
    """Bold, italic, code and [[ACTION REQUIRED: ...]] marks as runs; no markdown characters survive."""
    out: list[dict] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append(run(text[pos:m.start()], **style))
        if m.group(6) is not None:
            label = re.sub(r"\s+", " ", m.group(6)).strip().rstrip(".") or "Fill this in"
            out.append(blank(f"{prefix}.{slug(label)}", label[:140]))
        else:
            bold = m.group(1) or m.group(2) or m.group(3)
            if bold:
                out.extend(inline(bold, prefix, **{**style, "b": True, "i": style.get("i") or bool(m.group(1))}))
            elif m.group(4):
                out.extend(inline(m.group(4), prefix, **{**style, "i": True}))
            else:
                out.append(run(m.group(5), **style))
        pos = m.end()
    if pos < len(text):
        out.append(run(text[pos:], **style))
    return [{**r, "x": r["x"].replace("**", "").replace("`", "")} if r.get("k") != "blank" else r for r in out if r["x"]]


def _cells(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def from_markdown(text: str, prefix: str = "text") -> list[dict]:
    """Headings, paragraphs, lists, tables and rules. Anything unknown becomes plain paragraph text."""
    text = re.sub(r"^\s*```\w*\s*$", "", (text or "").replace("\r\n", "\n"), flags=re.M)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    lines = text.split("\n")
    out: list[dict] = []
    buf: list[str] = []
    item: dict | None = None  # the list item a plain next line continues

    def flush() -> None:
        if buf:
            out.append(para(inline(" ".join(s.strip() for s in buf), prefix)))
            buf.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s or re.fullmatch(r"([-*_=═─]\s*){3,}", s):
            flush()
            item = None
        elif m := re.match(r"^(#{1,6})\s*(.+?)\s*#*$", s):
            flush()
            out.append(heading(inline(m.group(2), prefix), min(len(m.group(1)), 4)))
            item = None
        elif s.count("|") >= 2 and i + 1 < len(lines) and _TABLE_RULE.match(lines[i + 1]):
            flush()
            rows = [_cells(s)]
            i += 2
            while i < len(lines) and lines[i].count("|") >= 1 and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            width = max(len(r) for r in rows)
            out.append(table([[inline(c, prefix) for c in r + [""] * (width - len(r))] for r in rows]))
            continue
        elif m := re.match(r"^(\s*)(?:[-*+•]\s+)(.+)$", line):
            flush()
            out.append(para(inline(m.group(2), prefix), indent=min(len(m.group(1)) // 2, 3), bullet="bullet"))
            item = out[-1]
        elif re.match(r"^(\d{1,2}|[a-z]|[ivx]{1,4})[.)]\s+", s, re.I) and len(s) > 3:
            flush()
            out.append(para(inline(s, prefix), indent=1))
            item = out[-1]
        elif s.startswith(">"):
            flush()
            out.append(para(inline(s.lstrip("> "), prefix), indent=1))
        elif item is not None:
            item["runs"] += [run(" "), *inline(s, prefix)]
        else:
            buf.append(s.strip("|"))
        i += 1
    flush()
    return out
