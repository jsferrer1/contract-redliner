"""
Generate a realistic test contract DOCX for demo purposes.

Run this script once to produce test_contract.docx in the contract-redliner/
directory. The generated contract is a vendor SaaS MSA with deliberate deviations
from the company playbook so the demo shows interesting results:

  - Confidentiality clause: ACCEPTABLE (standard language, 3-year survival)
  - Liability cap: MAJOR DEVIATION (cap at 3 months only, no carve-outs) — GATED
  - Indemnification: MAJOR DEVIATION (vendor IP indemnification excluded) — GATED
  - Limitation of damages: MINOR DEVIATION (missing data breach carve-out) — GATED
  - IP ownership: ACCEPTABLE (standard assignment with background IP license) — GATED
  - Data handling: MINOR DEVIATION (72-hour breach notification, acceptable per playbook)
  - Termination: ACCEPTABLE (30-day notice, pro-rata refund)
  - Governing law: MINOR DEVIATION (New York, not Delaware — acceptable variation)
  - Representations & warranties: MAJOR DEVIATION (as-is disclaimer present)
  - NOTE: force_majeure is intentionally MISSING from the contract

Usage:
    cd contract-redliner/
    python generate_test_contract.py
    # Produces: test_contract.docx
"""

from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH


def _heading(doc: Document, text: str, level: int = 1) -> None:
    """Add a styled heading paragraph."""
    para = doc.add_heading(text, level=level)
    para.alignment = WD_ALIGN_PARAGRAPH.LEFT


def _body(doc: Document, text: str) -> None:
    """Add a normal body paragraph."""
    para = doc.add_paragraph(text)
    para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def _section_divider(doc: Document) -> None:
    """Visual separation between sections."""
    doc.add_paragraph("")


