"""Fictional CDMS SAE Report PDF generator for zero-PHI end-to-end Test Mode."""

from __future__ import annotations

from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


SAMPLE_PDF_FILENAME = "SAMPLE_CDMS_PMS_SAE_Report_v0.1.pdf"


def generate_sample_sae_pdf() -> bytes:
    """Generate a realistic fictional post-marketing surveillance (PMS) CDMS SAE Report PDF.

    Contains NO real patient data. Intentionally omits a few non-critical fields
    (e.g., exact date of birth, event resolution end date, rechallenge info) so
    that MRRDrafter's missing-field detection and null-integrity safeguards are demonstrated.
    """
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="Fictional CDMS SAE Report (Test Mode)",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TitleCustom",
        parent=styles["Heading1"],
        fontSize=14,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "H2Custom",
        parent=styles["Heading2"],
        fontSize=11,
        textColor=colors.HexColor("#1E3A8A"),
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "BodyCustom",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
    )

    def make_table(data: list[list[str]], col_widths: list[float]) -> Table:
        tbl = Table(data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return tbl

    story = [
        Paragraph("CDMS SERIOUS ADVERSE EVENT (SAE) REPORT — FICTIONAL TEST SAMPLE", title_style),
        Paragraph(
            "Report Source: Post-Marketing Surveillance (PMS) Observational Registry | "
            "Report Version: Initial + Follow-up 1 | Data Lock: 2026-12-09",
            body_style,
        ),
        Spacer(1, 6),
        Paragraph("1. Administrative & Study / Surveillance Information", h2_style),
        make_table(
            [
                ["Field", "Value", "Field", "Value"],
                ["Sponsor Case ID", "KR-DEMO-PMS-2026-0042", "Report Type", "Report from Study (PMS/NIS)"],
                ["Study Protocol No.", "PMS-ONCO-2025-KR01", "Study Name", "Korean Post-Marketing Surveillance of Pembrolizumab in NSCLC"],
                ["Site ID", "SITE-KR-07", "Subject ID", "SUBJ-07-108"],
                ["Initial Receipt Date", "2026-12-06", "Most Recent Info Date", "2026-12-09"],
                ["Reporter Name", "Dr. Jihoon Park", "Qualification", "Physician (Medical Oncologist)"],
                ["Institution", "Hankuk University Medical Center", "Country", "KR"],
            ],
            [38 * mm, 51 * mm, 38 * mm, 51 * mm],
        ),
        Paragraph("2. Patient Characteristics & Relevant Medical History", h2_style),
        make_table(
            [
                ["Subject ID / Initials", "Age", "Date of Birth", "Sex", "Weight (kg)", "Height (cm)"],
                ["SUBJ-07-108 (J.K.)", "64 years", "Not Reported", "Male", "66.5", "170.0"],
            ],
            [36 * mm, 24 * mm, 32 * mm, 24 * mm, 31 * mm, 31 * mm],
        ),
        Spacer(1, 5),
        make_table(
            [
                ["Medical History Condition", "Start Date", "End Date", "Ongoing", "Notes"],
                ["Non-small cell lung cancer (Stage IV)", "2026-08", "Not Reported", "Yes", "Primary indication"],
                ["Essential hypertension", "2018", "Not Reported", "Yes", "Controlled with amlodipine"],
                ["Type 2 diabetes mellitus", "2020", "Not Reported", "Yes", "Controlled with metformin"],
            ],
            [56 * mm, 24 * mm, 28 * mm, 20 * mm, 50 * mm],
        ),
        Paragraph("3. Suspect & Concomitant Medications", h2_style),
        make_table(
            [
                ["Role", "Product / Substance", "Dose & Regimen", "Route", "Start - End Date", "Indication", "Action Taken"],
                [
                    "Suspect",
                    "Keytruda (Pembrolizumab)",
                    "200 mg Q3W",
                    "Intravenous",
                    "2026-11-10 to 2026-12-01",
                    "NSCLC",
                    "Drug withdrawn",
                ],
                [
                    "Concomitant",
                    "Amlodipine besylate",
                    "5 mg QD",
                    "Oral",
                    "2018-03 to Ongoing",
                    "Hypertension",
                    "Dose not changed",
                ],
                [
                    "Concomitant",
                    "Metformin HCl",
                    "500 mg BID",
                    "Oral",
                    "2020-05 to Ongoing",
                    "Type 2 DM",
                    "Dose not changed",
                ],
            ],
            [22 * mm, 34 * mm, 24 * mm, 20 * mm, 30 * mm, 22 * mm, 26 * mm],
        ),
        Paragraph("4. Serious Adverse Event Details", h2_style),
        make_table(
            [
                ["Verbatim Term", "Onset Date", "Resolution Date", "Outcome", "Severity", "Seriousness Criteria"],
                [
                    "Immune-mediated hepatitis (Grade 3 ALT/AST elevation)",
                    "2026-12-04",
                    "Not Reported (Ongoing)",
                    "Recovering / Resolving",
                    "CTCAE Grade 3",
                    "Hospitalization; Other Medically Important Condition",
                ],
            ],
            [44 * mm, 22 * mm, 28 * mm, 26 * mm, 22 * mm, 36 * mm],
        ),
        Paragraph("5. Relevant Laboratory & Diagnostic Results", h2_style),
        make_table(
            [
                ["Date", "Test Name", "Result", "Unit", "Normal Range", "Comment"],
                ["2026-11-09", "Alanine aminotransferase (ALT)", "26", "U/L", "0 - 40", "Baseline before cycle 1"],
                ["2026-12-04", "Alanine aminotransferase (ALT)", "368", "U/L", "0 - 40", "Peak at admission (>9x ULN)"],
                ["2026-12-04", "Aspartate aminotransferase (AST)", "294", "U/L", "0 - 40", "Elevated (>7x ULN)"],
                ["2026-12-04", "Total Bilirubin", "1.9", "mg/dL", "0.2 - 1.2", "Mildly elevated"],
                ["2026-12-08", "Alanine aminotransferase (ALT)", "145", "U/L", "0 - 40", "Decreasing after IV methylprednisolone"],
                ["2026-12-05", "Viral Hepatitis Panel (HBsAg, Anti-HCV)", "Negative", "N/A", "Negative", "Viral etiology ruled out"],
            ],
            [22 * mm, 46 * mm, 20 * mm, 16 * mm, 24 * mm, 50 * mm],
        ),
        Paragraph("6. Clinical Course & Investigator Assessment", h2_style),
        Paragraph(
            "A 64-year-old male patient (SUBJ-07-108) with stage IV non-small cell lung cancer initiated "
            "pembrolizumab 200 mg IV every 3 weeks on 2026-11-10 in a Korean post-marketing surveillance registry. "
            "Baseline liver function tests on 2026-11-09 were within normal limits (ALT 26 U/L). Three days after "
            "the second infusion (2026-12-01), on 2026-12-04, the patient presented with fatigue and dark urine. "
            "Laboratory evaluation revealed Grade 3 transaminase elevation (ALT 368 U/L, AST 294 U/L, total bilirubin "
            "1.9 mg/dL). The patient was hospitalized on 2026-12-04 for inpatient workup and management. Viral hepatitis "
            "serology (HBsAg, Anti-HCV) was negative, and abdominal ultrasound showed no biliary obstruction or new "
            "hepatic metastasis. Pembrolizumab was permanently discontinued, and intravenous methylprednisolone "
            "1 mg/kg/day was initiated on 2026-12-05. By 2026-12-08, ALT improved to 145 U/L and symptoms were "
            "resolving, though the event had not completely resolved at the time of follow-up. "
            "Investigator Causality: Probable (WHO-UMC) / Related. Rechallenge was not performed.",
            body_style,
        ),
    ]

    doc.build(story)
    return buffer.getvalue()
