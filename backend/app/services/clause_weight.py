"""
Can a leftover piece of a clause carry a condition at all?

A condition names something: a place, a thing, a party, a number, an act. Words that only join, point, judge in general
or speak of papers do not, whatever clause they stand in. `carries` is asked about every piece the rules did not use, so
that "should have good" or a date that was already used does not hold a pass, and "in coastal areas" does.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from app.services.dates_parse import find_dates

# Joining words, pointing words, verbs of having, showing and doing, general praise, and what a bid and its papers are called.
_LIGHT = frozenset("""
a an the this that these those such said same it its they them their he his who whom whose which what where when while as so thus hence thereby thereto etc ie eg viz namely
of in on at to for by with from into onto upon within during since until till upto up about around towards toward per between among over under after before
and or but also too further furthermore moreover additionally besides plus hereby herewith therein thereon
is are was were be been being am has have having had do does did done shall should will would must may might can could need needs needed
duly please kindly good sound strong healthy robust fair satisfactory satisfactorily successful successfully suitable proper appropriate adequate sufficient reasonable genuine clear clearly valid correct true actual complete full overall general generally
overall specific particular various different concerned relevant respective related corresponding necessary requisite essential mandatory compulsory required requirement requirements desired applicable available existing prevailing usual normal
minimum least following above below mentioned stated given specified prescribed described listed detailed indicated noted referred enumerated aforesaid foregoing hereinafter herein respectively
standing position status strength health soundness stability background footing record records history profile capability capacity capable ability competence competent competency
financial financially finance fiscal year years date dates period periods time preceding previous past last recent latest prior ending ended end closing closed close opening start started
based basis reckoned counted counting considered calculated computed worked arrived taken derived assessed evaluated evaluation examined scrutinised scrutinized verified verification checked
reflect reflects reflected reflecting appear appears appearing contain contains containing carry carries bear bears bearing quote quoted cite cited stating disclose disclosed display displayed reveal depict depicted depicting
show shows showing shown indicate indicating demonstrate demonstrating establish establishing substantiate substantiating substantiated justify justified corroborate convince ensure ascertain confirm confirming conform conforms conforming conformance comply complies complying compliance adhere fulfil
fulfill fulfilling fulfilment meet meeting satisfy satisfying qualify qualifying qualification qualifications eligibility eligible criteria criterion norm norms parameter parameters condition conditions term terms clause clauses purpose view regard respect case manner mode extent effect
bidder bidders bidder's tenderer tenderers tenderer's contractor contractors contractor's vendor vendors vendor's supplier suppliers seller sellers applicant applicants applicant's participant participants firm firms agency agencies company companies entity entities party parties participate participating
bid bids tender tenders nit rfp rft eoi offer offers proposal proposals quotation notice document documents documentary submission submit submits submitted submitting furnish furnished furnishing upload uploaded uploading enclose enclosed attach attached provide provided produce produced
statement statements report reports audit audited audits balance sheet sheets account accounts certificate certificates certification proof evidence copy copies letter letters form forms format annexure appendix schedule number numbers no nos sr sl serial reference ref id udin udid unique code page pages file along
accountant chartered auditor auditors statutory seal signature signed
application applications applying enclosure enclosures attested self notarised notarized scanned legible photocopy photocopies xerox stamped stamp fill filled filling enter entered mention mentioning write written
total sum amount amounts value values figure figures rs inr rupees lakh lakhs crore crores
को का की के ने से में पर तक तथा और एवं व जो जिस जिन वह यह इस इन उन उक्त इसे उसे उन्हें हेतु लिए द्वारा रूप नाम प्रति प्रतियां प्रतियाँ उपलब्ध कराना करानी कराने कराए चाहिए चाहिये है हैं हो होना होनी होने हों था थे थी रहा रहे रही रहना जाना जाए जाएं जाती जाता
निम्न निम्नलिखित नीचे ऊपर उपर्युक्त उपरोक्त उल्लिखित उल्लेखित वर्णित दर्शाए दर्शाई दर्शित तिथि तारीख दिनांक अंतिम जमा प्रस्तुत निविदा निविदाएं निविदाओं बोली अंत समाप्त दौरान अवधि संबंधित सम्बन्धित संबंध कंपनी कम्पनी फर्म संस्था बोलीदाता आवेदक निविदाकार निविदादाता
कार्य कार्यों कार्यो पूरा पूरे पूर्ण किया किए किये करना संतोषजनक सफलतापूर्वक वर्ष वर्षों वर्षो वित्तीय लगातार पिछले विगत गत साल मार्च राशि रुपये रुपए रु लागत मूल्य प्राप्त विधिवत प्रमाणित ऑडिट लेखापरीक्षित चार्टर्ड अकाउंटेंट एकाउंटेंट लेखाकार प्रमाण पत्र दस्तावेज कार्ड पंजीकरण
""".split())
# These limit, single out or turn around what stands beside them, even beside plain words.
_TURNS_RE = re.compile(r"\b(?:only|alone|solely|exclusively|purely|except\w*|exclud\w*|unless|if|not|never|nor|without|other|others|each|every|both|same|single|own|any|all|either|than|below|above|less|more|exceed\w*|maximum|"
                       r"lower|higher|highest|first|lead|sole|(?:latest|recent|last|previous|preceding)\s+(?:\w+\s+)?year)\b|नहीं|केवल|सिर्फ|मात्र|प्रत्येक|यदि|छोड़कर|अलावा", re.I)
_TOKEN_RE = re.compile(r"[a-z]+(?:['’][a-z]+)?|\d+(?:[.,]\d+)*|[ऀ-ॣ]+", re.I)


# "last 3 years' annual reports", "balance sheets including profit and loss accounts", "in each audit report": papers and their years.
# Works done in India: a company registered here works here. Turnover "in India" is another matter, it leaves out exports.
_IN_INDIA_RE = re.compile(r"\b(?:executed|completed|performed|works?|contracts?|projects?|carried\s+out|done|experience)\W+(?:\w+\W+){0,2}?(?:with)?in\s+india\b", re.I)
_PAPERS_RE = re.compile(r"^\W*(?:(?:the\s+)?bidders?\s+)?(?:(?:shall|should|must|to)\s+)?(?:furnish|submit|upload|enclose|attach|provide)\s+(?:the\s+)?(?:last|past|previous|preceding)\s+\d+\s+(?:financial\s+)?years?['’]?\W*$|"
                        r"\b(?:including\s+)?profit\s*(?:and|&)\s*loss\s+(?:accounts?|statements?)|\b(?:each|every|all|any|both)\s+(?=(?:the\s+)?(?:audit\w*|reports?|statements?|balance\s+sheets?|documents?|pages?|copy|copies)\b)", re.I)


def used_dates_out(piece: str, used: Iterable[date]) -> str:
    """The piece without the dates the rules already worked with: the closing date, the end of the last year that counts."""
    known = set(used)
    for w in reversed(find_dates(piece)):
        if w.value.date() in known:
            piece = piece[:w.start] + " " + piece[w.end:]
    return piece


def carries(piece: str, used: Iterable[date] = ()) -> bool:
    """False when nothing in the piece could be a condition."""
    left = _IN_INDIA_RE.sub(" ", _PAPERS_RE.sub(" ", used_dates_out(piece, used)))
    words = [w.lower().replace("’", "'") for w in _TOKEN_RE.findall(left)]
    if all(len(w) < 2 and w != "e" and not w.isdigit() or w in ("no", "yes") for w in words):      # a list mark, a stray letter, "No"; but "e-" opens a word
        return False
    if _TURNS_RE.search(left) or re.search(r"\d|%", left):
        return True
    return not all(w in _LIGHT or len(w) < 2 and w != "e" for w in words)
