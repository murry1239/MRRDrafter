"""100% Zero-AI & Zero-PII local parser for multi-SAE CDMS Excel workbooks (openpyxl + Pydantic).

Designed around Korean CDMS DataCenter multi-sheet SAE exports such as:
`ID_NSR_P401_DataCenter_DataSet_List_*.xlsx` containing sheets:
- SAE_PI : Study / Protocol / Product / Site
- SAE_RI : Report Info (Initial / Follow-up, Management No. SAERSAN)
- SAE_SI : Subject Info (ID, Initials, Sex, DOB, Age, Height, Weight)
- SAE_AE : Adverse Event (Awareness date, Term, Onset/End, Seriousness, Intensity, Causality, Action, Outcome, Death)
- SAE_IP : Investigational / Suspect Drug(s) (1 or multiple dosing rows per case)
- SAE_CM : Concomitant Medications
- SAE_RE : Related / Interacting Medications (optional)
- SAE_LB : Laboratory & Diagnostic Results
- SAE_PD : Past Drug History (optional)
- SAE_MH : Medical History
- SAE_NC : Narrative (SAEDE) & Investigator Comments (SAECOMT)
- SAE_GI / SAE_GV : Investigator / Sign-off Contact Info

Each unique `(SUBJID, VISIT, RPTNO, FUNO)` tuple becomes an independent, Pydantic-validated `CaseRecord`.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import Any, Optional
from uuid import uuid4

import openpyxl

from app.schemas.assessment import (
    ExpectednessAssessment,
    MedicalAssessment,
    RelatednessAssessment,
    ReportingTimeline,
    SectionBMedicalReview,
    SeriousnessAssessment,
)
from app.schemas.case import CaseNarratives, CaseRecord, ExtractedPage, SourceDocumentMeta
from app.schemas.e2b_r3 import (
    DeathInfo,
    DrugDosage,
    DrugIndication,
    DrugItem,
    DrugReactionAssessment,
    DrugSubstance,
    E2BR3Data,
    MedDRACandidate,
    MedDRACoding,
    MedicalHistoryItem,
    PatientInfo,
    ReactionItem,
    ReporterInfo,
    SafetyReportInfo,
    SeriousnessCriteria,
    StudyInfo,
    TestResultItem,
)
from app.services.cdms_parser import (
    clean_concomitant_indication,
    clean_substance_name,
    compute_target_date_plus_days,
    format_institution_with_hash,
    lookup_known_substances,
    map_route_to_e2b_code,
    split_bilingual_term,
)
from app.services.causality_assessment import build_suspect_assessment
from app.services.meddra_service import normalize_meddra_coding


CaseKey = tuple[str, str, str, str]

ACTION_TEXT_MAP = {
    "drug withdrawn": "1",
    "투여 중단": "1",
    "dose reduced": "2",
    "감량": "2",
    "dose increased": "3",
    "증량": "3",
    "dose not changed": "4",
    "투여량 유지": "4",
    "unknown": "0",
    "알 수 없음": "0",
    "not applicable": "9",
    "해당 없음": "9",
}

OUTCOME_TEXT_MAP = {
    "recovered": "1",
    "resolved": "1",
    "recovered/resolved": "1",
    "회복됨": "1",
    "recovering": "2",
    "resolving": "2",
    "recovering/resolving": "2",
    "회복중": "2",
    "회복 중": "2",
    "not recovered": "3",
    "not resolved": "3",
    "not recovered/not resolved": "3",
    "회복되지 않음": "3",
    "recovered with sequelae": "4",
    "resolved with sequelae": "4",
    "후유증을 동반한 회복": "4",
    "fatal": "5",
    "death": "5",
    "사망": "5",
    "unknown": "0",
    "알 수 없음": "0",
}

CAUSALITY_MAP: dict[str, tuple[str, str]] = {
    "certain": ("Certain", "Related"),
    "확실함": ("Certain", "Related"),
    "probable": ("Probable / Likely", "Related"),
    "probable / likely": ("Probable / Likely", "Related"),
    "likely": ("Probable / Likely", "Related"),
    "상당히 확실함": ("Probable / Likely", "Related"),
    "possible": ("Possible", "Related"),
    "가능함": ("Possible", "Related"),
    "unlikely": ("Unlikely", "Not Related"),
    "가능성 적음": ("Unlikely", "Not Related"),
    "conditional": ("Conditional / Unclassified", "Related"),
    "conditional / unclassified": ("Conditional / Unclassified", "Related"),
    "평가 곤란": ("Conditional / Unclassified", "Related"),
    "unassessable": ("Unassessable / Unclassifiable", "Related"),
    "unassessable / unclassifiable": ("Unassessable / Unclassifiable", "Related"),
    "평가 불가": ("Unassessable / Unclassifiable", "Related"),
}

DECHALLENGE_CODE_MAP = {
    "1": "Yes",
    "2": "No",
    "3": "Not applicable",
    "4": "Unknown",
}


def _s(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, date):  # datetime is a subclass of date
        return val.strftime("%Y-%m-%d")
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def _to_float(val: Any) -> Optional[float]:
    s = _s(val)
    if not s:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


# ---------------------------------------------------------------------------
# Header alias helpers (case-insensitive) shared by every sheet reader
# ---------------------------------------------------------------------------

TRUTHY_FLAGS = {"1", "y", "yes", "true", "checked", "예", "t", "o"}
ONGOING_TOKENS = {"ongoing", "continuing", "continue", "투여중", "진행중", "지속", "지속중"}
EXCEL_SERIAL_MIN, EXCEL_SERIAL_MAX = 20000, 70000


def _ci_get(row: dict[str, Any], *aliases: str) -> str:
    """Return the first non-empty value among `aliases` using case-insensitive header matching."""
    if not row:
        return ""
    lowered = {str(k).strip().lower(): v for k, v in row.items()}
    for a in aliases:
        v = lowered.get(a.lower())
        if v is None:
            continue
        sv = _s(v)
        if sv:
            return sv
    return ""


def _is_truthy(val: Any) -> bool:
    return _s(val).lower() in TRUTHY_FLAGS


def _flag_any(row: dict[str, Any], *aliases: str) -> bool:
    return _is_truthy(_ci_get(row, *aliases))


def _excel_serial_to_ymd(val: float) -> Optional[str]:
    try:
        return (date(1899, 12, 30) + timedelta(days=int(val))).strftime("%Y%m%d")
    except (OverflowError, ValueError):
        return None


def normalize_cdms_excel_date(raw: Any) -> tuple[Optional[str], Optional[str]]:
    """Normalize CDMS Excel dates (datetime/date, Excel serials, timestamps, partial `UK` tokens).

    Returns `(e2b_normalized, raw_display)`.
    """
    if raw is None or isinstance(raw, bool):
        return None, None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if EXCEL_SERIAL_MIN <= raw <= EXCEL_SERIAL_MAX:
            ymd = _excel_serial_to_ymd(raw)
            if ymd:
                return ymd, f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"

    s = _s(raw)
    if not s:
        return None, None

    # Strip trailing timestamp / timezone: "2026-04-08 09:54:07 (UTC+9)", "2026-04-08T09:54:07Z"
    s = re.sub(r"[T\s]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?.*$", "", s).strip()
    if not s:
        return None, None

    # Excel serial stored as a digit string (e.g. "45999")
    if re.fullmatch(r"\d{5}", s) and EXCEL_SERIAL_MIN <= int(s) <= EXCEL_SERIAL_MAX:
        ymd = _excel_serial_to_ymd(int(s))
        if ymd:
            return ymd, f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"

    raw_clean = s
    upper = s.upper()
    if (
        upper.startswith("UK")
        or upper in ("UNKNOWN", "NA", "N/A", "NOT REPORTED")
        or s.lower() in ONGOING_TOKENS
        or s in ONGOING_TOKENS
    ):
        return None, raw_clean

    # YYYY-MM-DD / YYYY-MM-UK / YYYY-UK-UK
    m = re.match(r"^(\d{4})[-/.](\d{1,2}|UK)[-/.](\d{1,2}|UK)$", upper)
    if m:
        y, mo, d = m.group(1), m.group(2), m.group(3)
        if mo == "UK":
            return y, raw_clean
        if d == "UK":
            return f"{y}{mo.zfill(2)}", raw_clean
        return f"{y}{mo.zfill(2)}{d.zfill(2)}", raw_clean

    m_ym = re.match(r"^(\d{4})[-/.](\d{1,2})$", upper)
    if m_ym:
        return f"{m_ym.group(1)}{m_ym.group(2).zfill(2)}", raw_clean

    m_y = re.match(r"^(\d{4})$", upper)
    if m_y:
        return m_y.group(1), raw_clean

    digits = re.sub(r"\D", "", s)
    if len(digits) in (6, 8) and digits == s.strip():
        return digits, raw_clean
    return None, raw_clean


def _iso_dash_date(raw: Any) -> Optional[str]:
    norm, raw_clean = normalize_cdms_excel_date(raw)
    if norm and len(norm) == 8:
        return f"{norm[:4]}-{norm[4:6]}-{norm[6:8]}"
    return raw_clean


def _extract_substances_from_product(product_name: str) -> list[DrugSubstance]:
    if not product_name:
        return []
    m = re.search(r"\(([^()]+)\)", product_name)
    if m:
        inner = clean_substance_name(m.group(1))
        if inner:
            return [DrugSubstance(substance_name=p.strip()) for p in re.split(r"[,/+]", inner) if p.strip()]
    return lookup_known_substances(product_name)


SERIOUSNESS_TEXT_COLS = ("SAEAESR", "SAESER", "SERIOUSNESS")
SERIOUSNESS_FLAG_COLS: dict[str, tuple[str, ...]] = {
    "death": ("SAEAEDTH1", "SAEAEDTH", "SAEAEDEAT"),
    "life_threatening": ("SAEAELIFE", "SAEAESLIFE"),
    "hospitalization": ("SAEAEHOSP", "SAEAESHOSP"),
    "disability": ("SAEAESDISAB", "SAEAEDISAB"),
    "congenital_anomaly": ("SAEAESCONG", "SAEAECONG"),
    "other_medically_important": ("SAEAESMIE", "SAEAEMIE"),
}
# Numeric seriousness codes (single-column exports) follow the MRR checkbox order.
SERIOUSNESS_CODE_ORDER = (
    "death",
    "life_threatening",
    "hospitalization",
    "disability",
    "congenital_anomaly",
    "other_medically_important",
)

SEVERITY_CODE_MAP = {"1": "Mild", "2": "Moderate", "3": "Severe"}

CAUSALITY_CODE_MAP: dict[str, tuple[str, str]] = {
    "1": ("Certain", "Related"),
    "2": ("Probable / Likely", "Related"),
    "3": ("Possible", "Related"),
    "4": ("Unlikely", "Not Related"),
    "5": ("Conditional / Unclassified", "Related"),
    "6": ("Unassessable / Unclassifiable", "Related"),
}


def _parse_seriousness(text_or_row: Any, death_flag: str = "") -> SeriousnessCriteria:
    """Parse SAE criteria from a free-text/code string OR a whole `SAE_AE` row dict.

    Supports a single text/code column (`SAEAESR`, ...) and separate ICH boolean flag columns.
    Flag values follow CDMS semantics: only `1/Y/Yes/True/Checked/예` are truthy (`2` means No).
    """
    row: dict[str, Any] = text_or_row if isinstance(text_or_row, dict) else {}
    text = _ci_get(row, *SERIOUSNESS_TEXT_COLS) if row else str(text_or_row or "")
    low = text.lower()
    found = {
        "death": ("death" in low and "not" not in low) or "사망" in text,
        "life_threatening": "life-threatening" in low or "life threatening" in low or "생명" in text,
        "hospitalization": "hospitalization" in low or "입원" in text,
        "disability": "disability" in low or "incapacity" in low or "장애" in text,
        "congenital_anomaly": "congenital" in low or "birth defect" in low or "기형" in text,
        "other_medically_important": "other medically important" in low or "중요한 의학적" in text,
    }
    # Numeric codes ("3" or "1,3") — only when the whole cell is a code list
    if text and re.fullmatch(r"\s*[1-6](?:\s*[,;/]\s*[1-6])*\s*", text):
        for code in re.findall(r"[1-6]", text):
            found[SERIOUSNESS_CODE_ORDER[int(code) - 1]] = True
    if row:
        for field, cols in SERIOUSNESS_FLAG_COLS.items():
            if _flag_any(row, *cols):
                found[field] = True
    if death_flag and _is_truthy(death_flag):
        found["death"] = True
    return SeriousnessCriteria(
        death=found["death"],
        life_threatening=found["life_threatening"],
        hospitalization=found["hospitalization"],
        disability=found["disability"],
        congenital_anomaly=found["congenital_anomaly"],
        other_medically_important=found["other_medically_important"],
    )


def _map_causality(raw: str) -> tuple[Optional[str], Optional[str]]:
    s = (raw or "").strip()
    if not s:
        return None, None
    key = s.lower()
    if key in CAUSALITY_CODE_MAP:
        return CAUSALITY_CODE_MAP[key]
    if key in CAUSALITY_MAP:
        return CAUSALITY_MAP[key]
    for k, val in CAUSALITY_MAP.items():
        if k in key:
            return val
    return None, None


def _map_severity(raw: str) -> Optional[str]:
    s = (raw or "").strip()
    if not s:
        return None
    return SEVERITY_CODE_MAP.get(s, s)


def _map_sex(raw: str) -> Optional[str]:
    s = (raw or "").strip().lower()
    if s in ("1", "m", "male", "남", "남성", "남자"):
        return "1"
    if s in ("2", "f", "female", "여", "여성", "여자"):
        return "2"
    return None


AE_STRUCTURED_HEADERS = {
    h.upper()
    for h in (
        "SAEAEREL SAEREL SAEAECOU SAEAEOUT SAEAEDEAT SAEDEATDT SAEDEACAU SAEAEAUT SAEAESR SAEAEITS "
        "SAEAESER SAEAEONG SAEAEHOSP SAEAEDTH SAEAEDTH1 SAEAESDISAB SAEAESCONG SAEAESMIE SAENAEDTH "
        "SAEAETERM SAEAESTDT SAEAESTDAT SAEAEENDT SAEAEENDAT SAEADT SAESER SAEAELIFE SAEAESLIFE "
        "SAEAESHOSP SAEAEDISAB SAEAECONG SAEAEMIE SAETYPE SAETYFU SAENOTC SAENOTCO SAEHAMDT SAEHDIDT"
    ).split()
}
AE_DETAIL_ALIASES = (
    "SAEAECOM", "SAEAEDESC", "SAEAEDET", "SAEAENAR", "SAEAENARR", "SAEAECOMT",
    "이상사례상세", "상세내용", "발현경위", "경과",
)
AE_DETAIL_FALLBACK_COL_INDEX = 17  # Excel column R (0-based)


def _extract_ae_detail(ae_row: dict[str, Any], col_r_header: Optional[str]) -> str:
    """AE detailed narrative: header aliases first, then a safe Column-R fallback."""
    detail = _ci_get(ae_row, *AE_DETAIL_ALIASES)
    if detail:
        return detail
    if col_r_header and col_r_header.strip().upper() not in AE_STRUCTURED_HEADERS:
        return _ci_get(ae_row, col_r_header)
    return ""


def _map_action_taken(raw: str) -> Optional[str]:
    s = (raw or "").strip().lower()
    if not s:
        return None
    if s in ("0", "1", "2", "3", "4", "9"):
        return s
    for k, code in ACTION_TEXT_MAP.items():
        if k in s:
            return code
    return None


def _map_outcome(raw: str) -> Optional[str]:
    s = (raw or "").strip().lower()
    if not s:
        return None
    if s in ("0", "1", "2", "3", "4", "5"):
        return s
    for k, code in OUTCOME_TEXT_MAP.items():
        if k == s or k in s:
            return code
    return None


def _read_sheet_dicts(wb: openpyxl.Workbook, sheet_name: str) -> list[dict[str, str]]:
    if sheet_name not in wb.sheetnames:
        return []
    ws = wb[sheet_name]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [_s(h) for h in rows[0]]
    out: list[dict[str, str]] = []
    for row in rows[1:]:
        d = {headers[i]: _s(row[i]) for i in range(min(len(headers), len(row))) if headers[i]}
        if any(v for v in d.values()):
            out.append(d)
    return out


def _sheet_header_at(wb: openpyxl.Workbook, sheet_name: str, index: int) -> Optional[str]:
    """Header text at 0-based column `index` of a sheet (None if the sheet/column does not exist)."""
    if sheet_name not in wb.sheetnames:
        return None
    first = next(wb[sheet_name].iter_rows(min_row=1, max_row=1, values_only=True), None)
    if not first or len(first) <= index:
        return None
    return _s(first[index]) or None


def _build_pi_fallback_index(
    pi_rows_by_key: dict[CaseKey, list[dict[str, str]]],
) -> tuple[dict[tuple[str, str], dict[str, str]], dict[str, dict[str, str]]]:
    """Index SAE_PI rows by (SUBJID, VISIT) and SUBJID for exports with only one PI row per subject."""
    by_subj_visit: dict[tuple[str, str], dict[str, str]] = {}
    by_subj: dict[str, dict[str, str]] = {}
    for (subjid, visit, _rpt, _fu), rows in pi_rows_by_key.items():
        if not rows:
            continue
        by_subj_visit.setdefault((subjid, visit), rows[0])
        by_subj.setdefault(subjid, rows[0])
    return by_subj_visit, by_subj


def _case_key(row: dict[str, str]) -> CaseKey:
    return (
        row.get("SUBJID", ""),
        row.get("VISIT", ""),
        row.get("RPTNO", ""),
        row.get("FUNO", ""),
    )


def _group_by_key(rows: list[dict[str, str]]) -> dict[CaseKey, list[dict[str, str]]]:
    grouped: dict[CaseKey, list[dict[str, str]]] = {}
    for row in rows:
        k = _case_key(row)
        if not k[0]:
            continue
        grouped.setdefault(k, []).append(row)
    return grouped


def build_deterministic_narratives(e2b: E2BR3Data, existing_ko: str = "", reporter_comment: Optional[str] = None) -> CaseNarratives:
    """100% Zero-AI local narrative builder from structured E2BR3Data."""
    sex_en = "male" if e2b.patient.d_5_sex == "1" else ("female" if e2b.patient.d_5_sex == "2" else "unknown-sex")
    sex_ko = "남성" if e2b.patient.d_5_sex == "1" else ("여성" if e2b.patient.d_5_sex == "2" else "성별 미상")
    age_s = f"{int(e2b.patient.d_2_2a_age_value)}-year-old" if e2b.patient.d_2_2a_age_value is not None else "age-unknown"
    age_ko = f"만 {int(e2b.patient.d_2_2a_age_value)}세" if e2b.patient.d_2_2a_age_value is not None else "연령 미상"
    subj = e2b.study.subject_id or e2b.patient.d_1_patient_id or "N/A"
    proto = e2b.study.c_5_3_sponsor_study_number or "N/A"

    suspect = next((d for d in e2b.drugs if d.g_k_1_characterization in ("1", "3")), None)
    suspect_name = (suspect.g_k_2_2_medicinal_product_name if suspect else None) or "suspect drug"
    rx0 = e2b.reactions[0] if e2b.reactions else None
    ae_term = (rx0.term_en or rx0.e_i_1_1a_verbatim_term) if rx0 else "adverse event"
    ae_onset = rx0.e_i_4_start_date if rx0 else None
    ae_end = rx0.e_i_5_end_date if rx0 else None

    outcome_en_map = {
        "1": "recovered/resolved",
        "2": "recovering/resolving",
        "3": "not recovered/not resolved",
        "4": "recovered with sequelae",
        "5": "fatal",
        "0": "unknown",
    }
    outcome_en = outcome_en_map.get(rx0.e_i_7_outcome or "", "unknown") if rx0 else "unknown"
    ser_labels = rx0.e_i_3_2_seriousness.active_labels() if rx0 else []
    mh_terms = [m.condition_en or m.condition_verbatim or m.condition_ko or "" for m in e2b.patient.d_7_1_r_medical_history]
    mh_terms = [m for m in mh_terms if m]

    en_parts = [
        f"This is a {'follow-up' if e2b.safety_report.report_category == 'followup' else 'initial'} "
        f"safety report from study {proto} concerning a {age_s} {sex_en} patient (Subject {subj})."
    ]
    if mh_terms:
        en_parts.append(f"Relevant medical history included {', '.join(mh_terms)}.")
    if suspect and suspect.g_k_4_r_dosage:
        dos0 = suspect.g_k_4_r_dosage[0]
        dos_desc = " ".join(x for x in [dos0.dosage_text, dos0.route] if x)
        start_s = f" starting on {dos0.start_date}" if dos0.start_date else ""
        en_parts.append(f"The patient received {suspect_name}{(' (' + dos_desc + ')') if dos_desc else ''}{start_s}.")
    onset_s = f" on {ae_onset}" if ae_onset else ""
    end_s = f" and ended on {ae_end}" if ae_end else ""
    ser_s = f" Seriousness criteria: {', '.join(ser_labels)}." if ser_labels else ""
    en_parts.append(f"The patient experienced {ae_term}{onset_s}{end_s} (outcome: {outcome_en}).{ser_s}")
    if rx0 and rx0.investigator_causality_who_umc:
        en_parts.append(f"Investigator assessed causality as {rx0.investigator_causality_who_umc}.")

    ko_narrative = (existing_ko or "").strip()
    if not ko_narrative:
        ko_narrative = (
            f"연구({proto})에 참여한 {age_ko} {sex_ko} 대상자({subj})에서 의심약물 {suspect_name} 투여 중 "
            f"{ae_term}이(가) 발현하였다(발현일: {ae_onset or '미기재'}, 종료일: {ae_end or '미기재'})."
        )

    return CaseNarratives(
        h_1_case_narrative_en=" ".join(en_parts),
        case_narrative_ko=ko_narrative,
        h_2_reporter_comments=reporter_comment,
    )


def _build_excel_markdown(key: CaseKey, sections: dict[str, list[dict[str, str]]]) -> str:
    lines = [f"# CDMS Excel SAE Case — SUBJID={key[0]}, VISIT={key[1]}, RPTNO={key[2]}, FUNO={key[3]}"]
    for sheet_name, rows in sections.items():
        if not rows:
            continue
        lines.append(f"\n## {sheet_name}")
        cols = list(rows[0].keys())
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| " + " | ".join(["---"] * len(cols)) + " |")
        for r in rows:
            vals = [str(r.get(c, "")).replace("|", "\\|").replace("\n", " ") for c in cols]
            lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines)


def _is_cdms_multisheet_workbook(wb: openpyxl.Workbook) -> bool:
    names = set(wb.sheetnames)
    return len(names.intersection({"SAE_PI", "SAE_RI", "SAE_SI", "SAE_AE", "SAE_IP"})) >= 3


_CM_COLS = {
    "product": ("SAECMTRT", "CMTRT"),
    "start": ("SAECMSTDT", "SAECMSTDAT", "CMSTDAT", "CMSTDT"),
    "end": ("SAECMENDT", "SAECMENDAT", "CMENDAT", "CMENDT"),
    "ongoing": ("SAECMTO", "SAECMONGO", "SAECMONG"),
    "indication": ("SAECMIND", "SAECMINDC", "CMINDC"),
    "freq": ("SAECMFREQ", "SAECMFRQ", "CMFREQ"),
    "route": ("SAECMROU", "SAECMROUTE", "CMROUTE"),
    "dose": ("SAECMDOSE",),
    "unit": ("SAECMUNIT",),
}
_RE_COLS = {
    "product": ("SAERETRT",),
    "start": ("SAERESTDT", "SAERESTDAT"),
    "end": ("SAEREENDT", "SAEREENDAT"),
    "ongoing": ("SAERETO", "SAEREONGO"),
    "indication": ("SAEREIND", "SAEREINDC"),
    "freq": ("SAEREFREQ",),
    "route": ("SAEREROU", "SAEREROUTE"),
    "dose": ("SAEREDOSE",),
    "unit": ("SAEREUNIT",),
}


def _meaningful_lab_comment(raw: str) -> Optional[str]:
    """SAELBCOM is kept only when descriptive (range / report text); bare 1-digit NCS/CS flags are dropped."""
    s = (raw or "").strip()
    if not s or re.fullmatch(r"\d", s):
        return None
    return s


def extract_cases_from_excel(excel_bytes: bytes, filename: str) -> list[CaseRecord]:
    """Parse a CDMS multi-SAE Excel workbook into Pydantic-validated CaseRecord objects (100% Zero-AI & Zero-PII)."""
    from app.services.extractor import build_field_flags, evaluate_icsr_validity

    wb = openpyxl.load_workbook(BytesIO(excel_bytes), data_only=True)
    if not _is_cdms_multisheet_workbook(wb):
        raise ValueError(
            "지원되는 CDMS SAE 엑셀 시트 구조(SAE_PI, SAE_RI, SAE_SI, SAE_AE, SAE_IP 등)를 찾을 수 없습니다. "
            f"발견된 시트: {', '.join(wb.sheetnames)}"
        )

    sheet_names = [
        "SAE_PI", "SAE_RI", "SAE_SI", "SAE_AE", "SAE_IP",
        "SAE_CM", "SAE_RE", "SAE_LB", "SAE_PD", "SAE_MH",
        "SAE_NC", "SAE_GI", "SAE_GV",
    ]
    grouped: dict[str, dict[CaseKey, list[dict[str, str]]]] = {
        name: _group_by_key(_read_sheet_dicts(wb, name)) for name in sheet_names
    }

    # Preserve canonical case order from SAE_RI / SAE_AE / SAE_SI. SAE_PI is study-level metadata and may hold
    # only one row per subject, so it only contributes keys for subjects not covered by any other anchor
    # (never creating empty ghost cases next to real ones).
    ordered_keys: list[CaseKey] = []
    seen: set[CaseKey] = set()
    for anchor in ("SAE_RI", "SAE_AE", "SAE_SI"):
        for k in grouped[anchor].keys():
            if k not in seen:
                seen.add(k)
                ordered_keys.append(k)
    covered_subjects = {k[0] for k in ordered_keys}
    for k in grouped["SAE_PI"].keys():
        if k not in seen and k[0] not in covered_subjects:
            seen.add(k)
            ordered_keys.append(k)
    pi_by_subj_visit, pi_by_subj = _build_pi_fallback_index(grouped["SAE_PI"])
    ae_col_r_header = _sheet_header_at(wb, "SAE_AE", AE_DETAIL_FALLBACK_COL_INDEX)

    if not ordered_keys:
        raise ValueError("엑셀 파일에서 유효한 SAE 케이스(SUBJID)를 찾지 못했습니다.")

    extracted_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    today_ymd = datetime.now(timezone.utc).strftime("%Y%m%d")
    records: list[CaseRecord] = []

    for idx_case, key in enumerate(ordered_keys, start=1):
        subjid, visit, rptno, funo = key
        pi = (
            (grouped["SAE_PI"].get(key) or [None])[0]
            or pi_by_subj_visit.get((subjid, visit))
            or pi_by_subj.get(subjid)
            or {}
        )
        ri = (grouped["SAE_RI"].get(key) or [{}])[0]
        si = (grouped["SAE_SI"].get(key) or [{}])[0]
        ae_rows = grouped["SAE_AE"].get(key) or [{}]
        ae = ae_rows[0]
        ip_rows = grouped["SAE_IP"].get(key) or []
        cm_rows = grouped["SAE_CM"].get(key) or []
        re_rows = grouped["SAE_RE"].get(key) or []
        lb_rows = grouped["SAE_LB"].get(key) or []
        mh_rows = grouped["SAE_MH"].get(key) or []
        nc = (grouped["SAE_NC"].get(key) or [{}])[0]
        gi = (grouped["SAE_GI"].get(key) or [{}])[0]
        gv = (grouped["SAE_GV"].get(key) or [{}])[0]

        protocol = pi.get("SAEPROT") or ri.get("SAERPN") or None
        inst_raw = pi.get("SAEIPNM") or ""
        institution = format_institution_with_hash(inst_raw) if inst_raw else None
        site_id = None
        if "/" in inst_raw:
            site_id = inst_raw.split("/")[-1].strip()

        is_followup = ri.get("SAERET") == "2" or ae.get("SAETYPE") == "2" or (funo.isdigit() and int(funo) > 1)
        fu_num = ri.get("SAEREFO") or ae.get("SAETYFU") or (str(int(funo) - 1) if is_followup and funo.isdigit() else None)
        mgmt_no = _ci_get(ri, "SAERSAN", "SAESPONO", "SAEMGTNO", "SAEMNGNO") or (
            f"{protocol}_{subjid}_{rptno.zfill(2)}_{funo.zfill(2)}" if protocol else None
        )
        aware_raw = (
            _ci_get(ae, "SAEADT")
            or _ci_get(ri, "SAEPIDAT", "SAEAWDAT")
            or _ci_get(gv, "SAESGDT")
            or _ci_get(gi, "SAEINVDT")
        )
        aware_norm, _ = normalize_cdms_excel_date(aware_raw)
        aware_dash = _iso_dash_date(aware_raw)

        safety_report = SafetyReportInfo(
            c_1_1_sender_case_id=mgmt_no,
            c_1_2_creation_date=today_ymd,
            c_1_3_report_type="2",  # Report from study
            c_1_4_first_received_date=aware_norm,
            c_1_5_most_recent_info_date=aware_norm,
            report_source="solicited",
            report_category="followup" if is_followup else "initial",
            followup_number=fu_num if is_followup else None,
            investigator_awareness_date=aware_dash,
            sponsor_awareness_date=aware_dash,
            management_no=mgmt_no,
            ae_sequence_no=rptno.zfill(2) if rptno.isdigit() else (rptno or None),
        )

        # NOTE: `SAEIVNA` is the "NA" checkbox column of SAE_GI, never an investigator name.
        inv_name = _ci_get(gv, "SAESGNM") or _ci_get(gi, "SAEINVM", "SAEINVNM", "SAEINVNAME") or None
        inv_phone = gv.get("SAESGTE") or gi.get("SAEINVTE") or None
        inv_email = gv.get("SAESGEM") or gi.get("SAEINVEM") or None

        study = StudyInfo(
            c_5_3_sponsor_study_number=protocol,
            c_5_4_study_type="3",
            institution_name_no=institution,
            site_id=site_id,
            subject_id=si.get("SAESUBJ") or subjid,
            subject_initials=si.get("SAEINIT") or None,
            principal_investigator=inv_name,
            investigational_product=(pi.get("SAEIPO") or "").strip() or None,
        )

        reporters = [
            ReporterInfo(
                id="rep-1",
                c_2_r_1_4_family_name=inv_name,
                c_2_r_2_1_organization=institution,
                c_2_r_3_country_code="KR",
                c_2_r_4_qualification="1",
                c_2_r_5_primary_source_for_regulatory=True,
                phone=inv_phone,
                email=inv_email,
            )
        ]

        # Medical History
        mh_items: list[MedicalHistoryItem] = []
        for mh_i, r in enumerate(mh_rows, start=1):
            term = r.get("SAEMHTERM", "").strip()
            if not term:
                continue
            ko, en = split_bilingual_term(term)
            st_norm, st_raw = normalize_cdms_excel_date(r.get("SAEMHSTDT"))
            en_norm, en_raw = normalize_cdms_excel_date(r.get("SAEMHENDT"))
            cont = True if r.get("SAEMHON") == "1" else (False if en_norm else None)
            mh_items.append(
                MedicalHistoryItem(
                    id=f"mh-{mh_i}",
                    condition_verbatim=term,
                    condition_ko=ko,
                    condition_en=en or (term if not ko else None),
                    start_date=st_norm,
                    start_date_raw=st_raw,
                    end_date=en_norm,
                    end_date_raw=en_raw,
                    continuing=cont,
                    comment=r.get("SAEMHCOM") or None,
                )
            )

        sex_code = _map_sex(_ci_get(si, "SAESEX", "SEX"))
        dob_norm, dob_raw = normalize_cdms_excel_date(_ci_get(si, "SAEBIR", "SAEBRTHDAT", "SAEDOB", "BRTHDAT"))
        death_date_norm, _ = normalize_cdms_excel_date(ae.get("SAEDEATDT"))
        death_info = DeathInfo(
            d_9_1_date_of_death=death_date_norm,
            d_9_2_r_reported_cause=[ae["SAEDEACAU"]] if ae.get("SAEDEACAU") else [],
            d_9_3_autopsy_done=(True if ae.get("SAEAEAUT") == "1" else (False if ae.get("SAEAEAUT") == "2" else None)),
        )

        patient = PatientInfo(
            d_1_patient_id=si.get("SAESUBJ") or subjid,
            d_2_1_birth_date=dob_norm,
            d_2_1_birth_date_raw=dob_raw,
            d_2_2a_age_value=_to_float(si.get("SAEAGE")),
            d_2_2b_age_unit="a",
            d_3_body_weight_kg=None if si.get("SAEWEND") == "1" else _to_float(si.get("SAEWEI")),
            d_4_height_cm=None if si.get("SAEHEND") == "1" else _to_float(si.get("SAEHEI")),
            d_5_sex=sex_code,  # type: ignore[arg-type]
            d_7_1_r_medical_history=mh_items,
            d_9_death=death_info,
        )

        # Reactions
        reactions: list[ReactionItem] = []
        action_from_ae = _map_action_taken(ae.get("SAEAECOU", ""))
        ip_actions = [_map_action_taken(r.get("SAEIPACN", "")) for r in ip_rows]
        ip_action_codes = [a for a in ip_actions if a]
        for rx_i, ar in enumerate(ae_rows, start=1):
            term_raw = ar.get("SAEAETERM", "").strip()
            if not term_raw:
                continue
            ko, en = split_bilingual_term(term_raw)
            ae_st_norm, _ = normalize_cdms_excel_date(_ci_get(ar, "SAEAESTDT", "SAEAESTDAT", "AESTDAT", "AESTDT"))
            ae_en_norm, _ = normalize_cdms_excel_date(_ci_get(ar, "SAEAEENDT", "SAEAEENDAT", "AEENDAT", "AEENDT"))
            ser = _parse_seriousness(ar)
            who_c, bin_c = _map_causality(_ci_get(ar, "SAEAEREL", "SAEREL"))
            timeline: list[str] = []
            if ar.get("SAEHAMDT") or ar.get("SAEHDIDT"):
                timeline.append(f"입원기간: {ar.get('SAEHAMDT') or '미기재'} ~ {ar.get('SAEHDIDT') or '진행중'}")
            nc_de = (nc.get("SAEDE") or "").strip()
            if nc_de:
                timeline.append(nc_de)
            ae_detail = _extract_ae_detail(ar, ae_col_r_header).strip()
            if ae_detail and ae_detail != nc_de:
                timeline.append(ae_detail)

            meddra = MedDRACoding(coding_source="reviewer_manual", verified_by_reviewer=False)
            if en or (not ko and term_raw):
                cand_term = en or term_raw
                meddra.candidates = [
                    MedDRACandidate(
                        llt_name=cand_term,
                        pt_name=cand_term,
                        confidence="high",
                        rationale="CDMS Excel 원문 영문 이상사례명 (검토자 MedDRA 최종 확인 필요)",
                    )
                ]
            meddra = normalize_meddra_coding(meddra)

            reactions.append(
                ReactionItem(
                    id=f"ae-{rx_i}",
                    e_i_1_1a_verbatim_term=term_raw,
                    term_ko=ko,
                    term_en=en or (term_raw if not ko else None),
                    e_i_1_1b_language="ko" if ko else "en",
                    meddra=meddra,
                    e_i_3_2_seriousness=ser,
                    e_i_4_start_date=ae_st_norm,
                    e_i_5_end_date=ae_en_norm,
                    e_i_7_outcome=_map_outcome(ar.get("SAEAEOUT", "")),  # type: ignore[arg-type]
                    e_i_8_medical_confirmation=True,
                    severity_grade=_map_severity(_ci_get(ar, "SAEAEITS", "SAEAESER", "SAEAESEV")),
                    investigator_causality_who_umc=who_c,
                    investigator_causality_binary=bin_c,  # type: ignore[arg-type]
                    clinical_course_timeline=timeline,
                    investigator_opinion=nc.get("SAECOMT") or None,
                )
            )

        # Drugs: Suspect (SAE_IP grouped by product name to keep multiple dosing rows clean)
        drugs: list[DrugItem] = []
        suspect_by_name: dict[str, DrugItem] = {}
        pi_product = (pi.get("SAEIPO") or "").strip()
        for r in ip_rows:
            raw_prod = _ci_get(r, "SAEIP")
            # Code-mode exports store a numeric code (e.g. "6") in SAEIP — resolve the product name from SAE_PI.
            if not raw_prod or raw_prod.isdigit():
                prod = pi_product or ("" if not raw_prod else raw_prod)
            else:
                prod = raw_prod
            prod = prod.strip()
            if not prod:
                continue
            st_norm, _ = normalize_cdms_excel_date(_ci_get(r, "SAEIPSTDT", "SAEIPSTDAT", "IPSTDAT", "IPSTDT"))
            en_raw = _ci_get(r, "SAEIPENDT", "SAEIPENDAT", "IPENDAT", "IPENDT")
            en_norm, _ = normalize_cdms_excel_date(en_raw)
            is_ongoing_flag = _flag_any(r, "SAEIPONGO", "SAEIPONG", "SAEIPTO") or en_raw.strip().lower() in ONGOING_TOKENS
            ongoing = True if (is_ongoing_flag and not en_norm) else (False if en_norm else None)
            dose_val = r.get("SAEIPDOSE") or None
            dose_unit = r.get("SAEIPUNIT") or None
            route = r.get("SAEIPROU") or None
            freq = _ci_get(r, "SAEIPFREQ", "SAEIPFRQ") or None
            dos_text = " ".join(p for p in [f"{dose_val or ''}{dose_unit or ''}".strip(), route or ""] if p) or None
            dosage = DrugDosage(
                dose_value=dose_val,
                dose_unit=dose_unit,
                frequency_text=freq,
                start_date=st_norm,
                end_date=en_norm,
                ongoing=ongoing,
                route=route,
                route_e2b_code=map_route_to_e2b_code(route),
                dosage_text=dos_text,
            )
            if prod not in suspect_by_name:
                rech = DECHALLENGE_CODE_MAP.get(r.get("SAEIPRM", ""), None)
                dech = DECHALLENGE_CODE_MAP.get(r.get("SAEIPRED", ""), None)
                rx0 = reactions[0] if reactions else None
                matrix = [
                    build_suspect_assessment(
                        rx0.id if rx0 else None,
                        result=rx0.investigator_causality_who_umc if rx0 else None,
                        who_umc=rx0.investigator_causality_who_umc if rx0 else None,
                        binary=rx0.investigator_causality_binary if rx0 else None,
                        dechallenge_result=dech,
                        rechallenge_result=rech,
                    )
                ]
                ind_raw = _ci_get(r, "SAEIPINDC", "SAEIPIND")
                indications = (
                    [DrugIndication(verbatim=ind_raw, indication_ko=ind_raw, indication_en=None)] if ind_raw else []
                )
                item = DrugItem(
                    id=f"drug-{len(drugs) + 1}",
                    g_k_1_characterization="1",
                    g_k_2_2_medicinal_product_name=prod,
                    g_k_2_3_r_substances=_extract_substances_from_product(prod),
                    g_k_4_r_dosage=[dosage],
                    g_k_7_r_indications=indications,
                    g_k_8_action_taken=_map_action_taken(r.get("SAEIPACN", "")) or action_from_ae,  # type: ignore[arg-type]
                    rechallenge_result=rech,
                    g_k_9_i_drug_reaction_matrix=matrix,
                )
                suspect_by_name[prod] = item
                drugs.append(item)
            else:
                existing = suspect_by_name[prod]
                existing.g_k_4_r_dosage.append(dosage)
                if not existing.g_k_7_r_indications:
                    ind_raw = _ci_get(r, "SAEIPINDC", "SAEIPIND")
                    if ind_raw:
                        existing.g_k_7_r_indications = [
                            DrugIndication(verbatim=ind_raw, indication_ko=ind_raw, indication_en=None)
                        ]

        # Fallback if SAE_IP empty but SAE_PI has SAEIPO
        if not drugs and pi_product:
            prod = pi_product
            drugs.append(
                DrugItem(
                    id="drug-1",
                    g_k_1_characterization="1",
                    g_k_2_2_medicinal_product_name=prod,
                    g_k_2_3_r_substances=_extract_substances_from_product(prod),
                    g_k_8_action_taken=(ip_action_codes[0] if ip_action_codes else action_from_ae),  # type: ignore[arg-type]
                    g_k_9_i_drug_reaction_matrix=[
                        build_suspect_assessment(
                            reactions[0].id if reactions else None,
                            result=reactions[0].investigator_causality_who_umc if reactions else None,
                            who_umc=reactions[0].investigator_causality_who_umc if reactions else None,
                            binary=reactions[0].investigator_causality_binary if reactions else None,
                        )
                    ],
                )
            )

        # Concomitant medications (SAE_CM) & Related medications (SAE_RE)
        for char_code, rows_src, cols in [
            ("2", cm_rows, _CM_COLS),
            ("3", re_rows, _RE_COLS),
        ]:
            for r in rows_src:
                prod = _ci_get(r, *cols["product"]).strip()
                if not prod:
                    continue
                st_norm, _ = normalize_cdms_excel_date(_ci_get(r, *cols["start"]))
                en_raw = _ci_get(r, *cols["end"])
                en_norm, _ = normalize_cdms_excel_date(en_raw)
                ind_raw = _ci_get(r, *cols["indication"]).strip()
                ind_ko, ind_en = clean_concomitant_indication(ind_raw)
                dose_val = _ci_get(r, *cols["dose"]) or None
                dose_unit = _ci_get(r, *cols["unit"]) or None
                route = _ci_get(r, *cols["route"]) or None
                freq = _ci_get(r, *cols["freq"]) or None
                dos_text = " ".join(x for x in [dose_val, dose_unit] if x) or None
                is_ongoing_flag = _flag_any(r, *cols["ongoing"]) or en_raw.strip().lower() in ONGOING_TOKENS
                ongoing = True if (is_ongoing_flag and not en_norm) else (False if en_norm else None)
                indications = []
                if ind_raw:
                    indications.append(
                        DrugIndication(
                            verbatim=ind_raw,
                            indication_ko=ind_ko,
                            indication_en=ind_en,
                        )
                    )
                drugs.append(
                    DrugItem(
                        id=f"drug-{len(drugs) + 1}",
                        g_k_1_characterization=char_code,  # type: ignore[arg-type]
                        g_k_2_2_medicinal_product_name=prod,
                        g_k_2_3_r_substances=_extract_substances_from_product(prod),
                        g_k_4_r_dosage=[
                            DrugDosage(
                                dose_value=dose_val,
                                dose_unit=dose_unit,
                                frequency_text=freq,
                                start_date=st_norm,
                                end_date=en_norm,
                                ongoing=ongoing,
                                route=route,
                                route_e2b_code=map_route_to_e2b_code(route),
                                dosage_text=dos_text,
                            )
                        ],
                        g_k_7_r_indications=indications,
                    )
                )

        # Lab Tests (SAE_LB)
        labs: list[TestResultItem] = []
        for lb_i, r in enumerate(lb_rows, start=1):
            test_name = r.get("SAELBTEST", "").strip()
            result_raw = r.get("SAELBRUL", "").strip()
            if not test_name and not result_raw:
                continue
            dt_norm, _ = normalize_cdms_excel_date(_ci_get(r, "SAELBDT", "SAELBDAT", "LBDAT", "LBDT"))
            lab_comment = _meaningful_lab_comment(_ci_get(r, "SAELBCOM"))
            is_numeric = bool(re.fullmatch(r"[<>≤≥]?\s*-?\d+(?:\.\d+)?", result_raw))
            labs.append(
                TestResultItem(
                    id=f"lab-{lb_i}",
                    f_r_1_test_date=dt_norm,
                    f_r_2_1_test_name=test_name or None,
                    f_r_3_2_result_value=result_raw if is_numeric else None,
                    f_r_3_3_result_unit=r.get("SAELBUNIT") or None,
                    f_r_3_4_unstructured_result=None if is_numeric else (result_raw or None),
                    f_r_4_normal_low=r.get("SAELBL") or None,
                    f_r_5_normal_high=r.get("SAELBU") or None,
                    f_r_6_comments=lab_comment,
                )
            )
        labs.sort(key=lambda x: (x.f_r_1_test_date or "99999999", x.f_r_2_1_test_name or ""))

        e2b = E2BR3Data(
            safety_report=safety_report,
            study=study,
            reporters=reporters,
            patient=patient,
            reactions=reactions,
            tests_and_procedures=labs,
            drugs=drugs,
        )

        # Medical Assessment initialized deterministically (User decides causality & expectedness in Step 6!)
        rx0 = reactions[0] if reactions else None
        criteria = rx0.e_i_3_2_seriousness.active_labels() if rx0 else []
        target_15d = compute_target_date_plus_days(aware_dash or aware_norm, 15)
        suspect_name = (drugs[0].g_k_2_2_medicinal_product_name if drugs else None) or "의심약물"
        assessment = MedicalAssessment(
            seriousness=SeriousnessAssessment(
                is_serious=bool(criteria),
                criteria=criteria,
                rationale=(
                    f"{(rx0.term_en or rx0.e_i_1_1a_verbatim_term) if rx0 else '이상사례'}은(는) "
                    f"{', '.join(criteria)} 기준에 해당하여 중대한 이상사례(SAE)로 평가됨."
                    if criteria
                    else ""
                ),
            ),
            relatedness=RelatednessAssessment(
                primary_scale="WHO-UMC",
                who_umc_category=None,  # Step 6에서 사용자가 문헌·케이스 검토 후 직접 판단
                binary_category=None,
                rationale="",
            ),
            expectedness=ExpectednessAssessment(
                category="Undetermined",
                reference_type="Product Information",
                reference_document=f"{suspect_name} 최신 허가사항 (Product Information) 확인 필요",
                rationale="",
            ),
            reporting_timeline=ReportingTimeline(
                regulatory_applicable=True,
                regulatory_agency="MFDS",
                timeline_type="15_days",
                target_date_15d=target_15d,
            ),
            section_b_review=SectionBMedicalReview(
                who_umc_category=None,
                binary_category=None,
                expectedness=None,
                followup_required=False,
                comments="",
            ),
        )

        narratives = build_deterministic_narratives(
            e2b,
            existing_ko=nc.get("SAEDE", ""),
            reporter_comment=nc.get("SAECOMT") or None,
        )
        # The KO summary is boilerplate unless a real source narrative (SAE_NC.SAEDE) was supplied.
        narratives.auto_generated = not (nc.get("SAEDE") or "").strip()

        sections_for_md = {
            name: grouped[name].get(key, [])
            for name in sheet_names
            if grouped[name].get(key)
        }
        md_text = _build_excel_markdown(key, sections_for_md)
        validity = evaluate_icsr_validity(e2b)
        flags = build_field_flags(e2b, validity, [])

        safe_subj = re.sub(r"[^A-Za-z0-9_-]", "", subjid) or f"ROW{idx_case}"
        case_id = f"MRR-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{safe_subj}-R{rptno or '1'}F{funo or '1'}-{uuid4().hex[:4].upper()}"
        batch_label = f"{subjid} · RPT#{rptno or '1'} · {'FU#' + (fu_num or funo) if is_followup else 'Initial'} · {(rx0.e_i_1_1a_verbatim_term if rx0 else '')}".strip(" ·")

        records.append(
            CaseRecord(
                case_id=case_id,
                status="extracted",
                source_document=SourceDocumentMeta(
                    filename=filename,
                    source_format="excel",
                    batch_label=batch_label,
                    is_sample_mode=False,
                    page_count=len(sections_for_md),
                    extracted_at=extracted_at,
                    llm_provider_used="local_zero_ai",
                    llm_model_used="python-openpyxl-pydantic",
                    markdown_text=md_text,
                    raw_pages=[ExtractedPage(page_number=1, text=md_text, tables=[])],
                    deleted_rows=[],
                ),
                icsr_validity=validity,
                e2b=e2b,
                medical_assessment=assessment,
                narratives=narratives,
                review_metadata={"field_flags": flags},
            )
        )

    return records
