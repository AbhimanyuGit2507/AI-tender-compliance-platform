"""
Four of our own letters in Hindi, Marathi and Gujarati, for departments that work in those languages: the covering
letter, no blacklisting, no near relative and no deviation. English stays the default; the bidder chooses.

The wording is written by hand here, never by an AI, and says the same as the English builders in forms.py. A tender's
own format is always kept in the tender's own words. {name} in a text is a field of the bid file (fields.py) or a
value given by the builder, so a missing fact becomes the same marked blank as in English. A "।" never follows a slot:
after Latin letters the PDF has no glyph for it.
"""
from __future__ import annotations

import re

from app.services.bidpack.blocks import heading, para, run, runs_of, signature, table
from app.services.bidpack.fill import Filler
from app.services.bidpack.forms import LINE, FormContext
from app.services.bidpack.money import group

LETTER_LANGUAGES = ("hi", "mr", "gu")
WORDING_NOTE = "Our wording in {language}. Ask someone who writes official letters in it to read it before you sign."

TEXT: dict[str, dict[str, str]] = {
    "hi": {
        "date": "दिनांक: {line}", "to": "सेवा में,", "subject": "विषय: ", "reference": "संदर्भ: ", "ref": "निविदा संख्या {tender_ref}",
        "dear": "महोदय / महोदया,", "faithfully": "भवदीय,", "for": "कृते {company_name}", "signature": "अधिकृत हस्ताक्षरकर्ता के हस्ताक्षर",
        "name": "नाम: {signatory_name}", "designation": "पदनाम: {signatory_designation}", "place": "स्थान: {place}", "seal": "फर्म की मुहर:",
        "address": "पता: {registered_address}", "contact": "दूरभाष: {phone}    ई-मेल: {email}",
        "p_bidder": "निविदाकार का नाम", "p_work": "कार्य का नाम", "p_no": "निविदा संख्या",
        "letterhead": "(निविदाकार के लेटरहेड पर)",
        "stamp": "(राज्य में लागू मूल्य के नॉन-ज्यूडिशियल स्टाम्प पेपर पर, नोटरी के समक्ष शपथ लेकर)",
        "validity_days": "आपकी शर्तों के अनुसार {since}{bid_validity_days} दिन", "validity_ask": "{bid_validity_days} दिन",
        "validity_months": "आपकी शर्तों में दी गई {since}{months} की अवधि", "validity_none": "निर्धारित अवधि",
        # covering letter
        "cl_title": "आवरण पत्र", "cl_subject": "“{tender_title}” कार्य हेतु निविदा प्रस्तुत करने के संबंध में।",
        "cl_read": "हमने उपरोक्त कार्य के निविदा प्रपत्र पढ़ लिए हैं और उनके अनुसार अपनी निविदा प्रस्तुत कर रहे हैं।",
        "cl_read_covers": "हमने उपरोक्त कार्य के निविदा प्रपत्र पढ़ लिए हैं और उनके अनुसार अपनी निविदा {covers} लिफाफों में प्रस्तुत कर रहे हैं।",
        "cl_corrigenda": "इस निविदा के लिए जारी शुद्धिपत्र / परिशिष्ट ({names}) हमने ध्यान में रखे हैं और हमारी निविदा उन्हीं पर आधारित है।",
        "cl_validity": "हमारी निविदा {validity} तक वैध है।",
        "cl_true": "संलग्न दस्तावेज सूची में दिए गए हैं। इस निविदा में दिए गए कथन और प्रतियां सत्य हैं तथा मूल दस्तावेजों से सत्यापित की जा सकती हैं।",
        "cl_clarify": "इस निविदा के संबंध में स्पष्टीकरण अधोहस्ताक्षरी से प्राप्त करने हेतु हम आपको अधिकृत करते हैं।",
        "emd_paid": "बयाना राशि (EMD) रु. {emd_amount}, लिखत / लेनदेन संख्या {emd_ref}, दिनांक {emd_date}, {emd_bank} द्वारा जमा की गई है।",
        "emd_part": "बयाना राशि (EMD) रु. {amount} {mode} संख्या {ref}{when}{bank} द्वारा जमा की गई है।", "emd_when": ", दिनांक {date}", "emd_of": ", {bank}",
        "online": "ऑनलाइन अंतरण", "dd": "डिमांड ड्राफ्ट", "bg": "बैंक गारंटी", "fdr": "सावधि जमा रसीद (FDR)",
        "emd_exempt": "हम बयाना राशि (EMD) से छूट का दावा करते हैं।",
        "emd_mse": "सूक्ष्म / लघु उद्यम होने के नाते हम बयाना राशि (EMD) से छूट का दावा करते हैं। हमारा अनुरोध पत्र और उद्यम प्रमाणपत्र संलग्न हैं।",
        "emd_startup": "मान्यता प्राप्त स्टार्टअप होने के नाते हम बयाना राशि (EMD) से छूट का दावा करते हैं। हमारा अनुरोध पत्र और DPIIT प्रमाणपत्र संलग्न हैं।",
        # no blacklisting
        "nb_title": "ब्लैकलिस्ट न होने का घोषणा पत्र", "nb_title_stamp": "ब्लैकलिस्ट न होने का शपथ पत्र",
        "nb_who": "मैं, {signatory_name}, पुत्र / पुत्री / पत्नी {signatory_father}, आयु {signatory_age} वर्ष, निवासी {signatory_address}, सत्यनिष्ठा से घोषणा करता / करती हूँ कि:",
        "nb_1": "मैं मेसर्स {company_name} (“निविदाकार”) का / की अधिकृत हस्ताक्षरकर्ता हूँ और उसकी ओर से यह कथन करने हेतु सक्षम हूँ।",
        "nb_2": "निविदा संख्या {tender_ref} के लिए निविदा प्रस्तुत करने की तिथि तक निविदाकार को केंद्र या राज्य सरकार के किसी विभाग, सार्वजनिक उपक्रम, स्वायत्त संस्था या स्थानीय निकाय द्वारा प्रतिबंधित (debarred), काली सूची में दर्ज (blacklisted) या निलंबित नहीं किया गया है।",
        "nb_2_years": "पिछले {years} वर्षों में निविदाकार को केंद्र या राज्य सरकार के किसी विभाग, सार्वजनिक उपक्रम, स्वायत्त संस्था या स्थानीय निकाय द्वारा प्रतिबंधित (debarred), काली सूची में दर्ज (blacklisted) या निलंबित नहीं किया गया है, और निविदा संख्या {tender_ref} के लिए निविदा प्रस्तुत करने की तिथि को ऐसा कोई आदेश प्रभावी नहीं है।",
        "nb_3": "यह कथन असत्य पाए जाने पर निविदा आमंत्रणकर्ता प्राधिकारी निविदा निरस्त कर सकता है और निविदा प्रपत्रों के अनुसार कार्यवाही कर सकता है।",
        "deponent": "शपथकर्ता", "verification": "सत्यापन",
        "verified": "{place} में दिनांक {line} को सत्यापित किया कि उपरोक्त अनुच्छेद 1 से 3 की बातें मेरी जानकारी और विश्वास के अनुसार सत्य हैं और कोई महत्वपूर्ण तथ्य छिपाया नहीं गया है।",
        "notary": "(नोटरी के सत्यापन, मुहर और रजिस्टर संख्या हेतु स्थान)",
        # no near relative
        "nr_title": "घोषणा: विभाग में निकट संबंधी कार्यरत नहीं", "nr_subject": "“{tender_title}” कार्य हेतु निकट संबंधी के बारे में घोषणा।",
        "nr_1": "मैं, {signatory_name}, मेसर्स {company_name} (“निविदाकार”) का / की अधिकृत हस्ताक्षरकर्ता हूँ।",
        "nr_2": "निविदाकार के स्वामी, किसी भागीदार या किसी निदेशक का कोई निकट संबंधी इस निविदा को आमंत्रित करने वाले कार्यालय में, निविदा की निकट संबंधी शर्त में बताए गए किसी पद पर कार्यरत नहीं है।",
        "nr_3": "कार्य पूर्ण होने से पहले इसमें कोई बदलाव होने पर हम निविदा आमंत्रणकर्ता प्राधिकारी को तुरंत सूचित करेंगे।",
        # no deviation
        "nd_title": "निविदा शर्तों की स्वीकृति का घोषणा पत्र", "nd_subject": "“{tender_title}” कार्य हेतु निविदा शर्तों की बिना विचलन स्वीकृति।",
        "nd_1": "हमने अनुबंध की शर्तें, विशिष्टियां (specifications), नक्शे और इस निविदा के लिए प्रकाशित प्रत्येक शुद्धिपत्र / परिशिष्ट पढ़ और समझ लिए हैं तथा हम उन्हें स्वीकार करते हैं।",
        "nd_2": "हमारी निविदा में कोई विचलन (deviation) और कोई शर्त नहीं है। हमारे दस्तावेजों में कोई विचलन पाया जाए तो उसे वापस लिया गया माना जाए।",
    },
    "mr": {
        "date": "दिनांक: {line}", "to": "प्रति,", "subject": "विषय: ", "reference": "संदर्भ: ", "ref": "निविदा क्रमांक {tender_ref}",
        "dear": "महोदय / महोदया,", "faithfully": "आपला विश्वासू,", "for": "{company_name} करिता", "signature": "अधिकृत स्वाक्षरीकर्त्याची स्वाक्षरी",
        "name": "नाव: {signatory_name}", "designation": "पदनाम: {signatory_designation}", "place": "ठिकाण: {place}", "seal": "फर्मचा शिक्का:",
        "address": "पत्ता: {registered_address}", "contact": "दूरध्वनी: {phone}    ई-मेल: {email}",
        "p_bidder": "निविदाकाराचे नाव", "p_work": "कामाचे नाव", "p_no": "निविदा क्रमांक",
        "letterhead": "(निविदाकाराच्या लेटरहेडवर)",
        "stamp": "(राज्यात लागू असलेल्या किमतीच्या नॉन-ज्युडिशियल स्टॅम्प पेपरवर, नोटरीसमोर शपथ घेऊन)",
        "validity_days": "निविदेत नमूद केल्याप्रमाणे {since}{bid_validity_days} दिवस", "validity_ask": "{bid_validity_days} दिवस",
        "validity_months": "निविदेत नमूद केलेला कालावधी ({since}{months})", "validity_none": "निविदा कागदपत्रांत निश्चित केलेला कालावधी",
        "cl_title": "निविदा सादरीकरण पत्र", "cl_subject": "“{tender_title}” या कामासाठी निविदा सादर करण्याबाबत.",
        "cl_read": "वरील कामाची निविदा कागदपत्रे आम्ही वाचली आहेत आणि त्यांनुसार आमची निविदा सादर करत आहोत.",
        "cl_read_covers": "वरील कामाची निविदा कागदपत्रे आम्ही वाचली आहेत आणि त्यांनुसार आमची निविदा {covers} लिफाफ्यांत सादर करत आहोत.",
        "cl_corrigenda": "या निविदेसाठी प्रसिद्ध झालेली पुढील शुद्धिपत्रके / परिशिष्टे आम्ही विचारात घेतली आहेत आणि आमची निविदा त्यांवर आधारित आहे: {names}.",
        "cl_validity": "आमच्या निविदेचा वैधता कालावधी: {validity}.",
        "cl_true": "सोबत जोडलेली कागदपत्रे सूचीत दिली आहेत. या निविदेतील विधाने आणि प्रती खऱ्या आहेत आणि मूळ कागदपत्रांवरून पडताळता येतील.",
        "cl_clarify": "या निविदेबाबत खाली स्वाक्षरी करणाऱ्याकडून स्पष्टीकरण घेण्यास आम्ही आपणास अधिकार देत आहोत.",
        "emd_paid": "बयाणा रक्कम (EMD) रु. {emd_amount}, साधन / व्यवहार क्रमांक {emd_ref}, दिनांक {emd_date}, {emd_bank} यांचेद्वारे जमा केली आहे.",
        "emd_part": "बयाणा रक्कम (EMD) रु. {amount} {mode} क्रमांक {ref}{when}{bank} द्वारे जमा केली आहे.", "emd_when": ", दिनांक {date}", "emd_of": ", {bank}",
        "online": "ऑनलाइन हस्तांतरण", "dd": "डिमांड ड्राफ्ट", "bg": "बँक हमी", "fdr": "मुदत ठेव पावती (FDR)",
        "emd_exempt": "आम्ही बयाणा रकमेतून (EMD) सूट मिळण्याचा दावा करतो.",
        "emd_mse": "सूक्ष्म / लघु उद्योग म्हणून आम्ही बयाणा रकमेतून (EMD) सूट मिळण्याचा दावा करतो. आमचे विनंती पत्र आणि उद्यम प्रमाणपत्र सोबत जोडले आहे.",
        "emd_startup": "मान्यताप्राप्त स्टार्टअप म्हणून आम्ही बयाणा रकमेतून (EMD) सूट मिळण्याचा दावा करतो. आमचे विनंती पत्र आणि DPIIT प्रमाणपत्र सोबत जोडले आहे.",
        "nb_title": "काळ्या यादीत नसल्याचे घोषणापत्र", "nb_title_stamp": "काळ्या यादीत नसल्याचे प्रतिज्ञापत्र",
        "nb_who": "मी, {signatory_name}, वडिलांचे / पतीचे नाव {signatory_father}, वय {signatory_age} वर्षे, राहणार {signatory_address}, सत्यप्रतिज्ञेवर खालीलप्रमाणे घोषित करतो / करते:",
        "nb_1": "मी मेसर्स {company_name} (“निविदाकार”) यांचा / यांची अधिकृत स्वाक्षरीकर्ता असून त्यांच्या वतीने हे विधान करण्यास सक्षम आहे.",
        "nb_2": "निविदा क्रमांक {tender_ref} साठी निविदा सादर करण्याच्या दिनांकापर्यंत निविदाकारास केंद्र किंवा राज्य शासनाचा कोणताही विभाग, सार्वजनिक उपक्रम, स्वायत्त संस्था किंवा स्थानिक स्वराज्य संस्था यांनी प्रतिबंधित (debarred), काळ्या यादीत समाविष्ट (blacklisted) किंवा निलंबित केलेले नाही.",
        "nb_2_years": "मागील {years} वर्षांत निविदाकारास केंद्र किंवा राज्य शासनाचा कोणताही विभाग, सार्वजनिक उपक्रम, स्वायत्त संस्था किंवा स्थानिक स्वराज्य संस्था यांनी प्रतिबंधित (debarred), काळ्या यादीत समाविष्ट (blacklisted) किंवा निलंबित केलेले नाही, आणि निविदा क्रमांक {tender_ref} साठी निविदा सादर करण्याच्या दिनांकास असा कोणताही आदेश अंमलात नाही.",
        "nb_3": "हे विधान खोटे आढळल्यास निविदा मागविणारे प्राधिकरण निविदा नाकारू शकते आणि निविदा कागदपत्रांनुसार कारवाई करू शकते.",
        "deponent": "प्रतिज्ञाकर्ता", "verification": "सत्यापन",
        "verified": "{place} येथे दिनांक {line} रोजी सत्यापित करतो / करते की, वरील परिच्छेद 1 ते 3 मधील मजकूर माझ्या माहितीप्रमाणे व विश्वासाप्रमाणे खरा असून कोणतीही महत्त्वाची बाब लपवलेली नाही.",
        "notary": "(नोटरीचे साक्षांकन, शिक्का आणि नोंदवही क्रमांकासाठी जागा)",
        "nr_title": "घोषणापत्र: विभागात जवळचे नातेवाईक कार्यरत नाहीत", "nr_subject": "“{tender_title}” या कामासाठी जवळच्या नातेवाईकांबाबत घोषणापत्र.",
        "nr_1": "मी, {signatory_name}, मेसर्स {company_name} (“निविदाकार”) यांचा / यांची अधिकृत स्वाक्षरीकर्ता आहे.",
        "nr_2": "निविदाकाराचे मालक, कोणताही भागीदार किंवा कोणताही संचालक यांचे कोणीही जवळचे नातेवाईक ही निविदा मागविणाऱ्या कार्यालयात, निविदेतील जवळच्या नातेवाईकांबाबतच्या अटीत नमूद केलेल्या कोणत्याही पदावर कार्यरत नाहीत.",
        "nr_3": "काम पूर्ण होण्यापूर्वी यात बदल झाल्यास आम्ही निविदा मागविणाऱ्या प्राधिकरणास तत्काळ कळवू.",
        "nd_title": "निविदा अटी मान्य असल्याचे घोषणापत्र", "nd_subject": "“{tender_title}” या कामासाठी निविदा अटी कोणत्याही बदलाशिवाय मान्य असल्याबाबत.",
        "nd_1": "कराराच्या अटी, तांत्रिक तपशील (specifications), नकाशे आणि या निविदेसाठी प्रसिद्ध झालेले प्रत्येक शुद्धिपत्रक / परिशिष्ट आम्ही वाचले व समजून घेतले आहे आणि ते आम्हास मान्य आहे.",
        "nd_2": "आमच्या निविदेत कोणताही बदल (deviation) किंवा कोणतीही अट नाही. आमच्या कागदपत्रांत असा बदल आढळल्यास तो मागे घेतला आहे असे समजावे.",
    },
    "gu": {
        "date": "તારીખ: {line}", "to": "પ્રતિ,", "subject": "વિષય: ", "reference": "સંદર્ભ: ", "ref": "ટેન્ડર નંબર {tender_ref}",
        "dear": "માનનીય સાહેબ / મેડમ,", "faithfully": "આપનો વિશ્વાસુ,", "for": "{company_name} વતી", "signature": "અધિકૃત સહી કરનારની સહી",
        "name": "નામ: {signatory_name}", "designation": "હોદ્દો: {signatory_designation}", "place": "સ્થળ: {place}", "seal": "પેઢીનો સિક્કો:",
        "address": "સરનામું: {registered_address}", "contact": "ફોન: {phone}    ઈ-મેલ: {email}",
        "p_bidder": "ટેન્ડર ભરનારનું નામ", "p_work": "કામનું નામ", "p_no": "ટેન્ડર નંબર",
        "letterhead": "(ટેન્ડર ભરનારના લેટરહેડ પર)",
        "stamp": "(રાજ્યમાં લાગુ પડતી કિંમતના નોન-જ્યુડિશિયલ સ્ટેમ્પ પેપર પર, નોટરી સમક્ષ સોગંદ લઈને)",
        "validity_days": "ટેન્ડરમાં જણાવ્યા મુજબ {since}{bid_validity_days} દિવસ", "validity_ask": "{bid_validity_days} દિવસ",
        "validity_months": "ટેન્ડરમાં જણાવેલી મુદત ({since}{months})", "validity_none": "ટેન્ડર દસ્તાવેજોમાં નક્કી કરેલી મુદત",
        "cl_title": "ટેન્ડર રજૂઆત પત્ર", "cl_subject": "“{tender_title}” કામ માટે ટેન્ડર રજૂ કરવા બાબત.",
        "cl_read": "ઉપરોક્ત કામના ટેન્ડર દસ્તાવેજો અમે વાંચ્યા છે અને તે મુજબ અમારું ટેન્ડર રજૂ કરીએ છીએ.",
        "cl_read_covers": "ઉપરોક્ત કામના ટેન્ડર દસ્તાવેજો અમે વાંચ્યા છે અને તે મુજબ અમારું ટેન્ડર {covers} કવરમાં રજૂ કરીએ છીએ.",
        "cl_corrigenda": "આ ટેન્ડર માટે બહાર પાડેલા નીચેના શુદ્ધિપત્રકો / પરિશિષ્ટો અમે ધ્યાનમાં લીધા છે અને અમારું ટેન્ડર તેના આધારે છે: {names}.",
        "cl_validity": "અમારા ટેન્ડરની માન્યતાની મુદત: {validity}.",
        "cl_true": "સામેલ કાગળો યાદીમાં દર્શાવ્યા છે. આ ટેન્ડરમાં આપેલાં નિવેદનો અને નકલો સાચાં છે અને અસલ દસ્તાવેજો પરથી ચકાસી શકાય છે.",
        "cl_clarify": "આ ટેન્ડર બાબતે નીચે સહી કરનાર પાસેથી સ્પષ્ટતા મેળવવા અમે આપને અધિકૃત કરીએ છીએ.",
        "emd_paid": "અર્નેસ્ટ મની ડિપોઝીટ (EMD) રૂ. {emd_amount}, સાધન / વ્યવહાર નંબર {emd_ref}, તારીખ {emd_date}, {emd_bank} દ્વારા ભરેલ છે.",
        "emd_part": "અર્નેસ્ટ મની ડિપોઝીટ (EMD) રૂ. {amount} {mode} નંબર {ref}{when}{bank} દ્વારા ભરેલ છે.", "emd_when": ", તારીખ {date}", "emd_of": ", {bank}",
        "online": "ઓનલાઈન ટ્રાન્સફર", "dd": "ડિમાન્ડ ડ્રાફ્ટ", "bg": "બેંક ગેરંટી", "fdr": "ફિક્સ ડિપોઝીટ રસીદ (FDR)",
        "emd_exempt": "અમે અર્નેસ્ટ મની ડિપોઝીટ (EMD) માંથી મુક્તિનો દાવો કરીએ છીએ.",
        "emd_mse": "સૂક્ષ્મ / લઘુ ઉદ્યોગ તરીકે અમે અર્નેસ્ટ મની ડિપોઝીટ (EMD) માંથી મુક્તિનો દાવો કરીએ છીએ. અમારો વિનંતી પત્ર અને ઉદ્યમ પ્રમાણપત્ર સામેલ છે.",
        "emd_startup": "માન્ય સ્ટાર્ટઅપ તરીકે અમે અર્નેસ્ટ મની ડિપોઝીટ (EMD) માંથી મુક્તિનો દાવો કરીએ છીએ. અમારો વિનંતી પત્ર અને DPIIT પ્રમાણપત્ર સામેલ છે.",
        "nb_title": "બ્લેકલિસ્ટ ન હોવાનું જાહેરનામું", "nb_title_stamp": "બ્લેકલિસ્ટ ન હોવાનું સોગંદનામું",
        "nb_who": "હું, {signatory_name}, પિતા / પતિનું નામ {signatory_father}, ઉંમર {signatory_age} વર્ષ, રહેવાસી {signatory_address}, સત્ય પ્રતિજ્ઞા પર નીચે મુજબ જાહેર કરું છું:",
        "nb_1": "હું મેસર્સ {company_name} (“ટેન્ડર ભરનાર”) વતી અધિકૃત સહી કરનાર છું અને તેમના વતી આ નિવેદન કરવા સક્ષમ છું.",
        "nb_2": "ટેન્ડર નંબર {tender_ref} માટે ટેન્ડર રજૂ કરવાની તારીખ સુધી ટેન્ડર ભરનારને કેન્દ્ર કે રાજ્ય સરકારના કોઈ વિભાગ, જાહેર સાહસ, સ્વાયત્ત સંસ્થા કે સ્થાનિક સંસ્થાએ પ્રતિબંધિત (debarred), બ્લેકલિસ્ટ (blacklisted) કે સસ્પેન્ડ કરેલ નથી.",
        "nb_2_years": "છેલ્લાં {years} વર્ષમાં ટેન્ડર ભરનારને કેન્દ્ર કે રાજ્ય સરકારના કોઈ વિભાગ, જાહેર સાહસ, સ્વાયત્ત સંસ્થા કે સ્થાનિક સંસ્થાએ પ્રતિબંધિત (debarred), બ્લેકલિસ્ટ (blacklisted) કે સસ્પેન્ડ કરેલ નથી, અને ટેન્ડર નંબર {tender_ref} માટે ટેન્ડર રજૂ કરવાની તારીખે આવો કોઈ હુકમ અમલમાં નથી.",
        "nb_3": "આ નિવેદન ખોટું જણાય તો ટેન્ડર મંગાવનાર સત્તાધિકારી ટેન્ડર નામંજૂર કરી શકે છે અને ટેન્ડર દસ્તાવેજો મુજબ પગલાં લઈ શકે છે.",
        "deponent": "સોગંદ લેનાર", "verification": "ખરાઈ",
        "verified": "{place} ખાતે તારીખ {line} ના રોજ ખરાઈ કરું છું કે ઉપરના ફકરા 1 થી 3 ની વિગતો મારી જાણ અને માન્યતા મુજબ સાચી છે અને કોઈ મહત્વની હકીકત છુપાવી નથી.",
        "notary": "(નોટરીની ખરાઈ, સિક્કો અને રજિસ્ટર નંબર માટે જગ્યા)",
        "nr_title": "જાહેરનામું: વિભાગમાં નજીકના સંબંધી નથી", "nr_subject": "“{tender_title}” કામ માટે નજીકના સંબંધી બાબત જાહેરનામું.",
        "nr_1": "હું, {signatory_name}, મેસર્સ {company_name} (“ટેન્ડર ભરનાર”) વતી અધિકૃત સહી કરનાર છું.",
        "nr_2": "ટેન્ડર ભરનારના માલિક, કોઈ ભાગીદાર કે કોઈ ડિરેક્ટરના કોઈ નજીકના સંબંધી આ ટેન્ડર મંગાવનાર કચેરીમાં, ટેન્ડરની નજીકના સંબંધી અંગેની શરતમાં જણાવેલા કોઈ હોદ્દા પર કામ કરતા નથી.",
        "nr_3": "કામ પૂર્ણ થતાં પહેલાં આમાં ફેરફાર થાય તો અમે ટેન્ડર મંગાવનાર સત્તાધિકારીને તરત જાણ કરીશું.",
        "nd_title": "ટેન્ડરની શરતો સ્વીકારવાનું જાહેરનામું", "nd_subject": "“{tender_title}” કામ માટે ટેન્ડરની શરતો કોઈ ફેરફાર વિના સ્વીકારવા બાબત.",
        "nd_1": "કરારની શરતો, સ્પષ્ટીકરણો (specifications), નકશા અને આ ટેન્ડર માટે બહાર પાડેલું દરેક શુદ્ધિપત્રક / પરિશિષ્ટ અમે વાંચ્યું અને સમજ્યું છે અને અમને તે માન્ય છે.",
        "nd_2": "અમારા ટેન્ડરમાં કોઈ ફેરફાર (deviation) કે કોઈ શરત નથી. અમારા કાગળોમાં આવો ફેરફાર જણાય તો તે પાછો ખેંચેલો ગણવો.",
    },
}
# From when the tender counts the validity (validity._SINCE), and the word for months.
SINCE = {
    "hi": {"the last date of submission of bids": "निविदा जमा करने की अंतिम तिथि से ", "the date of opening of price bids": "वित्तीय निविदा खुलने की तिथि से ",
           "the date of opening of technical bids": "तकनीकी निविदा खुलने की तिथि से ", "the date of opening of bids": "निविदा खुलने की तिथि से ",
           "the date of submission of the bid": "निविदा प्रस्तुत करने की तिथि से ", "the date of the tender notice": "निविदा सूचना की तिथि से "},
    "mr": {"the last date of submission of bids": "निविदा सादर करण्याच्या अंतिम दिनांकापासून ", "the date of opening of price bids": "आर्थिक निविदा उघडण्याच्या दिनांकापासून ",
           "the date of opening of technical bids": "तांत्रिक निविदा उघडण्याच्या दिनांकापासून ", "the date of opening of bids": "निविदा उघडण्याच्या दिनांकापासून ",
           "the date of submission of the bid": "निविदा सादर केल्याच्या दिनांकापासून ", "the date of the tender notice": "निविदा सूचनेच्या दिनांकापासून "},
    "gu": {"the last date of submission of bids": "ટેન્ડર રજૂ કરવાની છેલ્લી તારીખથી ", "the date of opening of price bids": "પ્રાઈસ બિડ ખોલવાની તારીખથી ",
           "the date of opening of technical bids": "ટેકનિકલ બિડ ખોલવાની તારીખથી ", "the date of opening of bids": "ટેન્ડર ખોલવાની તારીખથી ",
           "the date of submission of the bid": "ટેન્ડર રજૂ કર્યાની તારીખથી ", "the date of the tender notice": "ટેન્ડર નોટિસની તારીખથી "},
}
MONTHS = {"hi": "माह", "mr": "महिने", "gu": "માસ"}
_SLOT = re.compile(r"\{(\w+)\}")


