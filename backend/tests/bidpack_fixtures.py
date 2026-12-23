"""A made-up but realistic works tender (3 covers, prescribed forms, contents page, running header) as a PDF."""
from __future__ import annotations

import io

import pymupdf

_CSS = ("body{font-family:serif;font-size:10.5pt} h2{font-size:12pt;text-align:center;margin:0 0 6pt 0} p{margin:0 0 5pt 0}"
        "table{border-collapse:collapse;width:100%} td{border:0.7px solid #000;padding:3pt}")
TENDER_NO = "PWD/NGP/2026-27/118"
WORK = "Widening and strengthening of Katol to Savner road, km 12/000 to 24/500"

PAGES = [
    """<h2>PUBLIC WORKS DEPARTMENT, NAGPUR<br/>NOTICE INVITING TENDER</h2>
<p>NIT No.: PWD/NGP/2026-27/118 dated 02-12-2026</p>
<p>Name of Work: Widening and strengthening of Katol to Savner road, km 12/000 to 24/500</p>
<p>Estimated cost: Rs. 12,40,00,000/-. Percentage rate tender. Rates are inclusive of all taxes except GST. GST will be paid extra at 18%.</p>
<p>Contents</p><p>Annexure-I Tender Acceptance Letter ........ 4</p><p>Annexure-II Financial Turnover ........ 5</p>
<p>Annexure-III Details of similar works ........ 6</p><p>Annexure-IV Affidavit ........ 7</p>""",
    """<p>1. The tender is invited in three covers. Cover-1: Tender fee and EMD. Cover-2: Technical bid with all
annexures, certificates and undertakings. Cover-3: Financial bid (BOQ in .xls).</p>
<p>2. EMD of Rs. 12,40,000/- shall be deposited in the form of DD, FDR or Bank Guarantee in favour of the Executive Engineer, PWD Division No. 2, Nagpur.
The EMD shall remain valid for a period of 45 days beyond the bid validity period.</p>
<p>3. The bid shall remain valid for 120 days from the date of opening.</p>
<p>4. The bidder shall submit copy of PAN card, GST registration certificate and EPF registration.</p>
<p>5. The average annual turnover during the last three financial years shall not be less than Rs. 6.20 Crore. The turnover shall be certified by a Chartered Accountant with UDIN as per Annexure-II.</p>
<p>6. The bidder shall have completed similar works in the last seven years, details as per
Annexure-III of this document.</p>
<p>7. The bidder shall submit an affidavit on stamp paper that the firm is not blacklisted, as per format given in Annexure-IV.</p>
<p>8. The bidder shall submit a power of attorney in favour of the person signing the tender.</p>""",
    """<p>9. The bidder shall submit the list of works in hand and existing commitments. Bid capacity = 2 x A x N - B.</p>
<p>10. Size of each file shall not exceed 5 MB. Files shall be in PDF format only.</p>
<p>11. If the quoted amount is more than 15% below the estimated cost, the contractor shall deposit additional performance security equal to the difference between 85% of the estimated cost and the quoted amount.</p>
<p>12. Integrity Pact shall be signed and uploaded by the bidder.</p>
<p>13. The contractor shall submit the methodology and work programme with the technical bid.</p>""",
    """<h2>ANNEXURE-I<br/>TENDER ACCEPTANCE LETTER</h2><p>(To be given on Company Letter Head)</p>
<p style="text-align:right">Date: ______________</p><p>To,</p><p>The Executive Engineer, PWD Division No. 2, Nagpur</p>
<p>Sub: Acceptance of Terms &amp; Conditions of Tender.</p><p>Tender Reference No: ________________________</p>
<p>Name of Tender / Work: ______________________________________</p>
<p>Dear Sir,</p><p>1. I/We have downloaded / obtained the tender document(s) for the above mentioned 'Tender/Work' from the web site(s) namely: ______________________ as per your advertisement, given in the above mentioned website(s).</p>
<p>2. I/We hereby certify that I/we have read the entire terms and conditions of the tender documents (including all documents like annexure(s), schedule(s), etc.), which form part of the contract agreement and I/we shall abide hereby by the terms / conditions / clauses contained therein.</p>
<p>3. The corrigendum(s) issued from time to time by your department have also been taken into consideration, while submitting this acceptance letter.</p>
<p style="text-align:right">Yours Faithfully,</p><p style="text-align:right">(Signature of the Bidder, with Official Seal)</p>""",
    """<h2>ANNEXURE-II<br/>FINANCIAL TURNOVER</h2><p>Name of the Bidder: ______________________</p><p>PAN No.: ______________ GSTIN: ______________</p>
<table><tr><td>S. No.</td><td>Financial Year</td><td>Annual Turnover (Rs. in Lakh)</td><td>Remarks</td></tr>
<tr><td>1</td><td>2025-26</td><td></td><td></td></tr><tr><td>2</td><td>2024-25</td><td></td><td></td></tr><tr><td>3</td><td>2023-24</td><td></td><td></td></tr></table>
<p>Certified that the above figures are correct as per the audited books of accounts.</p>
<p>Signature of Chartered Accountant with seal</p><p>Membership No.: ____________ UDIN: ____________</p>""",
    """<h2>ANNEXURE-III<br/>DETAILS OF SIMILAR WORKS COMPLETED DURING LAST SEVEN YEARS</h2><p>Name of the Bidder: ______________________</p>
<table><tr><td>S. No.</td><td>Name of Work</td><td>Client</td><td>Work Order No.</td><td>Value of Work (Rs. in Lakh)</td><td>Date of Completion</td></tr>
<tr><td>1</td><td></td><td></td><td></td><td></td><td></td></tr><tr><td>2</td><td></td><td></td><td></td><td></td><td></td></tr></table>
<p>Signature of the Bidder with seal</p>""",
    """<h2>ANNEXURE-IV<br/>AFFIDAVIT</h2><p>(On Non-Judicial Stamp Paper of Rs. 100/- duly notarised)</p>
<p>I, ______________________ S/o ______________________ aged ______ years, resident of ______________________, authorised signatory of M/s ______________________ do hereby solemnly affirm that the firm has not been blacklisted or debarred by any Government department.</p>
<p>Place: ____________</p><p>Date: ____________</p><p style="text-align:right">DEPONENT</p>""",
    """<h2>ANNEXURE-V<br/>FORM OF PERFORMANCE BANK GUARANTEE</h2><p>In consideration of the President of India having agreed to accept the performance security of Rs. ____________
from M/s ____________ for the due fulfilment of the contract, we ____________ Bank hereby undertake to pay the amount on demand.</p>
<p>Signature and seal of the Bank</p>""",
]

