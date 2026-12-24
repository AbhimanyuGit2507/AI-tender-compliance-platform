"""
The languages a tender can be written in, and how the language of a file is found. No AI.

A file is called "another language" only when that language carries the document. An English tender with a Hindi
letterhead, or one printed in both languages side by side, stays English: its English text says everything, and it is
read exactly as before. When in doubt the answer is None, never a guess: the user is asked only about a clear finding.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Language:
    code: str
    name: str        # in English
    native: str      # as its readers write it
    base: int        # first code point of its script
    script: str      # what Tesseract calls the script
    tesseract: str
    sarvam: str
    speech: str      # for a browser's voice input


LANGUAGES: dict[str, Language] = {x.code: x for x in (
    Language("hi", "Hindi", "हिन्दी", 0x0900, "Devanagari", "hin", "hi-IN", "hi-IN"),
    Language("mr", "Marathi", "मराठी", 0x0900, "Devanagari", "mar", "mr-IN", "mr-IN"),
    Language("gu", "Gujarati", "ગુજરાતી", 0x0A80, "Gujarati", "guj", "gu-IN", "gu-IN"),
    Language("ta", "Tamil", "தமிழ்", 0x0B80, "Tamil", "tam", "ta-IN", "ta-IN"),
    Language("te", "Telugu", "తెలుగు", 0x0C00, "Telugu", "tel", "te-IN", "te-IN"),
    Language("kn", "Kannada", "ಕನ್ನಡ", 0x0C80, "Kannada", "kan", "kn-IN", "kn-IN"),
    Language("ml", "Malayalam", "മലയാളം", 0x0D00, "Malayalam", "mal", "ml-IN", "ml-IN"),
    Language("bn", "Bengali", "বাংলা", 0x0980, "Bengali", "ben", "bn-IN", "bn-IN"),
    Language("pa", "Punjabi", "ਪੰਜਾਬੀ", 0x0A00, "Gurmukhi", "pan", "pa-IN", "pa-IN"),
    Language("or", "Odia", "ଓଡ଼ିଆ", 0x0B00, "Oriya", "ori", "od-IN", "or-IN"),
    Language("as", "Assamese", "অসমীয়া", 0x0980, "Bengali", "asm", "as-IN", "as-IN"),
)}
ENGLISH = "en"
HINGLISH = "hinglish"  # only for showing results; no tender is written in it
SHOWN_IN = (ENGLISH, HINGLISH, *LANGUAGES)

INDIC = "\u0900-\u0dff"  # every script above, and nothing else
_BASES = (0x0900, 0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0B80, 0x0C00, 0x0C80, 0x0D00)
_DIGITS = {base + 0x66 + i: str(i) for base in _BASES for i in range(10)}
_WORD = re.compile(rf"[{INDIC}]+")
_LATIN = re.compile(r"[A-Za-z]{2,}")
_ENGLISH = frozenset("the of and to in for be is by on or shall with as will at any from this not are per all which that should an if "
                     "tender bid work date name no rs amount cost contractor bidder".split())
# Words that only one of two languages sharing a script uses.
_ONLY = {
    "mr": re.compile(rf"(?<![{INDIC}])(?:आहे|आहेत|आणि|किंवा|नाही|करणे|करण्यात|येईल|येतील|यांचे|यांच्या|व|दिनांक|निविदेची|रक्कम|कामाचे|असणे|राहील|मुदत|ठेकेदाराने|शासन)(?![{INDIC}])"),
    "hi": re.compile(rf"(?<![{INDIC}])(?:है|हैं|और|नहीं|करने|किया|की|का|के|को|से|होगा|होगी|गया|जायेगा|जाएगा|एवं|हेतु|द्वारा|कार्य|तक)(?![{INDIC}])"),
}
_ASSAMESE = re.compile("[ৰৱ]")

MOSTLY = 0.55         # this share of the letters must be the language's before the document counts as written in it
MIN_LETTERS = 150     # fewer say nothing
SAMPLE_PAGES = 40


def name_of(code: str | None) -> str:
    return LANGUAGES[code].name if code in LANGUAGES else "Hinglish" if code == HINGLISH else "English"


def fold_digits(text: str) -> str:
    """The digits of every Indian script as 0-9; each character keeps its position."""
    return text.translate(_DIGITS)


def is_indic(text: str | None) -> bool:
    return bool(_WORD.search(text or ""))


def _script_letters(text: str) -> dict[int, int]:
    out: dict[int, int] = {}
    for word in _WORD.findall(text):
        for ch in word:
            cp = ord(ch)
            if cp in _DIGITS or cp in (0x0964, 0x0965):  # the full stop is shared by all scripts
                continue
            base = cp & ~0x7F
            out[base] = out.get(base, 0) + 1
    return out


def _of_script(base: int, text: str) -> str | None:
    if base == 0x0900:
        return "mr" if len(_ONLY["mr"].findall(text)) > len(_ONLY["hi"].findall(text)) else "hi"
    if base == 0x0980:
        return "as" if len(_ASSAMESE.findall(text)) * 100 > len(re.findall("[\u0980-\u09ff]", text)) else "bn"
    return next((x.code for x in LANGUAGES.values() if x.base == base), None)


@dataclass(frozen=True)
class Written:
    """What the text of a document is written in."""
    code: str | None     # "en", a language code, or None when there is too little text to tell
    share: float = 0.0   # of the letters that are in the leading Indian script


def written_in(pages: list[str]) -> Written:
    text = "\n".join(p or "" for p in pages[:SAMPLE_PAGES])
    scripts = _script_letters(text)
    latin = sum(len(w) for w in _LATIN.findall(text))
    base = max(scripts, key=scripts.get, default=None)
    indic = scripts.get(base, 0) if base else 0
    if indic + latin < MIN_LETTERS:
        return Written(None)
    share = indic / (indic + latin)
    return Written(_of_script(base, text), share) if share >= MOSTLY else Written(ENGLISH, share)


def reads_as_english(text: str) -> bool | None:
    """
    Whether Latin letters on a page really are English. Old Indian fonts and scrambled files give Latin letters that spell
    nothing. None when the page has too few words to tell.
    """
    words = [w.lower() for w in _LATIN.findall(text or "")]
    if len(words) < 60:
        return None
    return sum(w in _ENGLISH for w in words) >= 0.05 * len(words)


# ── Letters that came out of the file in the wrong order ─────────────

_FOREIGN = re.compile("[\u0180-\u02ff\u1e00-\u1eff\ue000-\uf8ff\ufffd]")


def _is_sign(cp: int) -> bool:
    """A vowel sign or a joiner, which cannot begin a word. The scripts are laid out alike."""
    return 0x3E <= (cp & 0x7F) <= 0x4D


def _is_vowel_sign(cp: int) -> bool:
    return 0x3E <= (cp & 0x7F) <= 0x4C


@lru_cache(maxsize=4096)
def _broken(word: str) -> bool:
    if _is_sign(ord(word[0])):
        return True
    return any(_is_vowel_sign(ord(a)) and _is_vowel_sign(ord(b)) for a, b in zip(word, word[1:]))


def scrambled(text: str) -> bool:
    """A page in an Indian script whose words cannot be trusted: letters out of order, or signs of no alphabet among them."""
    words = _WORD.findall(text or "")
    if len(words) < 25:
        return False
    odd = sum(map(_broken, words)) + len(_FOREIGN.findall(text))
    return odd >= 0.08 * len(words)