def generate_test_contract(output_path: str = "test_contract.docx") -> Path:
    """
    Generate a realistic vendor SaaS Master Services Agreement with deliberate
    deviations from the Acme Corp playbook. The deviations are intentional and
    documented so the demo shows a realistic mix of acceptable, minor deviation,
    major deviation, and missing clause results.

    Args:
        output_path: Where to write the DOCX file (relative to CWD or absolute).

    Returns:
        Path to the created file.
    """
    doc = Document()

    # -----------------------------------------------------------------------
    # Title page
    # -----------------------------------------------------------------------
    doc.add_heading("MASTER SERVICES AGREEMENT", 0)
    _body(
        doc,
        "This Master Services Agreement (\"Agreement\") is entered into as of February 23, 2026 "
        "(\"Effective Date\") by and between Acme Corp, a Delaware corporation (\"Customer\"), "
        "and CloudSoft Solutions, Inc., a New York corporation (\"Vendor\"). "
        "This Agreement governs the provision of cloud-based software services by Vendor to Customer."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 1 — Definitions
    # -----------------------------------------------------------------------
    _heading(doc, "Section 1. Definitions", level=1)
    _body(
        doc,
        "1.1 \"Services\" means the software-as-a-service platform described in each Statement of Work "
        "executed under this Agreement. "
        "1.2 \"Confidential Information\" means any non-public information disclosed by one party to the other "
        "that is designated as confidential or that reasonably should be understood to be confidential given "
        "the nature of the information and the circumstances of disclosure. "
        "1.3 \"Fees\" means the amounts payable by Customer to Vendor as set forth in each Statement of Work. "
        "1.4 \"Statement of Work\" or \"SOW\" means a written document executed by both parties that describes "
        "specific services, deliverables, timelines, and fees."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 2 — Confidentiality (ACCEPTABLE)
    # -----------------------------------------------------------------------
    _heading(doc, "Section 2. Confidentiality", level=1)
    _body(
        doc,
        "2.1 Mutual Obligations. Each party agrees to hold the other party's Confidential Information in "
        "strict confidence using no less than the same degree of care it uses to protect its own confidential "
        "information, but in no event less than reasonable care. Neither party shall disclose the other party's "
        "Confidential Information to any third party without the prior written consent of the disclosing party, "
        "except as permitted under this Section 2."
    )
    _body(
        doc,
        "2.2 Exceptions. The obligations of confidentiality do not apply to information that: (a) is or "
        "becomes publicly available through no fault of the receiving party; (b) was rightfully known to the "
        "receiving party without restriction before disclosure; (c) is rightfully received from a third party "
        "without restriction; or (d) is required to be disclosed by applicable law or court order, provided "
        "the receiving party gives reasonable prior written notice to the disclosing party where legally "
        "permissible."
    )
    _body(
        doc,
        "2.3 Survival. The obligations in this Section 2 shall survive for three (3) years following the "
        "termination or expiration of this Agreement."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 3 — Fees and Payment (ACCEPTABLE)
    # -----------------------------------------------------------------------
    _heading(doc, "Section 3. Fees and Payment", level=1)
    _body(
        doc,
        "3.1 Payment Terms. Customer shall pay all undisputed Fees within thirty (30) days of receipt of "
        "a valid invoice from Vendor. "
        "3.2 Disputed Invoices. Customer may withhold payment on any amounts in good faith dispute upon "
        "written notice to Vendor specifying the basis for the dispute. "
        "3.3 Late Payment. Unpaid and undisputed amounts are subject to a late payment fee of 1.5% per "
        "month, or the maximum rate permitted by law, whichever is lower. "
        "3.4 Suspension. Vendor may suspend Customer's access to the Services after sixty (60) days of "
        "non-payment of undisputed amounts, with fifteen (15) days prior written notice."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 4 — Termination (ACCEPTABLE)
    # -----------------------------------------------------------------------
    _heading(doc, "Section 4. Term and Termination", level=1)
    _body(
        doc,
        "4.1 Term. This Agreement commences on the Effective Date and continues for one (1) year, "
        "automatically renewing for successive one-year terms unless either party provides written "
        "notice of non-renewal at least sixty (60) days before the end of the then-current term."
    )
    _body(
        doc,
        "4.2 Termination for Convenience. Either party may terminate this Agreement for any reason "
        "upon thirty (30) days prior written notice to the other party."
    )
    _body(
        doc,
        "4.3 Termination for Cause. Either party may terminate this Agreement immediately upon written "
        "notice if the other party materially breaches this Agreement and fails to cure such breach within "
        "thirty (30) days after receiving written notice of the breach."
    )
    _body(
        doc,
        "4.4 Effects of Termination. Upon termination, Vendor shall provide Customer with up to ninety "
        "(90) days of reasonable transition assistance at standard rates. Customer shall be entitled to "
        "a pro-rata refund of any prepaid Fees for Services not yet rendered as of the termination date. "
        "Accrued rights and liabilities are not affected by termination."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 5 — Liability Cap (MAJOR DEVIATION — GATED)
    # Deviation: cap is 3 months (not 12), and no carve-outs for gross negligence / fraud / IP
    # -----------------------------------------------------------------------
    _heading(doc, "Section 5. Limitation of Liability", level=1)
    _body(
        doc,
        "5.1 Liability Cap. NOTWITHSTANDING ANYTHING TO THE CONTRARY IN THIS AGREEMENT, IN NO EVENT "
        "SHALL VENDOR'S AGGREGATE LIABILITY TO CUSTOMER ARISING OUT OF OR RELATED TO THIS AGREEMENT "
        "EXCEED THE TOTAL FEES PAID BY CUSTOMER TO VENDOR IN THE THREE (3) MONTHS IMMEDIATELY "
        "PRECEDING THE EVENT GIVING RISE TO THE CLAIM. THIS CAP APPLIES TO ALL CLAIMS REGARDLESS "
        "OF THE FORM OF ACTION OR THE BASIS OF LIABILITY, INCLUDING BUT NOT LIMITED TO CONTRACT, "
        "TORT, NEGLIGENCE, STRICT LIABILITY, OR STATUTE."
    )
    # NOTE: The above cap is 3 months (playbook requires 12), and there are NO carve-outs
    # for gross negligence, fraud, willful misconduct, or IP indemnification.
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 6 — Limitation of Damages (MINOR DEVIATION — GATED)
    # Deviation: standard consequential damages exclusion, but missing data breach carve-out
    # -----------------------------------------------------------------------
    _heading(doc, "Section 6. Exclusion of Consequential Damages", level=1)
    _body(
        doc,
        "6.1 Exclusion. IN NO EVENT SHALL EITHER PARTY BE LIABLE TO THE OTHER FOR ANY INDIRECT, "
        "INCIDENTAL, SPECIAL, CONSEQUENTIAL, EXEMPLARY, OR PUNITIVE DAMAGES, INCLUDING LOSS OF "
        "PROFITS, LOSS OF DATA, OR BUSINESS INTERRUPTION, EVEN IF SUCH PARTY HAS BEEN ADVISED OF "
        "THE POSSIBILITY OF SUCH DAMAGES."
    )
    _body(
        doc,
        "6.2 Carve-outs. The exclusion in Section 6.1 does not apply to: (a) either party's breach "
        "of its confidentiality obligations under Section 2; (b) either party's gross negligence or "
        "willful misconduct; or (c) fraud or fraudulent misrepresentation."
    )
    # NOTE: Missing carve-out for data breach and IP indemnification
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 7 — Indemnification (MAJOR DEVIATION — GATED)
    # Deviation: Vendor IP indemnification is limited only to "direct claims" and
    # excludes SaaS components — major deviation per playbook red flags
    # -----------------------------------------------------------------------
    _heading(doc, "Section 7. Indemnification", level=1)
    _body(
        doc,
        "7.1 Vendor Indemnification. Vendor shall indemnify, defend, and hold harmless Customer "
        "and its officers, directors, and employees from and against third-party claims arising "
        "from Vendor's gross negligence or willful misconduct under this Agreement. "
        "Vendor's indemnification obligations under this Section 7.1 are limited to claims "
        "arising from the use of Vendor's proprietary desktop software components and expressly "
        "exclude any claims arising from or related to the cloud-hosted or SaaS components of "
        "the Services."
    )
    _body(
        doc,
        "7.2 Customer Indemnification. Customer shall indemnify, defend, and hold harmless Vendor "
        "and its officers, directors, and employees from and against third-party claims arising "
        "from Customer's material breach of this Agreement or Customer's gross negligence."
    )
    _body(
        doc,
        "7.3 Indemnification Process. The indemnified party shall: (a) promptly notify the "
        "indemnifying party in writing of any claim; (b) grant the indemnifying party sole control "
        "of the defense and settlement; and (c) provide reasonable cooperation and assistance."
    )
    # NOTE: No IP infringement indemnification. Vendor explicitly excludes SaaS components.
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 8 — IP Ownership (ACCEPTABLE — also GATED)
    # -----------------------------------------------------------------------
    _heading(doc, "Section 8. Intellectual Property", level=1)
    _body(
        doc,
        "8.1 Customer Data. Customer retains all right, title, and interest in and to all data, "
        "content, and materials provided by Customer to Vendor (\"Customer Data\"). "
        "Vendor shall not use Customer Data for any purpose other than providing the Services."
    )
    _body(
        doc,
        "8.2 Work Product. All deliverables, inventions, and developments created specifically "
        "and exclusively for Customer under a Statement of Work are hereby assigned to and shall "
        "be owned by Customer upon creation. Vendor retains ownership of its pre-existing intellectual "
        "property, general tools, and platform technology (\"Background IP\")."
    )
    _body(
        doc,
        "8.3 License to Background IP. Vendor grants Customer a perpetual, non-exclusive, "
        "royalty-free license to use Vendor's Background IP solely to the extent necessary to "
        "use and benefit from the deliverables."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 9 — Data Handling (MINOR DEVIATION)
    # Deviation: 72-hour breach notification (acceptable variation per playbook)
    # -----------------------------------------------------------------------
    _heading(doc, "Section 9. Data Handling and Security", level=1)
    _body(
        doc,
        "9.1 Processing Instructions. Vendor shall process Customer Data only in accordance "
        "with Customer's documented instructions and the terms of this Agreement."
    )
    _body(
        doc,
        "9.2 Security. Vendor shall implement and maintain reasonable technical and organizational "
        "security measures appropriate to the risk of processing Customer Data, including "
        "encryption at rest and in transit."
    )
    _body(
        doc,
        "9.3 Breach Notification. Vendor shall notify Customer of any confirmed security breach "
        "affecting Customer Data within seventy-two (72) hours of Vendor's discovery of such breach. "
        "Notification shall include the nature of the breach, data affected, and remediation steps taken."
    )
    _body(
        doc,
        "9.4 Data Deletion. Upon termination of this Agreement, Vendor shall delete all Customer Data "
        "within forty-five (45) days of the termination date, upon Customer's written request."
    )
    _body(
        doc,
        "9.5 Sub-processors. Vendor may engage sub-processors to assist in providing the Services. "
        "Customer consents to the current list of sub-processors described in Exhibit A. Vendor shall "
        "provide thirty (30) days written notice before engaging any new sub-processor and Customer "
        "may object in writing within fifteen (15) days."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 10 — Representations and Warranties (MAJOR DEVIATION)
    # Deviation: Vendor disclaims all warranties including fitness for purpose.
    # -----------------------------------------------------------------------
    _heading(doc, "Section 10. Representations and Warranties", level=1)
    _body(
        doc,
        "10.1 Mutual Representations. Each party represents and warrants that: (a) it has full "
        "authority to enter into and perform this Agreement; and (b) its execution and performance "
        "of this Agreement does not conflict with any other agreement to which it is a party."
    )
    _body(
        doc,
        "10.2 DISCLAIMER OF WARRANTIES. EXCEPT AS EXPRESSLY SET FORTH IN SECTION 10.1, VENDOR "
        "PROVIDES THE SERVICES 'AS IS' AND 'AS AVAILABLE' WITHOUT WARRANTY OF ANY KIND, EXPRESS "
        "OR IMPLIED. VENDOR EXPRESSLY DISCLAIMS ALL IMPLIED WARRANTIES, INCLUDING WITHOUT LIMITATION "
        "ANY IMPLIED WARRANTY OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, TITLE, AND "
        "NON-INFRINGEMENT. VENDOR DOES NOT WARRANT THAT THE SERVICES WILL MEET CUSTOMER'S "
        "REQUIREMENTS OR THAT THE SERVICES WILL BE UNINTERRUPTED OR ERROR-FREE."
    )
    # NOTE: This is a major deviation — complete as-is disclaimer, no conformance warranty,
    # no professional services warranty, no IP non-infringement representation.
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 11 — Governing Law (MINOR DEVIATION — acceptable variation)
    # Deviation: New York law (not Delaware) — playbook lists NY as acceptable
    # -----------------------------------------------------------------------
    _heading(doc, "Section 11. Governing Law and Dispute Resolution", level=1)
    _body(
        doc,
        "11.1 Governing Law. This Agreement shall be governed by and construed in accordance with "
        "the laws of the State of New York, without regard to its conflict of law principles."
    )
    _body(
        doc,
        "11.2 Jurisdiction. Any dispute arising out of or relating to this Agreement shall be "
        "subject to the exclusive jurisdiction of the state and federal courts located in "
        "New York County, New York. Both parties consent to personal jurisdiction in such courts."
    )
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Section 12 — General Provisions
    # -----------------------------------------------------------------------
    _heading(doc, "Section 12. General Provisions", level=1)
    _body(
        doc,
        "12.1 Entire Agreement. This Agreement, together with all Statements of Work, constitutes "
        "the entire agreement between the parties with respect to its subject matter and supersedes "
        "all prior and contemporaneous agreements, understandings, and representations."
    )
    _body(
        doc,
        "12.2 Amendment. No amendment to this Agreement is effective unless in writing and signed "
        "by authorized representatives of both parties."
    )
    _body(
        doc,
        "12.3 Assignment. Neither party may assign this Agreement without the prior written consent "
        "of the other party, except that either party may assign this Agreement in connection with "
        "a merger, acquisition, or sale of all or substantially all of its assets, provided the "
        "assignee assumes all obligations under this Agreement."
    )
    _body(
        doc,
        "12.4 Notices. All notices under this Agreement must be in writing and delivered by "
        "certified mail, overnight courier, or email with read-receipt confirmation to the addresses "
        "specified in the applicable Statement of Work."
    )
    _body(
        doc,
        "12.5 Severability. If any provision of this Agreement is held to be invalid or unenforceable, "
        "the remaining provisions continue in full force and effect."
    )
    _body(
        doc,
        "12.6 Waiver. No waiver of any breach of this Agreement constitutes a waiver of any prior, "
        "concurrent, or subsequent breach."
    )
    # NOTE: No force_majeure clause anywhere in this document — intentionally missing.
    _section_divider(doc)

    # -----------------------------------------------------------------------
    # Signature block
    # -----------------------------------------------------------------------
    _heading(doc, "Signature Page", level=1)
    _body(
        doc,
        "IN WITNESS WHEREOF, the parties have executed this Master Services Agreement as of the "
        "Effective Date."
    )
    doc.add_paragraph("")
    _body(doc, "ACME CORP                                    CLOUDSOFT SOLUTIONS, INC.")
    _body(doc, "By: ___________________________              By: ___________________________")
    _body(doc, "Name: _________________________              Name: _________________________")
    _body(doc, "Title: ________________________              Title: ________________________")
    _body(doc, "Date: _________________________              Date: _________________________")

    # -----------------------------------------------------------------------
    # Save
    # -----------------------------------------------------------------------
    output = Path(output_path)
    doc.save(output)
    print(f"Test contract written to: {output.resolve()}")
    print()
    print("Expected demo results:")
    print("  🟢 ACCEPTABLE:        Section 2 (confidentiality), Section 3 (payment),")
    print("                        Section 4 (termination), Section 8 (IP ownership)")
    print("  🟡 MINOR DEVIATION:   Section 6 (limitation of damages — missing data breach carve-out),")
    print("                        Section 9 (data handling — 72-hour breach notification),")
    print("                        Section 11 (governing law — New York, not Delaware)")
    print("  🔴 MAJOR DEVIATION:   Section 5 (liability cap — 3 months, no carve-outs),")
    print("                        Section 7 (indemnification — no IP coverage, excludes SaaS),")
    print("                        Section 10 (warranties — full as-is disclaimer)")
    print("  ⬛ MISSING:           force_majeure (not present anywhere in the contract)")
    print()
    print("  🔒 GATED (requires human approval):")
    print("     Section 5 (liability_cap), Section 6 (limitation_of_damages),")
    print("     Section 7 (indemnification), Section 8 (ip_ownership)")
    return output


if __name__ == "__main__":
    generate_test_contract()