# Text of a scanned Hindi form as the page reader stores it (one string per page).
HINDI_PAGES = [
    "कार्यपालन यंत्री, लोक निर्माण विभाग\nनिविदा सूचना क्रमांक 45/2026\nनिविदाकार प्रपत्र - 6 के अनुसार घोषणा पत्र देगा।",
    "प्रपत्र - 6\nघोषणा पत्र\nनिविदाकार का नाम: ____________________\nमैं / हम एतद् द्वारा प्रमाणित करते हैं कि फर्म का पंजीयन वैध है।\n"
    "स्थान: ____________\nहस्ताक्षर ____________\n",
    "परिशिष्ट - ब\nकार्य अनुभव का विवरण\nनिविदाकार का नाम: ____________________\nहम प्रमाणित करते हैं कि विवरण सत्य है।\nहस्ताक्षर ____________\n",
]


def tender_pdf(pages: list[str] | None = None) -> bytes:
    pages = pages or PAGES
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    a4 = pymupdf.paper_rect("a4")
    for body in pages:
        story = pymupdf.Story(f"<html><head><style>{_CSS}</style></head><body>{body}</body></html>")
        dev = writer.begin_page(a4)
        story.place(a4 + (60, 70, -60, -60))
        story.draw(dev)
        writer.end_page()
    writer.close()
    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    for i, page in enumerate(doc, 1):
        page.insert_text((60, 40), f"PWD Division No. 2, Nagpur    {TENDER_NO}", fontsize=8)
        page.insert_text((270, 815), f"Page {i} of {len(doc)}", fontsize=8)
    return doc.tobytes()


def page_texts(pdf: bytes) -> list[str]:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return [p.get_text("text") for p in doc]