class _Letter:
    def __init__(self, f: Filler, c: FormContext, language: str):
        self.f, self.c, self.text, self.language = f, c, TEXT[language], language

    def say(self, key: str, **given) -> list[dict]:
        """The runs of one text: {slot} is a given value, else a field of the bid file."""
        out: list[dict] = []
        for i, part in enumerate(_SLOT.split(self.text[key])):
            if not part:
                continue
            out += [run(part)] if i % 2 == 0 else [run(LINE)] if part == "line" else runs_of(given[part]) if part in given else [self.f.get(part)]
        return out

    def title(self, key: str, stamp: bool | None = False) -> list[dict]:
        out = [heading(self.text[key], 1, "c")]
        return out if stamp is None else [*out, para(run(self.text["stamp" if stamp else "letterhead"], i=True), align="c")]

    def head(self, subject: str) -> list[dict]:
        return [para(self.text["to"]), para([self.f.get("authority", multiline=True)]),
                para([run(self.text["subject"], b=True), *self.say(subject)]), para([run(self.text["reference"], b=True), *self.say("ref")])]

    def points(self, points: list[list[dict]]) -> list[dict]:
        return [para([run(f"{i}.  "), *p], align="j") for i, p in enumerate(points, 1)]

    def sign(self) -> list[dict]:
        left = [self.say("place"), self.say("date"), [run(self.text["seal"])], [], []]
        right = [[{**r, "b": True} for r in self.say("for")], [run("\n\n" + LINE)], [run(self.text["signature"])],
                 self.say("name"), self.say("designation")]
        return [para(""), signature([[a, b] for a, b in zip(left, right)], [46, 54])]

    def validity(self) -> list[dict]:
        v = self.c.validity or {}
        since = SINCE[self.language].get(v.get("since"), "")
        if days := self.f.value("bid_validity_days"):
            return self.say("validity_days", since=since) if str(v.get("days")) == days else self.say("validity_ask")
        if v.get("months") and not v.get("conflict"):
            return self.say("validity_months", since=since, months=re.sub(r"\s*months?", " " + MONTHS[self.language], str(v["months"]), flags=re.I))
        return self.say("validity_none")

    def emd(self) -> list[list[dict]]:
        c = self.c
        if c.emd_claim:
            return [self.say(f"emd_{c.emd_claim}")]
        if c.emd_parts:
            return [self.say("emd_part", amount=group(p["amount"]), mode=self.text[p["mode"]], ref=p["ref"], when=self.say("emd_when", date=p["date"]) if p["date"] else "",
                             bank=self.say("emd_of", bank=p["bank"]) if p["bank"] else "") for p in c.emd_parts]
        return [self.say("emd_paid")] if self.f.value("emd_amount") else []


