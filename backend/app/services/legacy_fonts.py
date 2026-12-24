"""
Text typed in the old Kruti Dev family of Hindi fonts, turned into real Hindi.

Those fonts draw Hindi shapes on Latin keys, so a PDF gives "dk;Z dk uke" for "कार्य का नाम". The keys are fixed, so the
conversion is exact, figures included; a picture of the page would have to be guessed. Whether a font is of this family is
told by what it spells: many files hide the font's name.
"""
from __future__ import annotations

import re
from typing import Any

# Words that are everywhere in Hindi, as these fonts spell them. None of them is an English word.
_SPELLS = re.compile(r"(?<![A-Za-z])(?:dk|dh|ds|dks|esa|ls|ij|gS|gSa|fd|vkSj|,oa|gsrq|dk;Z|djus|djuk|fd;k|fnukad|uke|jkf['’]k|fufonk|gksxk|gksxh"
                     r"|ugha|}kjk|vFkok|ftyk|foHkkx|Øekad|dqy|vuqekfur|vafre|le;|#i;s)(?![A-Za-z])")
_NAMED = re.compile(r"kruti\s*dev|krutidev|devlys", re.I)
_ENGLISH = re.compile(r"\b(?:the|of|and|to|in|for|is|be|by|on|shall|with|tender|bid)\b", re.I)

# key, letter, key, letter ... The longest key that fits is taken.
_TABLE = r"""
å ० ƒ १ „ २ … ३ † ४ ‡ ५ ˆ ६ ‰ ७ Š ८ ‹ ९
d+ क़ [+k ख़ [+ ख़् x+ ग़ T+ ज़् t+ ज़ M+ ड़ <+ ढ़ Q+ फ़ ¶+ फ़् ;+ य़ j+ ऱ u+ ऩ
Ùk त्त Ù त्त् Dr क्त – दृ — कृ é न्न ™ न्न् à ह्न á ह्य â हृ ã ह्म ºz ह्र º ह् í द्द {k क्ष { क्ष् = त्र « त्र् Nî छ्य Vî ट्य Bî ठ्य Mî ड्य <î ढ्य | द्य K ज्ञ } द्व
J श्र Vª ट्र Mª ड्र <ª ढ्र Nª छ्र Ø क्र Ý फ्र æ द्र ç प्र Á प्र xz ग्र # रु : रू
v‚ ऑ vks ओ vkS औ vk आ v अ b± ईं Ã ई bZ ई b इ m उ Å ऊ ,s ऐ , ए _ ऋ
ô क्क d क Dk क D क् [k ख [ ख् x ग Xk ग X ग् Ä घ ?k घ ? घ् ³ ङ p च Pk च P च् N छ t ज Tk ज T ज् > झ ÷ झ् ¥ ञ ê ट्ट ë ट्ठ V ट B ठ ì ड्ड ï ड्ढ M ड < ढ .k ण . ण्
r त Rk त R त् Fk थ F थ् ) द्ध n द /k ध èk ध / ध् Ë ध् è ध् u न Uk न U न् i प Ik प I प् Q फ ¶ फ् c ब Ck ब C ब् Hk भ H भ् e म Ek म E म् ; य ¸ य् j र y ल Yk ल Y ल् G ळ o व Ok व O व्
'k श ’k श ' श् ’ श् "k ष ”k ष “k ष " ष् ” ष् “ ष् l स Lk स L स् g ह
Ì द्द Í ट्ट Î ट्ठ Ï ड्ड Ñ कृ Ò भ Ó ्य Ô ड्ढ Ö झ् Ük श Ü श्
È ीं z ्र ~j ्र ~ ् ‚ ॉ ks ो kS ौ k ा h ी q ु w ू ` ृ s े S ै a ं ¡ ँ W ॅ • ऽ · ऽ \ ? + ़
^ ‘ * ’ Þ “ ß ” ( ; ¼ ( ½ ) ¿ { À } ¾ = A । - . & - Œ ॰ ] , @ /
""".split()
_KEYS = dict(zip(_TABLE[::2], _TABLE[1::2]))
_KEY = re.compile("|".join(map(re.escape, sorted(_KEYS, key=len, reverse=True))))
_SHORT_I, _REPH = "\ue001", "\ue002"  # typed before the letter it follows, and after the letter it precedes
_LETTER = "[\u0915-\u0939\u0958-\u095f]\u093c?"
_CLUSTER = rf"(?:{_LETTER}्)*{_LETTER}(?:्{_LETTER})*"
_I_FIRST = re.compile(rf"{_SHORT_I}(ं?)({_CLUSTER})")
_REPH_LAST = re.compile(rf"({_CLUSTER}[\u093e-\u094c]*)([\u0902\u0901]?){_REPH}")


def is_legacy(text: str, font: str = "") -> bool:
    """Whether what a font printed on one page is Hindi on Latin keys."""
    if len(re.findall("[\u0900-\u097f]", text)) > 3:
        return False
    found, english = len(_SPELLS.findall(text)), len(_ENGLISH.findall(text))
    if _NAMED.search(font):
        return bool(re.search("[A-Za-z]", text)) and english <= found
    return found >= 2 and found >= 0.04 * len(text.split()) and english < 0.5 * found


def to_unicode(text: str) -> str:
    text = text.replace("sas", "sa").replace("aa", "a")
    text = re.sub(r"%(?=[^\W\d_])", "ः", text).replace("%", ":\ue003")  # after a word it is a colon, inside one a letter
    out, at = [], 0
    while at < len(text):
        if text[at] in "fZ\ue003":
            out.append({"f": _SHORT_I, "Z": _REPH, "\ue003": ""}[text[at]])
            at += 1
        elif text.startswith(":\ue003", at):
            out.append(":")
            at += 2
        elif m := _KEY.match(text, at):
            out.append(_KEYS[m.group()])
            at = m.end()
        else:
            out.append(text[at])
            at += 1
    t = "".join(out)
    t = _I_FIRST.sub(r"\2ि\1", t)
    t = _REPH_LAST.sub(r"र्\1\2", t)
    t = t.replace("\u093e\u0945", "\u0949").replace("\u093e\u0947", "\u094b").replace("\u093e\u0948", "\u094c")  # two keys for one sign
    return t.replace(_SHORT_I, "ि").replace(_REPH, "र्")


def _spans(page: Any):
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                yield span["font"], span["text"]


def convert_page(page: Any, text: str) -> str | None:
    """
    The text of a page with its old-font parts in real Hindi and the rest as it is; None when it has none. Decided page by
    page: files made from several others use one hidden font name for different fonts. An English page costs one search.
    """
    if not _SPELLS.search(text) and not any(_NAMED.search(str(f[3])) for f in page.get_fonts()):
        return None
    said: dict[str, list[str]] = {}
    for font, piece in _spans(page):
        said.setdefault(font, []).append(piece)
    fonts = {font for font, pieces in said.items() if is_legacy(" ".join(pieces), font)}
    if fonts:  # its bold sister may print nothing but figures: "12]50]000@&" is 12,50,000/-
        fonts |= {font for font, pieces in said.items() if _NAMED.search(font) and not re.search("[A-Za-z\u0900-\u097f]", "".join(pieces))}
    if not fonts:
        return None
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            parts: list[tuple[bool, str]] = []
            for span in line["spans"]:  # a syllable may be split over two spans
                old = span["font"] in fonts
                if parts and parts[-1][0] == old:
                    parts[-1] = (old, parts[-1][1] + span["text"])
                else:
                    parts.append((old, span["text"]))
            out.append("".join(to_unicode(t) if old else t for old, t in parts))
    return "\n".join(out) + "\n"
