"""
What is left of a clause once everything a rule understood is taken out of it.

A rule reads a figure, a period, a count. Then the parts that set no condition are taken out by the role they play in the
sentence: how to prove or submit it, and the dates a period runs between (services/clause_roles.py). What is still left
beside the thing that was measured (a place, a size, a second condition) is a condition nobody checked, so the
requirement is met only when nothing is left here.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from functools import lru_cache

from app.services import clause_roles as roles
from app.services import relief_sentences
from app.services.clause_weight import carries
from app.services.clause_text import sentences, squash
from app.services.money_parse import bounded, find_money, fold_digits

BLANK = "\x01"
MONEY_KINDS = {"turnover", "net_worth", "solvency", "working_capital", "similar_work", "emd", "tender_fee", "bid_capacity"}


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Words that carry no condition of their own in any clause.
_COMMON = _words("""
atleast a an the of in on at to for by with from as is are be been being was were has have having had shall should must will would can could may
that which who whose whom it its their his her this these those such and or also then there here so s es i e etc namely
bidder bidders tenderer tenderers contractor contractors applicant applicants firm firms company companies agency agencies participant
participants party intending prospective interested offeror
bid bids bidding tender tenders tendering tendered nit rfp offer offers quotation proposal notice invitation document documents
submit submits submitted submitting submission furnish furnished furnishing provide provided produce produced enclose enclosed enclosing
attach attached attaching upload uploaded uploading accompanied accompany supported supporting support show showing shown proof evidence documentary
copy copies scanned self attested legible photocopy format proforma prescribed requisite relevant necessary letterhead original online
eligibility eligible criteria criterion requirement requirements required require requires requiring qualification qualifications qualify
qualified qualifying technical financial general particulars details detail description condition conditions mandatory compulsory compulsorily
essential essentially minimum least please note following under per regarding respect towards wherever
rejected rejection reject summarily liable otherwise disqualified disqualification considered responsive failing evaluation evaluated
meet meets meeting fulfil fulfill fulfils fulfilling satisfy satisfying satisfied possess possesses possessing hold holds holding held
rs inr rupees amount amounts value figure figures sum
निविदाकार निविदा का की के को में से है हैं हो होना होनी होने चाहिए चाहिये एवं और तथा द्वारा पर ठेकेदार फर्म प्रमाण पत्र प्रति संलग्न करना करें जिसकी जिसका जो ही पात्र होंगे होगा
जिसमें न्यूनतम अनिवार्य आवश्यक रु रू रुपये राशि के का की पास वैध जिनमें जिनकी जिनका प्रत्येक गया गयी गई किया अथवा या यदि इस उस निम्न निम्नानुसार निम्नलिखित बोलीदाता संविदाकार
category categories following any applying apply able order inter alia clearly further moreover hereby herewith aforesaid said above below mentioned stated specified indicated given
immediate immediately present participate participation participating eligible entitled undertaken indian
herein hereof hereto thereto thereunder hereinabove hereinbelow wherein whereby thereafter hereafter interalia viz latest recent table note notes kindly aforementioned foregoing pertaining concerning
strictly necessarily invariably properly adequately adequate sufficient sufficiently capable sound reputed experienced established establish demonstrate demonstrated prove proved proven confirm confirming
ensure credentials credential capability undersigned signatory entity entities he him himself they them themselves we us our me you your website url portal web gov procuring procurement officer officers engineer seal signature information list section sections page part parts paragraph
stipulated defined refer reference indicating specifying mentioning demonstrating calculate calculating ascertain ascertained determine determined determining derive derived derivation methodology basis deadline stage magnitude
address behalf name names vide according accordance adjudged judged judge judging assessed assessing opinion word words thousand hundred supplementary illustrative undersigned forthwith
obtained data applicable manner techno commercial annexed appended placed regards counted reckoned arrive arriving arrived against purpose purposes case cases accordingly
निविदादाता निविदादाताओं निविदाकर्ता निविदादाताओ बोलीदाताओं आवेदक इच्छुक छायाप्रति छायाप्रतियां स्वप्रमाणित सत्यापित अपलोड प्रस्तुत संलग्न चार्टर्ड अकाउंटेंट अकाउण्टेंट एकाउंटेंट लेखाकार सीए प्रमाणित लेखा परीक्षित
बैलेंस शीट सफलतापूर्वक संतोषजनक संतोषप्रद स्वयं अपने उसके उसकी उनके जाना जाएगा जायेगा जावेगा अपेक्षित पात्रता शर्त शर्तें शर्तों हेतु लिए साथ गये हों हुए हुये हुआ हुई किए गए चुका चुके करता करते करनी करने ने किया पूर्णता पूरा पूरी पूरे कर लिया कार्यादेश अपलोड करनी करना करने होगी होगा छायाप्रति टर्न ओवर ऋणशोधन क्षमता वित्तीय विधिवत लगातार दौरान न्यूनतम नंबर नम्बर क्रमांक रखना रखती वाले वाली वाला आवेदन करें ऐसे ऐसी रखता रखते धारक दस्तावेज अभिलेख
mentioned respectively hereunder hereinafter called referred therefore thereof respective
""")

# Condition words are understood only inside these phrases.
_COMMON_PHRASES = tuple(re.compile(p, re.I) for p in (
    # what the tender calls its bidder: "The Security Agency should possess"
    r"(?:^|(?<=[.;:]\s))(?:the\s+|any\s+)?(?:security|housekeeping|cleaning|service|manpower|placement|catering|outsourcing|facility)(?:\s+(?:service|management))?\s+(?:agency|agencies|providers?|contractors?)(?=\s+(?:shall|should|must|has|have|is)\b)",
    # what may serve as proof, by example
    r"\b(?:evidences?|proofs?|documents?)\s*,?\s+(?:like|such\s+as|namely|viz\.?)(?:\s*,?\s*(?:an?|the|and|or|copy|copies|of|audited|balance\s+sheets?|profit\s*(?:&|and)\s*loss\s+(?:statements?|accounts?)|income\s+tax\s+returns?|\(?\s*itrs?\s*\)?|statements?\s+of\s+accounts?|(?:ca|chartered\s+accountant['’]?s?)\s+certificates?)(?![a-z]))+",
    r"\bwith\s+(?:full\s+)?contact\s+(?:details|numbers?)\b", r"\bpreferably\s+(?:in|at)\s+(?-i:[A-Z])\w+",
    r"\b(?:shall|should|must|will)?\s*not\s+(?:be\s+)?(?:less(?:er)?|lower|below)\b(?:\s+than)?|\bno(?:t)?\s+less\s+than\b|(?:से\s+)?कम\s+(?:न|नहीं)\s+(?:हो[ऀ-ॿ]*)|कम\s+से\s+कम",
    r"\bequal\s+to\s+or\s+(?:more|greater|higher)\s+than\b|\b(?:more|greater|higher)\s+than\s+or\s+equal\s+to\b|\bequal\s+to\b",
    r"\b(?:clause|section|para(?:graph)?|annexure|annex|appendix|form|schedule|item|table|chapter|volume|page|sl|sr|s)\b\s*[-–:.]*\s*(?:no\.?\s*)?"
    r"[-–'\"“]?(?:\d[\d.]*(?:\s*\([a-z0-9]{1,4}\))*(?:[-/]?(?-i:[A-Z]))?|(?-i:[IVX]+(?:-[A-Z])?|[A-Z](?:-?\d+)?))(?![\w])['\"”]?",
    r"\bas\s+(?:given|mentioned|specified|stated|detailed|described|indicated|required|prescribed)\s+(?:above|below|under|herein)?\b",
    r"\b(?:at\s*least\s+)?(?:any\s+one|either(?:\s+one)?|one)\s+of\s+(?:the\s+)?(?:following|above|below)\b", r"\bin\s+(?:his|its|their)\s+own\s+name\b", r"\bi\s*\.?\s*e\b\.?|\be\s*\.\s*g\b\.?",
    # "in any industry", "for any client": this widens what counts.
    r"\b(?:in|for|with|from|to|by|of)\s+any\s+(?:(?:kind|type|class)s?\s+of\s+)?(?!one\b|two\b|three\b|of\b|year|financial|single\b)[a-z]+(?=\s*(?:[,.;)]|$|\b(?:within|during|in\s+the\s+last|completed|having|costing)\b|\x01))",
    # What the page prints around the clause: page numbers, correction counts, officer marks.
    r"\bpage\s+\d+(?:\s+of\s+\d+)?\b|\bp\s*a\s*g\s*e\b|(?:\b(?:correction|insertion|deletion)s?\s*[-–:]*\s*nil\b[\s,|]*)+",
    r"\b(?:the\s+)?methodology\s+adopted(?:\s+(?:for|in)\s+(?:calculating|computing)(?:\s+(?:such|the))?)?|\bconforms?\s+to\s+the\s+provisions\s+of\s+(?:this|the)\s+clause\b",
    r"\bas\s+(?:indicated|mentioned|given|stated)\s+(?:above|below)(?:\s+in\s+the\s+(?:bid|tender)\s+documents?)?",
    r"\b(?:he|it|they|the\s+(?:bidder|tenderer|contractor))\s+(?:has|have)\s+definite\s+proof\s+from\s+the\s+appropriate\s+authority\b|\bto\s+the\s+satisfaction\s+of\s+the\s+competent\s+authority\b",
    r"^\s*eligibility\s+criteria\s+for\s+[a-z &/-]{2,40}?\s*(?:works?|system)?\s*:",
    r"\bclearly\s+indicating\s+(?:the\s+)?date\s+of\s+start\s+and\s+(?:the\s+)?date\s+of\s+completion(?:\s+of\s+(?:the\s+)?works?(?:/s)?)?", r"\bto\s+this\s+effect\b|\bfrom\s+the\s+(?:appropriate|allotting|concerned|competent)\s+authorit(?:y|ies)\b|\ballotment\s+letters?\b|\b(?:e\s*-?\s*)?tenders?\s+(?:is|are)\s+(?:hereby\s+)?invited\s+from\s+(?:approved\s+and\s+eligible\s+|approved\s+|eligible\s+)?",
    r"\bshould\s+(?=carried\s+out\b)|\bconsisting\b(?=\s*(?:\x01|not\s+less|of\s+not))|\bfrom\s+the\s+concerned\s+(?:departments?\s*/\s*)?(?:clients?|departments?)\b|\bparticipating\s+bidders?\b|\b(?:department|authority)\s*/\s*clients?\b",
    r"(?:ऑडिट|लेखापरीक्षित)\s+(?:किए\s+गए\s+)?वित्तीय\s+विवरण(?:ों|ो)?\s+(?:द्वारा|से)\s+समर्थित|(?:इसे\s+)?(?:एक\s+)?(?:पंजीकृत\s+)?चार्टर्ड\s+ए?काउंटें?ट\s+द्वारा(?:\s+विधिवत)?\s+(?:ऑडिट\s+किया\s+जाना|प्रमाणित|सत्यापित)(?:\s+(?:होना|किया\s+जाना))?|(?:अनुरक्षण|निर्माण|सिविल)(?:\s*/\s*(?:अनुरक्षण|निर्माण|सिविल))*\s+कार्यों\s+(?:पर|से)(?=\s)|कम\s*-\s*से\s*-\s*कम|(?:के\s+)?बराबर\s+(?:की\s+)?राशि(?:\s+(?:का|की|के|से))?|इच्छुक\s+निविदाकर्ता(?:ओं)?(?:\s+ने)?|जिन(?:में|मे)\s*(?:से\s+)?प्रत्येक|निष्पादित\s+किए?\s+(?:होने|हों)|निम्नलिखित\s+मूल्य",
    r"\b(?:from|by)\s+(?:the\s+)?(?:respective|concerned)\s+(?:clients?|employers?|owners?|departments?)\b",
    r"\b(?:as\s+)?(?:at|on)\s+(?:the\s+)?(?:current|present|today's)\s+date\b",
    r"\(\s*(?:[a-z]+[\s-]*){1,3}?per\s*cent\s*\)", r"\(\s*or\s*\)",
    r"\bor\s+(?:more|above|higher)\b", r"\b(?:indian\s+)?rupees\b[^()0-9.;]{0,120}\bonly\b",
    r"\bgiven\s+(?:above|below)\b|\bas\s+(?:under|below|follows)\b|\bfollowing\b",
    r"\bwithout(?=[^.;]{0,120}\b(?:reject|disqualif|non\s*-?\s*responsive))",
    r"\bnot(?=\s+(?:accompanied|submitting|submitted|enclos|supported|meeting|fulfil|satisfy|having|possessing|holding)[^.;]{0,120}\b(?:reject|disqualif|not\s+be\s+consider))",
))
_MARKER_RE = re.compile(rf"\((?:[ivx]{{1,4}}|[a-hA-H]|\d{{1,2}})\)|(?:(?<=^)|(?<=[;:.,]\s)|(?<=\sor\s)|(?<=/\s)|(?<={BLANK}\s))(?:[ivx]{{1,4}}|[a-hA-H]|\d{{1,2}})[.)](?=\s)")
# "4.2.1 The Bidder shall ...": the clause's own number.
# "(or) ii. Two similar works", "OR C.One similar work": the label of an option in a list.
_OPTION_MARK_RE = re.compile(r"(?<![\w.])\(?(?:[ivx]{1,4}|[a-h]|\d)\s*[.)]\s*(?=(?:at\s*least\s+)?(?:0?[1-4]\b(?!\s*(?:%|years?|months?))|one|two|three|four|single|any|similar|completed|work)\b)", re.I)
_CLAUSE_NO_RE = re.compile(r"(?:(?<=^)|(?<=;\s)|(?<=\.\s))\d{1,2}(?:\.\d{1,2}){1,4}\.?(?=\s+(?!(?:Crores?|Cr|Lakhs?|Lacs?|MW|MLD|KLD|KM|Km|MT|Mtrs?|M|KV|kV|KVA|MVA|Nos?|Ha|Sqm|Cum)\b)[A-Z])")
_WORD_FIGURE_RE = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s*\(\s*\d{1,2}\s*\)|\b\d{1,2}\s*\(\s*(?:one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s*\)", re.I)
_MONEY_TAIL_RE = re.compile(r"\s*(?:\(s\)\s*)?(?:/-|/=)?\s*(?:\)\s*)?(?:only\b)?\s*(?:\(\s*(?:rupees|rs)?[^()0-9]{0,90}\bonly\s*\)?|\(\s*rupees(?:[\s-]+(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|lakhs?|lacs?|crores?|and|only))+\s*\))?\s*(?:(?:each\s+)?(?:or|and)\s+(?:more|above|higher)\b)?|\s*मात्र", re.I)
_MONEY_HEAD_RE = re.compile(r"(?:\b(?:more|greater|higher)\s+than|\bexceed(?:s|ing)?|\bin\s+excess\s+of|>\s*=?|≥)\s*$", re.I)
_PCT = r"\d{1,3}(?:\.\d+)?\s*(?:%|per\s*cent\b|percent\b|प्रतिशत)"
_BASE = (r"(?:(?:amount|value|cost)\s+of\s+(?:the\s+)?)?\b(?:ecv|ecpt|pac)\b|(?:total\s+)?(?:estimated|advertised|tendered|approximate|probable|nit|bid|tender|contract|project)?\s*(?:cost|value|amount|price)\s*(?:of\s+(?:the\s+)?(?:work|works|"
         r"tender|contract|project|bid|nit|package)s?|put\s+to\s+(?:tender|bid))*|(?:अनुमानित|प्राक्कलित|निविदा)\s+(?:लागत|राशि|मूल्य)")
PCT_OF_BASE_RE = re.compile(rf"(?:अनुमानित|प्राक्कलित|निविदा)\s+(?:लागत|राशि|मूल्य)\s+(?:का|की|के)\s+(?:न्यूनतम\s+|कम\s+से\s+कम\s+)?{_PCT}|{_PCT}\s*(?:\([\w\s%-]{{0,30}}\)\s*)?(?:of\s+|का\s+|की\s+|के\s+)?(?:the\s+|a\s+)?(?:{_BASE})", re.I)

_CERTIFIED = _words("""audited balance sheet sheets profit loss account accounts statement statements chartered accountant accountants ca udin certified duly certificate
certificates statutory auditor auditors signed issued seal books finance annual report""")
_VOCAB: dict[str, frozenset[str]] = {
    "turnover": _CERTIFIED | _words("""turnover turn over average avg annual annually yearly gross achieved achieve attained during financially capability capacity standing contractual period number
        work revenue operations contractor's bidder's estimated cost value put receipts business turnovers
        औसत वार्षिक टर्नओवर टर्न ओवर सकल बिडर न्यूनतम प्राक्कलित अनुमानित पूर्ववर्ती यानि समाप्त कारोबार वित्तीय"""),
    "location": _words("""office offices registered branch local regional head corporate principal service project centre center establishment establishments located situated based presence geographic geographical limits limit
        boundary where need be the jurisdiction least one within services service provided set up working functional"""),
    "net_worth": _CERTIFIED | _words("net worth networth financially capability capacity standing"),
    "solvency": _words("""solvency solvent certificate certificates bank banks banker bankers bankers' issued certified amounting worth financially capability capacity standing
        letter current valid commercial schedule estimated cost put
        हैसियत सॉल्वेंसी सॉलवेंसी साल्वेंसी बैंकर बैंकरों बैंक शोधन क्षमता अनुसूचित राष्ट्रीयकृत जारी किसी"""),
    "working_capital": _CERTIFIED | _words("""working capital liquid asset assets credit line lines facility facilities access availability available bank banks financially capability
        capacity funds"""),
    "profit": _CERTIFIED | _words("लाभ हानि suffered suffer sustained reported year years incurred incur profit profits profitable profitability loss losses net after tax record during positive making earned financially"),
    "bid_capacity": _CERTIFIED | _words("""bidding available assessed capacity calculated calculation computed worked out formula where x n b c m number years prescribed completion works
        work civil engineering execution executed maximum taking into account completed progress price prices level current updated existing commitments commitment going ongoing on
        invited estimated cost total expected inter alia equal exceed exceeds put period multiplying factor hand balance"""),
    "similar_work": _words("""similar nature type category class kind work works job jobs contract contracts project projects order orders experience experienced executed executing execution
        completed complete completes completing completion period successful successfully satisfactory satisfactorily past performance certificate certificates cost costing costs valued valuing worth
        amounting equal estimated advertised put issued engineering estimate definition respective successfully
        individually tendered commissioned commissioning physically substantially done performed carried handled delivered finished awarded sector services service undertaking handling
        विगत पिछले समान कार्य कार्यों अनुभव लागत पूर्ण किया किये अनुमानित मूल्य प्रकृति प्रकार निविदित एक दो तीन कार्यानुभव संपादित सम्पादित निष्पादित"""),
    "certificate": _words("""valid validity certificate certificates certification certified registration registrations registered register licence licences license licenses licensed number no code issued
        issuing issue authority concerned competent department departments government enlisted enlistment empanelled empanelment enrolled enrolment class category grade act mp miscellaneous
        provisions statutory card duly holder accreditation accredited standard standards management system quality iso level maturity compliance legal legally active existing uptodate allotted obtained concerned appropriate respective
        विभाग श्रेणी लोक निर्माण पंजीकरण पंजीकृत पंजीयन जारी सक्षम प्राधिकारी लाइसेंस अनुज्ञप्ति कार्ड संख्या"""),
    "emd": _words("""emd earnest money deposit deposited bid security tender fee fees processing cost paid pay payable payment payments mode through via neft rtgs imps upi net banking netbanking gateway
        portal e demand draft drafts dd bank banks banker's bankers guarantee bg bgs fixed fd fdr receipt receipts term insurance surety bond pledged scheduled nationalised nationalized commercial
        drawn cheque cheques payee crossed electronic electronically mstc gem treasury challan account ifsc remitted remit separately along either non refundable nonrefundable gst inclusive including plus transaction
        charges declaration lieu exact interest धरोहर बयाना जमा"""),
    "jv_terms": _words("""joint venture ventures jv jvs consortium consortia partner partners member members lead allowed permitted accepted acceptable applicable agreement mou jointly severally
        share maximum number participation participate formed association individual sole"""),
    "mse_relief": _words("""mse mses msme msmes micro small enterprise enterprises startup startups udyam nsic registered registration certificate valid exemption exempted relaxation relaxed relax
        exempt preference purchase benefit benefits policy public procurement order granted given allowed available applicable prior turnover experience years past emd avail availing claim claiming
        dpiit recognised recognized government india goi"""),
}
_VOCAB["registration"], _VOCAB["tender_fee"] = _VOCAB["certificate"], _VOCAB["emd"]

_AUDIT_DAY = (r"(?:\b(?:for\s+the\s+(?:year|period)\s+)?(?:ending|ended|as\s+on|as\s+at|as\s+of|upto|up\s+to)\s+)?(?:the\s+)?31(?:st)?\s*(?:of\s+)?march,?\s+of\s+(?:the\s+)?"
              r"(?:(?:immediate(?:ly)?|last)\s+)?(?:previous|preceding|last)\s+(?:financial\s+)?year")
_LAST_AUDIT = (r"\b(?:as\s+per\s+|as\s+on\s+|in\s+|from\s+)?(?:the\s+)?(?:date\s+of\s+)?(?:the\s+)?(?:last|latest|preceding)\s+audited\s+(?:balance\s+sheets?|accounts?|financial\s+statements?)")
_BID_DAY = (r"\b(?:as\s+)?(?:on|at|upto|up\s+to|till|as\s+on|as\s+of)\s+(?:the\s+)?(?:last\s+|due\s+|closing\s+)?(?:date|day|time)(?:\s+and\s+time)?(?:\s+of)?(?:\s+(?:the\s+)?(?:bid|tender|offer)s?)?\s+"
            r"(?:submission|opening|closing|receipt)(?:\s+of\s+(?:the\s+)?(?:bid|tender|offer)s?)?")
_DAYS = tuple(re.compile(p, re.I) for p in (_AUDIT_DAY, _LAST_AUDIT, _BID_DAY, r"\bone\s+single(?=\s+(?:similar\s+|completed\s+){0,2}(?:work|contract|order|project)\b)"))
_PHRASES: dict[str, tuple[re.Pattern, ...]] = {k: tuple(bounded(p, re.I) for p in v) for k, v in {
    "turnover": (_AUDIT_DAY, _LAST_AUDIT, r"\bturn\s+over\b", r"\bunique\s+document\s+identification\s+number\b(?:\s*\(\s*udin\s*\))?(?:\s+of\s+(?:the\s+|a\s+)?(?:practi[sc]ing\s+)?(?:chartered\s+accountant|ca|statutory\s+auditor))?", r"\b(?:in|on|from)\s+(?:maintenance\s*(?:/|and|or)\s*)?(?:all\s+classes\s+of\s+)?(?:civil\s+)?(?:engineering\s+)?construction\s+works?\b(?:\s+only)?", r"\bequal\s+to\b", r"\bending\s+(?:on\s+)?(?:the\s+)?31(?:st)?\s+march\b(?!,?\s*20)", r"\(\s*3\s+वर्ष\s+का\s*\)", r"औसत\s+निकालने\s+के\s+लिए\s+उस\s+वर्ष\s+पर\s+भी\s+विचार\s+किया\s+जाए?गा,?\s*जिसमें\s+कोई\s+टर्न\s*-?\s*ओवर\s+नहीं\s+दिखाया(?:\s+गया)?(?:\s+(?:है|हो))?",
                 r"\b(?:shall\s+)?means?\s+(?:the\s+)?(?:total\s+)?revenue\s+from\s+operations?\b(?:\s*(?:as\s+)?(?:incorporated|shown|reflected|reported)\s+in\s+(?:the\s+)?profit\s*(?:&|and)\s*loss\s+account)?(?:\s*,?\s*(?:excluding|but\s+excludes?)\s+(?:the\s+)?other\s+income)?(?:\s*,?\s*(?:e\.?\s*g\.?|such\s+as|like)\s*,?\s*(?:sale\s+of\s+(?:fixed\s+)?assets|interest|dividend|rent)(?:\s*(?:,|and|or)\s*(?:sale\s+of\s+(?:fixed\s+)?assets|interest|dividend|rent))*)?", r"\b(?:shall\s+be\s+)?(?:calculated|computed|worked\s+out|taken)\s+as\s+(?:an?\s+|the\s+)?average\s+of\s+[“\"‘']?(?:the\s+)?total\s+contractual\s+payments?[”\"’']?", r"\(?\s*(?:excluding|exclusive\s+of|net\s+of)\s+gst\s*\)?", r"\bon\s+construction\s+works?\b", r"\byears?\s+in\s+which\s+no\s+turn\s*-?\s*over\s+is\s+shown\s+(?:would|will|shall)\s+also\s+be\s+considered\s+for\s+working\s+out\s+the\s+average", PCT_OF_BASE_RE.pattern,
                 r"\(\s*(?:rs\.?|₹|inr)?\s*in\s+(?:lakhs?|lacs?|crores?)\s*\)"),
    "net_worth": (_AUDIT_DAY, _LAST_AUDIT, _BID_DAY, PCT_OF_BASE_RE.pattern, r"\bas\s+on\s+(?:the\s+)?last\s+day\s+of\s+(?:the\s+)?(?:previous|preceding|last)\s+(?:financial\s+)?year",
                  r"\b(?:for|in|during|of)\s+(?:the\s+)?(?:immediate(?:ly)?\s+)?(?:last|latest|preceding|previous)\s+(?:audited\s+|completed\s+)?(?:financial|accounting)\s+year(?!s)", r"\bshall\s+be\s+calculated\b"),
    "solvency": (r"(?:अनुमानित|प्राक्कलित)\s+लागत(?=\s*(?:\x01|के\s+बराबर))", r"\bfrom\s+any\b|\bany\s+(?=(?:nationali|schedul|commerc|bank))", r"\b(?:nationali[sz]ed|scheduled|commercial)\b(?=[\s/,]*(?:or\b|and\b|/|,|nationali|schedul|commerc|bank|\s)*)",
                 PCT_OF_BASE_RE.pattern),
    "working_capital": (_AUDIT_DAY, _LAST_AUDIT, r"\b(?:nationali[sz]ed|scheduled|commercial)\s+banks?", PCT_OF_BASE_RE.pattern),
    "profit": (r"\b(?:ending|ended)\s+(?:on\s+|with\s+)?(?:the\s+)?(?:financial\s+year|fy)\b(?!\s*\d)", _AUDIT_DAY, _LAST_AUDIT, r"\(?\s*\bprofit\s+after\s+tax\s+(?:should|shall|must)\s+be\s+positive\s*\)?", r"\bavailable\b", r"\(?\s*standalone\s+(?:financial\s+)?(?:statements?|accounts?|balance\s+sheets?)\s*\)?", r"\bnot\s+(?:have\s+)?(?:incurred|incur|suffered|suffer|sustained|reported|made|make|had|have)\s+(?:an?\s+|any\s+)?(?:loss\w*)?", r"\bconsecutive\b", r"\bin\s+(?:not\s+)?more\s+than\s+(?:one|two|three|\d)\s*(?:\(\s*\w+\s*\)\s*)?years?"),
    "bid_capacity": (r"\bat\s+(?:the\s+)?current\s+price\s+level", r"\bmore\s+than\s+(?=(?:the\s+)?(?:total\s+)?(?:bid|estimated|tender|amount|value))", r"\bin\s+any\s+one\s+(?:of\s+(?=(?:the\s+)?(?:last|preceding|previous)\b|\x01)|(?=\x01)|(?:financial\s+)?year\b)",
                     r"\bduring\s+(?:the\s+)?(?:next\s+)?n\s+years?|\bduring\s+(?:the\s+)?(?:completion\s+)?period\s+of\s+completion\b|\bfor\s+(?:which\s+)?(?:the\s+)?(?:bids?|tenders?)\s+(?:is|are|has\s+been)?\s*invited",
                     r"\bas\s+well\s+as\b", r"\bonly\s+if\b", r"\bnext\b(?=[^.;]{0,20}\byears?)"),
    "similar_work": (r"(?:किसी\s+भी\s+)?(?:राजकीय|शासकीय|सरकारी)\s+[ऀ-ॣ]+\s*(?:अथवा|या|/)\s*(?:राजकीय|शासकीय|सरकारी|सार्वजनिक)\s+[ऀ-ॣ]+", r"(?<![ऀ-ॿ])(?:अथवा|या)(?=\s*(?:\(\s*\w\s*\)\s*)?(?:कोई\s+)?(?:एक|दो|तीन|\d)\s+(?:[ऀ-ॿ]+\s+){0,2}कार्य)", r"\bcarried\s+out\b", r"\bduring\s+(?:the\s+)?period\s+(?=in\s+the)", r"\(\s*(?:including|inclusive\s+of)\s+(?:all\s+)?tax(?:es)?\s*\)", r"\bexecuted\s+in\s+india\b", r"\*?\s*(?:all\s+)?(?:the\s+)?(?:above\s+)?amounts?\s+(?:are\s+|is\s+|shall\s+be\s+)?round(?:ed)?\s+off\s+to\b[^;,]{0,80}?(?:rs\.?\s*[\d,]+|\x01+|nearest\s+\w+)",
                     r"\b(?:and|&)\s+(?:other\s+)?(?:allied|associated|ancillary)\s+(?:civil\s+)?works?\b", r"\bequivalent\s+to\s+(?:an?\s+|the\s+)?amount\s+of\b", r"\beach\s+work\s+executed\b", r"\btechnical\s+(?:capacity|capability)\b", r"\bof\s+(?:the\s+)?(?:ecv|ecpt|pac)\b", r"\bsimilar\s+nature\s+(?:shall\s+|would\s+)?means?\b", r"\bof\s+aggregate\s+(?=value|cost|amount)", r"\bof\s+magnitude\b", r"\b(?:one|a)\s+single(?=\s+(?:similar\s+|completed\s+){0,2}(?:work|contract|order|project)\b)", r"\bnon\s*-?\s*(?:cpwd\s+)?(?:registered|enlisted)\s+(?:contractors?|bidders?|firms?)\b", r"\b(?:any\s+(?:one\s+)?|either\s+(?:one\s+)?|one\s+)of\s+the\s+(?:following|above|below)(?:\s+(?:criteria|conditions|options))?|\beither\b", r"\bcompleted\s+or\s+substantially\s+completed\b",
                     r"\beach\b(?=\s*(?:\(|of\b|cost|valu|work|contract|i\.?\s*e|not\b|at\s*least|having|worth|with\b|amount|minimum|equal|\x01|≥|>|rs|₹|inr|,|;|\.|or\b|$|\d|in\s+(?:the\s+)?last|during|completed))",
                     r"\b(?:from|by)\s+(?:the\s+)?(?:client|employer|owner)s?\b", r"\b(?:ongoing|on\s*-?\s*going|incomplete|running)\s+works?\s+(?:shall|will|are|is)\s+not\s+(?:be\s+)?(?:considered|counted|accepted|eligible)", _PCT,
                     r"\b(?:in|under|through|by|against)\s+(?:a\s+|one\s+)?single\s+(?:contract|work\s*order|order|agreement)\b", r"\bas\s+(?:a\s+)?(?:prime|main|sole)\s+contractor\b",
                     r"\b(?:the\s+)?(?:(?:work|completion|experience|performance)\s+)*certificates?\s+(?:to\s+be\s+|shall\s+be\s+|should\s+be\s+|must\s+be\s+|duly\s+)*(?:signed|issued|certified|countersigned)\s+by\s+"
                     r"(?:an?\s+|the\s+)?(?:officer|authority)?\s*(?:not\s+below|of|in)?\s*(?:the\s+)?(?:rank\s+of\s+)?(?:an?\s+|the\s+)?(?:executive\s+engineer|competent\s+authority|engineer\s*-?\s*in\s*-?\s*charge|client|employer)"
                     r"(?:\s+or\s+(?:equivalent|above|its\s+equivalent))?", r"\b(?:signed|issued)\s+by\s+(?:an?\s+)?officer\s+not\s+below\s+(?:the\s+)?(?:rank\s+of\s+)?executive\s+engineer"),
    # The bid form's own wording, the same in every bid.
    "experience_years": (r"उन्हीं\s*/\s*समान\s+सेवा\s+के\s+लिए\s+अपेक्षित\s+विगत\s+अनुभव\s+के\s+वर्ष\s*/?", r"\byears?\s+of\s+past\s+experience\s+required\s+for\s+(?:the\s+)?same\s*/\s*similar\s+service\b", r"\bfor\s+(?:the\s+)?number\s+of\s+years\s+as\s+indicated\s+above\s+in\s+(?:the\s+)?bid\s+document",
                         r"\(\s*ending\s+month\s+of\s+march\s+prior\s+to\s+(?:the\s+)?bid\s+opening\s*\)", r"\bof\s+providing\s+similar\s+type\s+of\s+services?\s+to\s+any\s+central\s*/\s*state\s+govt\s+organi[sz]ation\s*/\s*psu", r"\bin\s+support\s+of\s+having\s+provided\s+services\s+during\s+each\s+of\s+the\s+financial\s+years?"),
    "certificate": (r"\b(?:or|and)\s+(?:any\s+)?(?:above|higher|upper)(?:\s+(?:class|category|grade))?\b", r"\bwith\s+the\s+income\s*-?\s*tax\s+department\b|\bprovident\s+fund\s*\(\s*epf\s*\)(?:\s+organi[sz]ation)?|\bstate\s+insurance\s*\(\s*esic?\s*\)(?:\s+corporation)?",
                    r"\bor\s+['‘]?appropriate['’]?\s+class\s+in\s+any\s+(?:govt|government)\.?(?:\s*/\s*semi\s*-?\s*(?:govt|government)\.?)?\s+(?:dept|department)s?\.?",
                    r"\bwith\s+j\s*&\s*k\s+govt\.?|\band\s+other\s+state\s*/\s*u\.?t\.?\s*/\s*central\s+governments?\b", r"\b(?:up|mp|ap|hp|wb|tn)\s+(?:state\s+)?(?:pwd|public\s+works(?:\s+department)?)\b", r"\b(?:and\s+)?(?:shall|should|must)\s+quote\s+(?:the\s+|its\s+|their\s+)?(?=gst|pan\b|\x01)", r"\bunder\s+the\s+private\s+security\s+agencies\s*(?:\(\s*regulations?\s*\)\s*)?act\s*,?\s*(?:2005)?", r"\bof\s+both\b|,?\s*\bif\s+(?:so\s+)?(?:registered|enrolled|available)(?:\s+(?:as|under|with)\s+(?:an?\s+)?(?:mses?|msmes?|start\s*-?\s*ups?|micro\s+(?:and|or|/)\s+small\s+enterprises?))?\b", r"\((?:quality|occupational|environmental?|information|food|energy)\s+(?:health\s+(?:and|&)\s+safety|management|security|safety)[^()]{0,40}\)", r"\balong\s*-?\s*with\s+(?:the\s+)?(?:technical\s+|online\s+)?(?:bid|tender|offer)s?\b", _BID_DAY, r"\bissued\s+by\s+(?:the\s+|any\s+)?(?:(?:central|state)\s*(?:government|govt)?\s*(?:/|or|and)\s*(?:the\s+)?){1,2}(?:(?:central|state|electricity|electrical|government|govt)\.?\s*)*(?:authority|authorities|government|govt|board|department)\b",
                    r"\bin\s+the\s+name\s+of\s+(?:the\s+)?(?:bidder|tenderer|contractor|firm|agency|company|applicant)\b", r"\bissued\s+by\s+(?:the\s+)?(?:income\s*-?\s*tax\s+(?:department|authorit\w+)|(?:competent|concerned|appropriate|respective)\s+(?:\w+\s+)?(?:authorit\w+|department)|(?:an?\s+)?(?:accredited|recogni[sz]ed)\s+(?:body|agency|certification\s+body))",
                    r"\bfrom\s+(?:an?\s+)?(?:accredited|recogni[sz]ed)\s+(?:body|agency|certification\s+body)", r"\bemployees?['’]?s?\s+provident\s+fund(?:\s+organi[sz]ation)?", r"\bemployees?['’]?s?\s+state\s+insurance(?:\s+corporation)?", r"\bto\s+participate\b", r"\(\s*regulation\s+(?:and|&)\s+abolition\s*\)", r"\bunder\s+(?:the\s+)?(?:centrali[sz]ed|single\s+window|unified|online|electronic|e)\s*-?\s*registration(?:\s+(?:system|scheme|process))?\b", r"\b(?:or|and)\s+(?:above|higher)(?:\s+(?:class|category|grade))?\b", r"\bif\s+(?:applicable|any)\b|\bwherever\s+applicable\b", r"\bact,?\s*(?:19|20)\d\d\b",
                    r"\bor\s+(?:its\s+)?equivalent\b", r"\b(?:any\s+)?(?:(?:central|state)\s*(?:/|or|and)?\s*){0,2}(?:government|govt)\s+(?:departments?|organi[sz]ations?|bod(?:y|ies))",
                    r"\bany\s+(?=state\s)|\bstate\b(?=\s+(?:pwd|public|government|govt))"),
    "emd": (r"\bin\s+favou?r\s+of\s+[^.;]{0,120}", r"\bpayable\s+at\s+[^.;,]{0,60}", r"\b(?:valid(?:ity)?|beyond)\b[^.;]{0,40}?\d{2,3}\s*(?:\(\s*[\w ]+\s*\)\s*)?days(?:\s+(?:beyond|from|after)\s+[^.;]{0,70})?",
            r"(?<![^.;])[^.;]*\b(?:refund|return|forfeit|releas)\w*\b[^.;]*", r"\bno\s+interest\b|\b(?:mode|portal|gateway|online|transfer)\s+only\b", r"\bin\s+(?:the\s+)?(?:form|shape)\s+of\b|\bany\s+(?=(?:nationali|schedul|commerc|bank|of\s+the\s+follow))|\bin\s+lieu\s+of\b", PCT_OF_BASE_RE.pattern,
            _PCT + r"\s*gst"),
    "jv_terms": (r"\b(?:sub\s*-?\s*(?:letting|contracting|contacting|contracts?)|and\s*/?\s*or)\b(?=[^.;]*\bnot\b)", r"संयुक्त\s+(?:उपक्रम|उद्यम)|(?:मान्य|अनुमत|स्वीकार्य|अनुमति)\s+(?:नहीं|नही)(?:\s+(?:है|होगा|होगी|हैं))?", r"\bspecial\s+purpose\s+vehicles?\b|\bspvs?\b", r"\bnot\b(?=\s+(?:be\s+)?(?:allowed|permitted|accepted|eligible))", r"\bup\s*to\s+(?:a\s+)?(?:maximum\s+(?:of\s+)?)?(?:\d|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:partners?|members?)", r"\bincluding\s+(?=(?:joint|jv|consort))", r"\bmaximum\s+(?:of\s+)?(?:\d|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:partners?|members?)", r"\b(?:not\s+(?:be\s+)?(?:more\s+than|exceed(?:ing)?)|up\s*to)\s+(?:\d|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:partners?|members?)"),
    "mse_relief": (r"\breservation\b|\bwhose\s+credentials\s+are\s+validated\s+online\s+through\b", r"\bstart\s*-?\s*ups?\b", r"\bsubject\s+to\s+(?:meeting|their\s+meeting|fulfil\w*)\s+[^.;]{0,30}?quality\s+(?:and|&)\s+technical\s+specifications?",),
}.items()}
_PHRASES["registration"], _PHRASES["tender_fee"] = _PHRASES["certificate"], _PHRASES["emd"]
# Money and "at the closing date" mean nothing special here; the row's own rule looks at the figures.
_PHRASES["emd_relief"] = (re.compile(r"\bstart\s*-\s*ups?\b|\bstart\s+ups?\b", re.I), re.compile(r"\b100\s*%|\bfully\b|\bcompletely\b", re.I), re.compile(r"\b(?:rule|gfr)\s*[-–]?\s*170\b(?:\s*\(\w+\))*|\bgfr[\s,-]*(?:19|20)\d\d\b|\border,?\s*(?:19|20)\d\d\b", re.I),
                          re.compile(r"\bnot\s+(?:be\s+)?required\s+to\b|\bneed\s+not\b|\bsubject\s+to\s+(?:the\s+)?(?:submission|production)\s+of\b|\bon\s+(?:the\s+)?(?:submission|production)\s+of\b", re.I))
_VOCAB["emd_relief"] = _VOCAB["mse_relief"] | _VOCAB["emd"] - _words("plus non interest") | _words(
    "bidder mse units unit industries industry ssi dic kvic from under scheme payment submission deposit waived waiver waive stand stands seek sought having valid yes ministry msme")

_JV = r"(?:joint\s*[-–]?\s*ventures?|consorti(?:ums?|a)|jvs?)"
_JV_RE = re.compile(rf"\b{_JV}\b|\b(?:lead|each|other)\s+(?:partner|member)", re.I)
_JV_RULE_RE = re.compile(rf"(?:\b(?:the\s+)?(?:formation\s+of\s+|participation\s+(?:by|of|through|in)\s+|bids?\s+(?:by|from)\s+)?\(?{_JV}\)?(?:\s*(?:/|and\s*/?\s*or|or|and|,|(?=\())\s*\(?{_JV}\)?)*\s*(?:/\s*\w+\s+)?(?:bids?\s+)?"
                         r"(?::|-|–|(?:is|are|shall|will|may|can)\s+)?\s*(?:not\s+|also\s+|be\s+)*(?:allowed|permitted|accepted|acceptable|considered|entertained|eligible|applicable|permissible)"
                         rf"|\bno\s+{_JV}\b(?:\s*(?:/|or)\s*{_JV})*(?:\s+(?:is|are|shall\s+be|will\s+be)\s+(?:allowed|permitted|accepted|considered|entertained))?)", re.I)
# From here on the sentence speaks to a joint venture only.
_JV_SCOPE_RE = re.compile(rf"\b(?:in\s+(?:the\s+)?case\s+of|in\s+case|if|for|where)\b[^.;]{{0,40}}?(?<!\bas\sa\s)\b{_JV}\b|\b(?:the\s+)?(?:lead|each|every|all|other)\s+(?:the\s+)?(?:partner|member)s?\b|\b(?:partner|member)s?\s+of\s+(?:the\s+)?{_JV}\b|"
                          rf"\b(?:the\s+)?{_JV}\s+(?:shall|must|should|may|can|agreement|partners?|members?|mou|has|have|to)\b|\ba\s+{_JV}\s+(?:shall|must|should)\b", re.I)
_SOLO_AGAIN_RE = bounded(r"[,;:]?\s*\b(?:and|but|while|whereas|however|further|also)\b,?\s+(?:that\s+)?(?:the\s+|a\s+|every\s+|any\s+)?(?:sole\s+|single\s+|individual\s+)?(?:bidder|tenderer|contractor|applicant|firm|company|work)s?\s+"
                            r"(?:must|shall|should|has|have|is|are|will|also)\b", re.I)
_TOKEN_RE = re.compile(r"[a-z]+(?:['’][a-z]+)?|\d+(?:[.,]\d+)*\s*%?|[ऀ-ॣ]+", re.I)


# Plain words that still make a condition when they stand together: what the bidder must be, or whose figure is meant.
_HIDDEN_RE = re.compile(r"\b(?:be|is|are|being)\s+(?:an?\s+)?(?:\w+\s+){0,3}?(?:company|firm|agency)\b|\bholding\s+(?:company|firm)\b|\b(?:its|their|his)\s+(?:contractors?|clients?|company|firm)\b", re.I)


_LOSS_RE = re.compile(r"\b(?:no|without|nil|not\s+(?:show|have|suffer|incur)\w*)\s+(?:any\s+|a\s+)?(?:\w+\s+)?loss(?:es)?\b", re.I)


def singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _cut(shown: list[str], start: int, end: int) -> None:
    for i in range(start, end):
        shown[i] = BLANK


def _cut_jv(text: str, shown: list[str]) -> None:
    """A sole bidder is not bound by what the clause asks of a joint venture. What it asks of the bidder stays."""
    pos = 0
    for s in sentences(text):
        at = text.find(s, pos)
        if at < 0:
            continue
        pos = at + len(s)
        if not _JV_RE.search(s):
            continue
        for m in _JV_RULE_RE.finditer(s):
            _cut(shown, at + m.start(), at + m.end())
        rest = "".join(shown[at:at + len(s)])
        if m := _JV_SCOPE_RE.search(rest):
            # "Bidders in case of JV ..." binds from the scope words on; what stands before them is read normally.
            again = _SOLO_AGAIN_RE.search(rest, m.end())
            _cut(shown, at + m.start(), at + (again.start() if again else len(s)))


def leftover(text: str | None, kinds: Iterable[str], read: Iterable[str | re.Pattern] = (), words: Iterable[str] = (), used: Iterable[date] = ()) -> list[str]:
    """
    The pieces of `text` no rule understood, as they stand in the clause. `kinds` are the rules that read it, `read` the
    exact phrases those rules used, `words` further words that are answered (the name of the matching work).
    """
    kinds = list(kinds)
    t, now, known = _uncut(text, tuple(kinds), tuple(read), tuple(words))
    # "balance sheets showing no loss" stands in a line on papers and still asks for a result.
    losses = [] if "profit" in kinds else [m.group(0) for m in _LOSS_RE.finditer(t)]
    return _pieces(t, now, known, set(used)) + [t[m.start():m.end()] for m in _HIDDEN_RE.finditer(now)] + losses


# Words that let a bidder in by another door, whatever stands around them. A failure is not final while one of them is unread.
_LETS_IN_RE = re.compile(
    r"\bnot\s+(?:\w+\s+){0,4}?(?:reject\w*|disqualif\w*|ineligible|debarred|grounds?)\b|\bneed(?:s|ed)?\s+not\b|\bnot\s+(?:be\s+)?(?:necessary|required|needed|essential|mandatory|compulsory|insisted|applicable|apply)\b|\bnot\s+(?:a\s+)?bar\b|"
    r"\b(?:also|even|equally|still)\s+(?:be\s+)?(?:accept\w*|consider\w*|count\w*|eligible|qualif\w*|admissible|allowed|taken|treated|recogni[sz]\w*|reckon\w*|suffic\w*|do\b)|"
    r"\b(?:may|can|could)\s+(?:also\s+|however\s+)?(?:be\s+)?(?:accept\w*|consider\w*|count\w*|taken|relax\w*|reckon\w*|club\w*|add\w*|met|satisf\w*|qualif\w*|rely|use)|"
    r"\b(?:may|can|could|might|reserves?\s+the\s+right\s+to|at\s+(?:its|his|their)\s+discretion)\s+(?:also\s+|however\s+)?(?:be\s+)?(?:overlook\w*|ignor\w*|permit\w*|allow\w*|condon\w*|disregard\w*|admit\w*|agree\w*|treat\w*|recogni[sz]\w*|extend\w*)|\bshortfalls?\b|\btoleran\w*|\bmarginal\w*|\bdiscretion\w*|"
    r"\b(?:shall|will)\s+(?:be\s+)?(?:suffic\w*|do\b|condon\w*|overlook\w*)|\b(?:is|are)\s+(?:also\s+)?(?:acceptable|sufficient|enough|permissible|admissible)\b|"
    r"\brelax\w*|\bexempt\w*|\bwaive\w*|\bexcus\w*|\bconcession\w*|\bdispens\w*|\bcondon\w*|\bspared\b|\blenien\w*|\bunless\b|\bexcept\w*|\balternativ\w*|\bin\s+lieu\b|\binstead\b|\bin\s+place\s+of\b|\bfailing\s+which\b|"
    r"\bdeemed\b|\bnotwithstanding\b|\brel(?:y|ies|ied|iance)\b|\bsuffic\w*|\b(?:best|top)\b|\bany\s+(?:two|three|four|2|3|4)\b|\bconsecutive\s+(?:two|three|2|3)\b|\bpooled\b|"
    "छूट|शिथिल|रियायत|(?:आवश्यक|अनिवार्य|लागू|ज़रूरी|जरूरी)\\s+नहीं|भी\\s+(?:मान्य|स्वीकार|मान|विचार|पात्र|गणना)|के\\s+(?:स्थान\\s+पर|बदले)|अथवा|(?<![ऀ-ॿ])या(?![ऀ-ॿ])|सिवाय|छोड़कर|सर्वश्रेष्ठ|सर्वोत्तम|किन्ही", re.I)


_OTHER_PROOF_RE = re.compile(r"\d|%|\b(?:relevant|equivalent|experience|certificates?|registr\w+|enlist\w+|turnover|solvency|net\s+worth|partners?|parent|holding|group|sister|completed|executed|works?|contracts?|projects?|half|part)\b", re.I)


def _without_name_or(piece: str) -> str:
    """The piece without each "or" that no figure or other proof follows before the sentence ends."""
    out = []
    for part in re.split(r"([.;])", piece):
        last = max((m.start() for m in _OTHER_PROOF_RE.finditer(part)), default=-1)
        out.append(re.sub(r"\bor\b", lambda m: m.group(0) if m.end() <= last else " ", part, flags=re.I))
    return "".join(out)


def lets_in(text: str | None, kinds: Iterable[str], read: Iterable[str | re.Pattern] = (), words: Iterable[str] = ()) -> list[str]:
    """The sentences of `text` with loosening words that no rule used. Ordinary words around them do not hide them."""
    t, now, _ = _uncut(text, tuple(kinds), tuple(read), tuple(words))
    out: list[str] = []
    for m in _LETS_IN_RE.finditer(now):
        start = max(t.rfind(x, 0, m.start()) + len(x) for x in (". ", "; ", "। ")) if any(t.rfind(x, 0, m.start()) >= 0 for x in (". ", "; ", "। ")) else 0
        ends = [i for x in (". ", ";", "।") if (i := t.find(x, m.end())) >= 0]
        said = t[start:min(ends, default=len(t))].strip(" .;")
        if not relief_sentences.refuses(said) and said not in out:
            out.append(said)
    return out


@lru_cache(maxsize=256)
def _vocabulary(kinds: frozenset[str]) -> frozenset[str]:
    known = _COMMON.union(*(_VOCAB.get(k, frozenset()) for k in kinds))
    return frozenset(known | {singular(w) for w in known})


@lru_cache(maxsize=512)
def _uncut(text: str | None, kinds: tuple[str, ...], read: tuple[str | re.Pattern | None, ...], words: tuple[str, ...]) -> tuple[str, str, frozenset[str]]:
    """(the clause, the clause with every understood phrase blanked, the words that need no check)."""
    t = fold_digits(squash(text))
    shown = list(t)
    known = {w.lower() for w in words}
    known |= {m.lower() for m in re.findall(r"\(\s*([A-Z]{2,8})\s*\)", t)} & {"maat", "aat", "atc", "nit", "udin", "psu", "psus", "ecpt", "ecv", "pac", "fy", "bds", "ca", "epc"}
    known = _vocabulary(frozenset(kinds)) | known | {singular(w) for w in known}
    for rx in _DAYS:        # read whole, before the period rules take a part of them
        for m in rx.finditer(t):
            _cut(shown, m.start(), m.end())
    for item in read:
        if not item:
            continue
        rx = item if isinstance(item, re.Pattern) else re.compile(re.escape(fold_digits(squash(item))), re.I)
        for m in rx.finditer(t):
            _cut(shown, m.start(), m.end())
    if "jv_only" not in kinds:
        _cut_jv(t, shown)
    if "emd_relief" not in kinds:       # who is spared a payment, and on what proof, is read word by word
        for start, end in (*roles.anchors(t), *roles.proof(t, kinds)):
            _cut(shown, start, end)
    for rx in (*(p for k in kinds for p in _PHRASES.get(k, ())), *_COMMON_PHRASES):
        for m in rx.finditer("".join(shown)):
            _cut(shown, m.start(), m.end())
    if MONEY_KINDS & set(kinds):
        for a in find_money(t):
            head = _MONEY_HEAD_RE.search(t[:a.start])
            tail = _MONEY_TAIL_RE.match(t, a.end)
            _cut(shown, head.start() if head else a.start, tail.end() if tail else a.end)
    for rx in (_WORD_FIGURE_RE,):
        now = "".join(shown)
        for m in rx.finditer(now):       # "seven (7)": one figure, still a figure
            inner = m.group().index("(")
            _cut(shown, m.start() + inner, m.end())
    for m in _OPTION_MARK_RE.finditer(t):
        _cut(shown, m.start(), m.end())
    for rx in (_MARKER_RE, _CLAUSE_NO_RE):
        for m in rx.finditer("".join(shown)):
            _cut(shown, m.start(), m.end())
    return t, "".join(shown), known


def _pieces(original: str, shown: str, known: frozenset[str] | set[str], used: set[date]) -> list[str]:
    out: list[str] = []
    start = end = gap = None
    before: list[int] = []

    def close() -> None:
        nonlocal start
        if start is not None:
            piece = original[start:end].strip(" ,;:.()-–")
            # Only what is still open in it is weighed: the words a rule used are blank by now.
            if piece and piece not in out and carries(shown[start:end].replace(BLANK, " "), used):
                out.append(piece)
        start = None

    last = 0
    for m in _TOKEN_RE.finditer(shown):
        word = m.group().lower().replace("’", "'")
        plain = word in known or singular(word) in known or singular(word.split("'")[0]) in known
        if re.search(r"[.;]\s|\x01", shown[last:m.start()]):
            if re.search(r"[.;]\s", original[last:m.start()]):
                close()
            before = []
        last = m.end()
        if plain:
            before.append(m.start())
            gap = (gap or 0) + 1
            if gap > 4:
                close()
            continue
        if start is None:
            start = before[-2] if len(before) >= 2 else before[-1] if before else m.start()
        end, gap, before = m.end(), 0, []
    close()
    return out


# Words that offer another way in, or another way of adding up. Any other unknown word can only ask for more.
_LOOSENS_RE = re.compile(r"\b(?:or|either|alternativ\w*|relax\w*|exempt\w*|waive\w*|concession\w*|unless|except\w*|if|lower|lesser|less|aggregate\w*|cumulativ\w*|total\w*|sum|combined|together|taken|altogether|"
                         r"add(?:s|ed|ing)?\s+up|add(?:ed|ing)|spread|half|quarter|one\s*-?\s*third|two\s*-?\s*thirds|times|weight\s*-?\s*ages?|enhanc\w*|escalat\w*|updated?|indexed|discount\w*|reduc\w*|"
                         r"holding|parent|subsidiar\w*|group|sister|associates?|affiliat\w*|promoters?|oem|manufacturer\w*|prefer\w*|desir\w*|optional|provided|whichever|pro\s*-?\s*rata|partners?|"
                         r"not\s+(?:applicable|mandatory|required|necessary|essential)|need\s+(?:to\s+)?only|only\s+need\w*|suffic\w*|instead|or\s+so|between|across|all\s+years)\b", re.I)
_FIGURE_RE = re.compile(r"\d\s*(?:%|per\s*cent)|(?<![\d./-])\d{4,}(?![\d./-])", re.I)


# "in water or sewerage": the "or" joins two kinds of work, not two ways to qualify.
_KIND_OR_RE = re.compile(r"\bor\s+(?:[a-z]+\s+){0,2}?(?:roads?|bridges?|buildings?|water|sewer\w*|drainage|irrigation|electrical|civil|highways?|culverts?|flyovers?|structures?|pipe\w*|works?|private|public|psus?|government|govt|semi)\b(?![^.;]*\d)", re.I)


_YEARS_OPEN_RE = re.compile(r"\b(?:relax\w*|exempt\w*|waive\w*|concession\w*|unless|except\w*|if|lower|less|instead|alternativ\w*|prefer\w*|desir\w*|optional|not\s+(?:applicable|mandatory|required|necessary|essential)|start\s*-?\s*ups?|ms(?:m)?es?|"
                            r"holding|parent|subsidiar\w*|group|sister|associates?|affiliat\w*|promoters?|directors?|partners?|proprietors?|predecessor\w*|merg\w+|joint|consorti\w+|key|personnel|staff|principal|oem|combined|together|aggregate\w*|total|"
                            r"or\b[^.;]{0,80}\b(?:turnover|certificates?|completed|executed|years?|works?|registr\w+|equivalent))\b", re.I)


def may_undo_failure(pieces: list[str], kind: str) -> bool:
    """
    Whether what was not understood could turn a failure into a pass. A further condition cannot. Another way of adding
    up, an alternative, a relaxation or a figure that was not read can.
    """
    if kind in ("other", "location"):       # a fact of the company itself: only words that spare it can change the answer
        return any(re.search(r"\b(?:relax\w*|exempt\w*|waive\w*|unless|except\w*|provided|if|prefer\w*|desir\w*|optional|undertak\w*|open\s+(?:an?\s+)?(?:office|branch)|within\s+\d+\s+days|after\s+award|not\s+(?:mandatory|required|necessary|essential))\b", p, re.I) for p in pieces)
    if kind == "experience_years":
        # Years cannot be bought: only a relief, another firm's years, or a second way to qualify opens this.
        return any(_YEARS_OPEN_RE.search(p) for p in pieces)
    if kind == "similar_work":
        # An "or" with neither a figure nor another kind of proof after it joins names: "government department, PSU or local body".
        pieces = [_without_name_or(_KIND_OR_RE.sub(" ", p)) for p in pieces]
    return any(_LOOSENS_RE.search(p) or kind in MONEY_KINDS and _FIGURE_RE.search(p) for p in pieces)