def cover_letter(x: _Letter) -> list[dict]:
    c = x.c
    points = [x.say("cl_read_covers", covers=str(c.covers)) if c.covers > 1 else x.say("cl_read")]
    if c.corrigenda:
        points.append(x.say("cl_corrigenda", names="; ".join(c.corrigenda)))
    points += [x.say("cl_validity", validity=x.validity()), *x.emd(), x.say("cl_true"), x.say("cl_clarify")]
    return [*x.title("cl_title", None), para(x.say("date"), align="r"), *x.head("cl_subject"), para(x.text["dear"]), *x.points(points),
            para(x.text["faithfully"]), *x.sign(), para(x.say("address")), para(x.say("contact"))]


def non_blacklisting(x: _Letter) -> list[dict]:
    t, c = x.text, x.c
    who = table([[run(t["p_bidder"], b=True), [x.f.get("company_name")]], [run(t["p_work"], b=True), [x.f.get("tender_title")]],
                 [run(t["p_no"], b=True), [x.f.get("tender_ref")]]], header=False, widths=[28, 72])
    years = x.say("nb_2_years", years=str(c.debar_years)) if c.debar_years else x.say("nb_2")
    out = [*x.title("nb_title_stamp" if c.stamp_paper else "nb_title", c.stamp_paper), who, para(x.say("nb_who"), align="j"),
           *x.points([x.say("nb_1"), years, x.say("nb_3")])]
    if not c.stamp_paper:
        return [*out, *x.sign()]
    deponent = para(run(t["deponent"], b=True), align="r")
    return [*out, deponent, para(run(t["verification"], b=True)), para(x.say("verified"), align="j"), deponent, para(run(t["notary"], i=True))]


def no_relative(x: _Letter) -> list[dict]:
    return [*x.title("nr_title", x.c.stamp_paper), *x.head("nr_subject"), *x.points([x.say("nr_1"), x.say("nr_2"), x.say("nr_3")]), *x.sign()]


def no_deviation(x: _Letter) -> list[dict]:
    return [*x.title("nd_title"), *x.head("nd_subject"), *x.points([x.say("nd_1"), x.say("nd_2"), x.say("cl_validity", validity=x.validity())]), *x.sign()]


LETTERS = {"cover_letter": cover_letter, "non_blacklisting": non_blacklisting, "no_relative": no_relative, "no_deviation": no_deviation}


def build(form: str, language: str, f: Filler, c: FormContext) -> list[dict]:
    return LETTERS[form](_Letter(f, c, language))
