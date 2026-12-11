"""Deterministic parser for the 9-block Korean CDMS SAE Report PDF format.

Handles all 9 CDMS SAER blocks:
  A. 연구 정보
  B. 보고서 정보
  C. 환자 정보
  D. 환자 병력
  E. 이상사례 정보
  F. 검사치
  G. 의약품등 정보
  H. 병용약물 정보 (active rows only; deleted strikethrough rows already filtered out)
  연구책임자 서명

Applies all 2nd-spec normalization rules:
  - Dynamic Protocol No. (과제번호) extraction
  - Dual-bracket bilingual splitting: `흉통[[Chest pain]]` -> (ko='흉통', en='Chest pain')
  - Concomitant indication prefix stripping: `병력(4^협심증[[Angina pectoris]])` -> ('협심증', 'Angina pectoris')
  - Partial date preservation (`1950-05-UK` -> raw `1950-05-uk`, E2B `195005`)
  - Radio (`◉`/`○`) & checkbox (`☑`/`☐`) state reading
  - Lab results sorted ascending by test date
  - Auto-calculation of 15-day Reporting Timeline target date
  - Route of administration -> ICH E2B(R3) standard code (`048` Oral, `042` IV, etc.)
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional

from app.schemas.assessment import (
    ExpectednessAssessment,
    MedicalAssessment,
    ReportingTimeline,
    SectionBMedicalReview,
    SeriousnessAssessment,
    RelatednessAssessment,
)
from app.schemas.case import CaseNarratives, ExtractedPage
from app.schemas.e2b_r3 import (
    DrugDosage,
    DrugIndication,
    DrugItem,
    DrugReactionAssessment,
    DrugSubstance,
    E2BR3Data,
    MedicalHistoryItem,
    PatientInfo,
    ReactionItem,
    ReporterInfo,
    SafetyReportInfo,
    SeriousnessCriteria,
    StudyInfo,
    TestResultItem,
)


# Korean brand/product -> known active substance lookup for PubMed queries
# (LLM enriches unknown drugs automatically when API key is configured)
KNOWN_KR_SUBSTANCE_MAP = {
    "아토미브": ["Atorvastatin", "Ezetimibe"],
    "atomibe": ["Atorvastatin", "Ezetimibe"],
    "본비바": ["Ibandronate"],
    "헤르벤": ["Diltiazem"],
    "시그마트": ["Nicorandil"],
    "엑시글루": ["Dapagliflozin", "Sitagliptin"],
    "메트포르민": ["Metformin"],
    "키트루다": ["Pembrolizumab"],
    "keytruda": ["Pembrolizumab"],
}

ROUTE_E2B_CODE_MAP = {
    "oral": "048",
    "per oral": "048",
    "po": "048",
    "경구": "048",
    "intravenous": "042",
    "iv": "042",
    "정맥": "042",
    "subcutaneous": "058",
    "sc": "058",
    "피하": "058",
    "intramuscular": "030",
    "im": "030",
    "근육": "030",
    "topical": "061",
    "외용": "061",
}

CAUSALITY_KR_MAP: dict[str, tuple[str, str]] = {
    "확실함": ("Certain", "Related"),
    "상당히 확실함": ("Probable / Likely", "Related"),
    "가능함": ("Possible", "Related"),
    "가능성 적음": ("Unlikely", "Not Related"),
    "평가 곤란": ("Conditional / Unclassified", "Related"),
    "평가 불가": ("Unassessable / Unclassifiable", "Related"),
}

OUTCOME_KR_MAP = {
    "회복됨": "1",
    "회복중": "2",
    "회복되지 않음": "3",
    "후유증을 동반한 회복": "4",
    "사망": "5",
    "알 수 없음": "0",
}


def is_cdms_9block_saer(pages: list[ExtractedPage]) -> bool:
    """Detect whether the parsed PDF follows the 9-block Korean CDMS SAER format."""
    joined = "\n".join(p.text for p in pages)
    markers = ["A. 연구 정보", "B. 보고서 정보", "C. 환자 정보", "E. 이상사례 정보"]
    return sum(1 for m in markers if m in joined) >= 3


def split_bilingual_term(raw: str | None) -> tuple[Optional[str], Optional[str]]:
    """Split `흉통[[Chest pain]]` -> ('흉통', 'Chest pain')."""
    if not raw:
        return None, None
    text = re.sub(r"\s+", " ", raw).strip()
    m = re.search(r"^(.*?)\[\[(.*?)\]\]", text)
    if m:
        ko = m.group(1).strip(" ()[]")
        en = re.sub(r"\s+", " ", m.group(2)).strip()
        return (ko or None), (en or None)
    # Remove trailing dropdown arrow if any
    text = text.replace("▾", "").strip()
    if re.search(r"[가-힣]", text):
        return text, None
    return None, text or None


def clean_concomitant_indication(raw: str | None) -> tuple[Optional[str], Optional[str]]:
    """Clean `병력(4^협심증[[Angina pectoris]])` -> ('협심증', 'Angina pectoris')."""
    if not raw:
        return None, None
    text = re.sub(r"\s+", " ", raw).strip()
    # Strip outer wrappers like `병력(4^...)` or `이상사례(1^...)`
    m = re.match(r"^(?:병력|이상사례)\s*\(\s*\d+\^\s*(.*)\)\s*$", text)
    if m:
        text = m.group(1).strip()
    else:
        text = re.sub(r"^(?:병력|이상사례)\s*\(\s*\d+\^\s*", "", text)
        text = text.rstrip(")")
    # Collapse spaces introduced inside wrapped Korean words like "2 형 당 뇨병" -> keep clean spacing
    ko, en = split_bilingual_term(text)
    if ko:
        ko = _collapse_wrapped_korean_tokens(ko)
    if en:
        en = _collapse_wrapped_english_tokens(en)
    return ko, en


def _collapse_wrapped_korean_tokens(text: str) -> str:
    """Repair narrow-column PDF Korean word breaks like `이 상 지 질 혈 증` -> `이상지질혈증`."""
    tokens = text.split()
    if not tokens:
        return ""
    # If almost every token is 1-2 Hangul characters, collapse adjacent Hangul tokens
    result: list[str] = []
    for tok in tokens:
        if (
            result
            and re.fullmatch(r"[가-힣0-9®]+", tok)
            and re.fullmatch(r"[가-힣0-9®]+", result[-1])
            and (len(tok) <= 2 or len(result[-1]) <= 2)
        ):
            # Keep space after "2형" or "1일"
            if re.fullmatch(r"\d+형", result[-1]):
                result.append(tok)
            else:
                result[-1] = result[-1] + tok
        else:
            result.append(tok)
    return " ".join(result).strip()


def _collapse_wrapped_english_tokens(text: str) -> str:
    """Repair wrapped English fragments like `Angin a pect oris` -> `Angina pectoris`."""
    # Common narrow-column breaks in CDMS tables
    s = re.sub(r"\bAngin\s+a\b", "Angina", text)
    s = re.sub(r"\bpect\s+oris\b", "pectoris", s)
    s = re.sub(r"\bdiab\s+etes\b", "diabetes", s)
    s = re.sub(r"\bmellit\s+us\b", "mellitus", s)
    s = re.sub(r"\bOste\s+oporo\s+sis\b", "Osteoporosis", s)
    s = re.sub(r"\bIntrav\s+enous\b", "Intravenous", s)
    s = re.sub(r"\bMo\s+nth\b", "Month", s)
    s = re.sub(r"\bnot\s+cha\s+nged\b", "not changed", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_partial_date(raw: str | None) -> tuple[Optional[str], Optional[str]]:
    """Return (e2b_date_yyyymmdd_or_partial, raw_display_date).

    Examples:
      '2026-08-02' -> ('20260802', '2026-08-02')
      '1950-05-UK' -> ('195005', '1950-05-uk')
      '2013-UK-UK' -> ('2013', '2013-uk-uk')
    """
    if not raw:
        return None, None
    s = re.sub(r"\s+", "", raw.strip())
    if not s or s in ("-", "NA", "N/A"):
        return None, None

    m = re.match(r"^(\d{4})[-/.](\d{2}|UK)[-/.](\d{2}|UK)$", s, flags=re.IGNORECASE)
    if m:
        y, mo, d = m.group(1), m.group(2).upper(), m.group(3).upper()
        raw_disp = f"{y}-{mo.lower()}-{d.lower()}"
        if mo == "UK":
            return y, raw_disp
        if d == "UK":
            return f"{y}{mo}", raw_disp
        return f"{y}{mo}{d}", raw_disp

    m2 = re.match(r"^(\d{4})[-/.](\d{2})$", s)
    if m2:
        return f"{m2.group(1)}{m2.group(2)}", f"{m2.group(1)}-{m2.group(2)}"

    m3 = re.match(r"^(\d{4})$", s)
    if m3:
        return m3.group(1), m3.group(1)

    digits = re.sub(r"\D", "", s)
    if len(digits) in (4, 6, 8):
        return digits, raw.strip()
    return None, raw.strip()


def compute_target_date_plus_days(date_str: str | None, days: int = 15) -> Optional[str]:
    """Compute awareness_date + N days formatted as YYYY/MM/DD."""
    if not date_str:
        return None
    digits = re.sub(r"\D", "", date_str)
    if len(digits) != 8:
        return None
    try:
        dt = datetime.strptime(digits, "%Y%m%d") + timedelta(days=days)
        return dt.strftime("%Y/%m/%d")
    except ValueError:
        return None


def map_route_to_e2b_code(route_text: str | None) -> Optional[str]:
    if not route_text:
        return None
    low = route_text.lower()
    for key, code in ROUTE_E2B_CODE_MAP.items():
        if key in low:
            return code
    return None


def format_institution_with_hash(raw: str | None) -> Optional[str]:
    """Format `00대학교 00병원/016` -> `00대학교 00병원/#016` (idempotent if `#` already present)."""
    if not raw:
        return None
    s = raw.strip()
    if "/" in s:
        left, right = s.rsplit("/", 1)
        right = right.strip()
        if right and not right.startswith("#"):
            return f"{left.strip()}/#{right}"
    return s


def lookup_known_substances(product_name: str | None) -> list[DrugSubstance]:
    if not product_name:
        return []
    low = product_name.lower().replace(" ", "")
    for key, subs in KNOWN_KR_SUBSTANCE_MAP.items():
        if key in low:
            return [DrugSubstance(substance_name=sub) for sub in subs]
    return []


def _normalize_drug_name(raw: str) -> str:
    s = raw.replace("▾", "").strip()
    s = re.sub(r"\s*®\s*", "®", s)
    s = re.sub(r"(\d+)\s*/\s*(\d+)", r"\1/\2", s)
    # Collapse narrow-column wrapped Hangul tokens inside Korean drug names (e.g., 유한 메 트포르 민 서방 정)
    tokens = s.split()
    merged: list[str] = []
    for tok in tokens:
        if (
            merged
            and re.fullmatch(r"[가-힣®]+", tok)
            and re.fullmatch(r"[가-힣®]+", merged[-1])
        ):
            merged[-1] = merged[-1] + tok
        else:
            merged.append(tok)
    s = " ".join(merged)
    s = re.sub(r"(\d+)\s+(mg|mcg|g|mL|ml)\b", r"\1\2", s)
    return s.strip()


def _parse_kv_from_tables(tables: list[list[list[str]]]) -> dict[str, str]:
    """Extract key-value pairs from label/value CDMS layout tables."""
    kv: dict[str, str] = {}
    for tbl in tables:
        for row in tbl:
            non_empty = [c for c in row if c]
            if len(non_empty) == 2:
                kv[non_empty[0]] = non_empty[1]
            elif len(non_empty) == 4:
                kv[non_empty[0]] = non_empty[1]
                kv[non_empty[2]] = non_empty[3]
            elif len(row) >= 2:
                # Scan adjacent pairs
                for i in range(0, len(row) - 1):
                    k = row[i].strip()
                    v = row[i + 1].strip()
                    if k and v and k not in kv and len(k) < 40:
                        kv[k] = v
    return kv


def parse_cdms_9block_saer(
    pages: list[ExtractedPage],
    filename: str = "",
) -> tuple[E2BR3Data, MedicalAssessment, CaseNarratives]:
    """Deterministically parse the 9-block Korean CDMS SAER PDF into structured models."""
    all_tables = [tbl for p in pages for tbl in p.tables]
    full_text = "\n".join(p.text for p in pages)
    kv = _parse_kv_from_tables(all_tables)

    # --- A. 연구 정보 ---
    protocol_no = None
    for k, v in kv.items():
        if "연구 계획서 번호" in k or "Protocol No." in k:
            protocol_no = v.strip()
            break
    if not protocol_no:
        m = re.search(r"연구\s*계획서\s*번호.*?\n([A-Z0-9_-]{4,})", full_text)
        if m:
            protocol_no = m.group(1).strip()

    study_drug_header = None
    institution_raw = None
    for k, v in kv.items():
        if "연구 의약품" in k:
            study_drug_header = v.strip()
        if "기관명/No." in k:
            institution_raw = v.strip()

    institution_fmt = format_institution_with_hash(institution_raw)
    site_id = None
    if institution_raw and "/" in institution_raw:
        site_id = institution_raw.rsplit("/", 1)[1].strip().lstrip("#")

    # --- B. 보고서 정보 ---
    report_category = "followup" if "◉ 추적보고" in full_text else "initial"
    followup_num = None
    if report_category == "followup":
        fm = re.search(r"F/U\s*#\s*(\d+)", full_text)
        if fm:
            followup_num = fm.group(1)

    inv_aware_raw = None
    management_no = None
    for k, v in kv.items():
        if "발생인지일" in k:
            inv_aware_raw = v.strip()
        if "의뢰자 관리번호" in k:
            management_no = v.strip()

    inv_aware_e2b, inv_aware_disp = normalize_partial_date(inv_aware_raw)

    # Try extracting AE sequence number from filename or management_no
    ae_seq = "00"
    fn_match = re.search(r"_(\d{2})_\d+\(", filename)
    if fn_match:
        ae_seq = fn_match.group(1)

    # --- C. 환자 정보 ---
    subject_no = None
    subject_initials = None
    dob_raw_in = None
    age_val: Optional[float] = None
    height_val: Optional[float] = None
    weight_val: Optional[float] = None
    sex_code: Optional[str] = None

    for k, v in kv.items():
        if "연구대상자 번호" in k:
            subject_no = v.strip()
        elif "이름(이니셜로 작성)" in k or "이니셜" in k:
            if not subject_initials:
                subject_initials = v.strip()
        elif "생년월일" in k:
            dob_raw_in = v.strip()
        elif "발생당시 나이" in k or k == "나이":
            am = re.search(r"(\d+(?:\.\d+)?)", v)
            if am:
                age_val = float(am.group(1))
        elif k.strip() == "키":
            hm = re.search(r"(\d+(?:\.\d+)?)", v)
            if hm:
                height_val = float(hm.group(1))
        elif k.strip() == "체중":
            wm = re.search(r"(\d+(?:\.\d+)?)", v)
            if wm:
                weight_val = float(wm.group(1))

    if "◉ 남" in full_text:
        sex_code = "1"
    elif "◉ 여" in full_text:
        sex_code = "2"

    dob_e2b, dob_disp = normalize_partial_date(dob_raw_in)
    patient_id_display = (
        f"{subject_no} / {subject_initials}"
        if subject_no and subject_initials
        else (subject_no or subject_initials)
    )

    # --- D. 환자 병력 ---
    medical_history: list[MedicalHistoryItem] = []
    for tbl in all_tables:
        header_row_idx = next(
            (i for i, r in enumerate(tbl) if any("질환명" in c for c in r)),
            None,
        )
        if header_row_idx is None:
            continue
        for row in tbl[header_row_idx + 1 :]:
            # Skip blank rows without a condition name
            if len(row) < 3:
                continue
            cond_cell = row[1].strip() if len(row) > 1 else ""
            if not cond_cell or cond_cell in ("◉ 현병력", "○ 과거병력"):
                continue
            ko, en = split_bilingual_term(cond_cell)
            if ko:
                ko = _collapse_wrapped_korean_tokens(ko)
            if en:
                en = _collapse_wrapped_english_tokens(en)
            start_raw = row[2].strip() if len(row) > 2 else ""
            end_raw = row[3].strip() if len(row) > 3 else ""
            status_cell = row[4].strip() if len(row) > 4 else ""
            detail_cell = row[5].strip() if len(row) > 5 else ""

            st_e2b, st_disp = normalize_partial_date(start_raw)
            en_e2b, en_disp = normalize_partial_date(end_raw)
            continuing = True if "◉ 현병력" in status_cell else (False if "◉ 과거병력" in status_cell else None)

            medical_history.append(
                MedicalHistoryItem(
                    id=f"mh-{len(medical_history) + 1}",
                    condition_verbatim=cond_cell,
                    condition_ko=ko,
                    condition_en=en,
                    meddra_pt_name=en,
                    meddra_llt_name=en,
                    start_date=st_e2b,
                    start_date_raw=st_disp,
                    end_date=en_e2b,
                    end_date_raw=en_disp,
                    continuing=continuing,
                    comment=detail_cell or None,
                )
            )

    # --- E. 이상사례 정보 ---
    ae_verbatim = None
    ae_start_raw = None
    ae_end_raw = None
    ae_detail_text = ""

    for k, v in kv.items():
        if "이상사례명" in k and not ae_verbatim:
            ae_verbatim = v.strip()
        elif "증상 발현일" in k:
            ae_start_raw = v.strip()
        elif "증상 종료일" in k:
            ae_end_raw = v.strip()
        elif "이상사례 상세 내용" in k:
            ae_detail_text = v.strip()

    if not ae_detail_text:
        dm = re.search(r"이상사례\s*상세\s*내용[^\n]*\n(.*?)(?:F\.\s*검사치|$)", full_text, flags=re.DOTALL)
        if dm:
            ae_detail_text = " ".join(dm.group(1).split())

    ae_ko, ae_en = split_bilingual_term(ae_verbatim)
    ae_start_e2b, ae_start_disp = normalize_partial_date(ae_start_raw)
    ae_end_e2b, ae_end_disp = normalize_partial_date(ae_end_raw)

    # Seriousness 6 checkboxes (☑ vs ☐)
    seriousness = SeriousnessCriteria(
        death="☑ 사망을 초래한 경우" in full_text,
        life_threatening="☑ 생명을 위협하는 경우" in full_text,
        hospitalization="☑ 입원 또는 입원 기간의 연장이 필요한 경우" in full_text,
        disability="☑ 지속적 또는 중대한 장애나 기능 저하를 초래하는 경우" in full_text,
        congenital_anomaly="☑ 선천적 기형 또는 이상을 초래하는 경우" in full_text,
        other_medically_important="☑ 위의 사례 외에 약물 의존성" in full_text,
    )

    # Severity
    severity_grade = None
    for sev_kr, sev_en in [("경증", "Mild (경증)"), ("중등증", "Moderate (중등증)"), ("중증", "Severe (중증)")]:
        if f"◉ {sev_kr}" in full_text:
            severity_grade = sev_en
            break

    # Outcome
    outcome_code = None
    for out_kr, code in OUTCOME_KR_MAP.items():
        if f"◉ {out_kr}" in full_text:
            outcome_code = code
            break

    # Investigator Causality (WHO-UMC + Binary)
    inv_who_umc = None
    inv_binary = None
    for kr_lbl, (who_lbl, bin_lbl) in CAUSALITY_KR_MAP.items():
        if f"◉ {kr_lbl}" in full_text:
            inv_who_umc = who_lbl
            inv_binary = bin_lbl
            break

    # Extract Investigator Opinion sentence from ae_detail_text if present
    investigator_opinion = None
    if ae_detail_text:
        op_m = re.search(r"(해당\s*SAE.*$)", ae_detail_text)
        if op_m:
            investigator_opinion = op_m.group(1).strip()

    # Build chronological timeline bullets from detail text / dates
    timeline_bullets: list[str] = []
    if ae_detail_text:
        sentences = [s.strip() for s in re.split(r"(?<=[.다함음])\s+", ae_detail_text) if s.strip()]
        for sent in sentences:
            if investigator_opinion and sent in investigator_opinion:
                continue
            date_m = re.search(r"(\d{4}-\d{2}-\d{2})", sent)
            if date_m:
                timeline_bullets.append(f"{date_m.group(1)}: {sent}")
            else:
                timeline_bullets.append(sent)

    reaction = ReactionItem(
        id="ae-1",
        e_i_1_1a_verbatim_term=ae_verbatim,
        term_ko=ae_ko,
        term_en=ae_en,
        e_i_1_1b_language="ko",
        e_i_3_2_seriousness=seriousness,
        e_i_4_start_date=ae_start_e2b,
        e_i_5_end_date=ae_end_e2b,
        e_i_7_outcome=outcome_code,  # type: ignore[arg-type]
        e_i_8_medical_confirmation=True,
        severity_grade=severity_grade,
        investigator_causality_who_umc=inv_who_umc,
        investigator_causality_binary=inv_binary,  # type: ignore[arg-type]
        clinical_course_timeline=timeline_bullets,
        investigator_opinion=investigator_opinion,
    )
    if ae_en:
        reaction.meddra.selected_pt_name = ae_en
        reaction.meddra.selected_llt_name = ae_en

    # --- F. 검사치 (sorted ascending by test date) ---
    labs: list[TestResultItem] = []
    for tbl in all_tables:
        header_idx = next((i for i, r in enumerate(tbl) if any("검사항목" in c for c in r)), None)
        if header_idx is None:
            continue
        for row in tbl[header_idx + 1 :]:
            if len(row) < 4:
                continue
            test_date_raw = row[1].strip()
            test_name = row[2].strip()
            result_raw = row[3].strip()
            detail_raw = row[4].strip() if len(row) > 4 else ""
            if not test_name:
                continue

            td_e2b, _ = normalize_partial_date(test_date_raw)

            # Parse `17.3(ng/mL)` -> value='17.3', unit='ng/mL'
            res_val = None
            res_unit = None
            res_unstructured = None
            m_val = re.match(r"^([\d.]+)\s*\(([^)]+)\)$", result_raw)
            if m_val:
                res_val = m_val.group(1)
                res_unit = m_val.group(2).strip()
            elif result_raw and result_raw != "-":
                if re.fullmatch(r"[\d.]+", result_raw):
                    res_val = result_raw
                else:
                    res_unstructured = result_raw
            else:
                res_unstructured = "-"

            # Parse normal range like `0-3.61` vs qualitative comments like `Insignificant stenosis`
            norm_low = None
            norm_high = None
            comments = None
            m_rng = re.match(r"^([\d.]+)\s*[-~]\s*([\d.]+)$", detail_raw)
            if m_rng:
                norm_low = m_rng.group(1)
                norm_high = m_rng.group(2)
            elif detail_raw:
                comments = detail_raw
                if res_unstructured == "-":
                    res_unstructured = detail_raw

            labs.append(
                TestResultItem(
                    id=f"lab-{len(labs) + 1}",
                    f_r_1_test_date=td_e2b,
                    f_r_2_1_test_name=test_name,
                    f_r_3_2_result_value=res_val,
                    f_r_3_3_result_unit=res_unit,
                    f_r_3_4_unstructured_result=res_unstructured,
                    f_r_4_normal_low=norm_low,
                    f_r_5_normal_high=norm_high,
                    f_r_6_comments=comments,
                )
            )

    # Sort labs ascending by test date (2nd spec requirement)
    labs.sort(key=lambda lb: (lb.f_r_1_test_date or "99999999", lb.f_r_2_1_test_name or ""))
    for i, lb in enumerate(labs, start=1):
        lb.id = f"lab-{i}"

    # --- G. 의약품등 정보 & H. 병용약물 정보 (active rows only) ---
    drugs: list[DrugItem] = []

    for tbl in all_tables:
        # Detect G. 의약품등 정보 table (has '재투여' in header)
        g_header = next((i for i, r in enumerate(tbl) if any("재투여" in c for c in r)), None)
        if g_header is not None:
            for row in tbl[g_header + 1 :]:
                if len(row) < 10:
                    continue
                prod_raw = row[1].strip()
                if not prod_raw:
                    continue
                prod_name = _normalize_drug_name(prod_raw)
                role_txt = _collapse_wrapped_korean_tokens(row[2])
                char_code = "1" if "의심" in role_txt else "2"
                ind_ko = _collapse_wrapped_korean_tokens(row[3])
                dose_raw = row[4].strip()
                freq_raw = row[5].strip()
                st_e2b, _ = normalize_partial_date(row[6])
                en_e2b, _ = normalize_partial_date(row[7])
                ongoing = "☑" in row[8]
                route_raw = _collapse_wrapped_korean_tokens(row[9]).replace("(P O)", "(PO)")
                action_raw = _collapse_wrapped_english_tokens(row[10]) if len(row) > 10 else ""
                rechallenge_raw = row[11].replace("▾", "").strip() if len(row) > 11 else None

                action_code = None
                if "4." in action_raw or "유지" in action_raw or "not changed" in action_raw.lower():
                    action_code = "4"
                elif "1." in action_raw or "중단" in action_raw or "withdrawn" in action_raw.lower():
                    action_code = "1"
                elif "2." in action_raw or "감량" in action_raw:
                    action_code = "2"
                elif "3." in action_raw or "증량" in action_raw:
                    action_code = "3"
                elif "해당" in action_raw:
                    action_code = "9"

                # Split dose value/unit e.g. `1정`
                dm = re.match(r"^([\d.]+)\s*(.*)$", dose_raw)
                dose_val = dm.group(1) if dm else dose_raw
                dose_unit = dm.group(2).strip() if dm else None

                # Map 1일 1회 -> QD for concise MRR display if applicable
                freq_norm = "QD" if freq_raw in ("1일 1회", "1일1회") else freq_raw

                drugs.append(
                    DrugItem(
                        id=f"drug-{len(drugs) + 1}",
                        g_k_1_characterization=char_code,  # type: ignore[arg-type]
                        g_k_2_2_medicinal_product_name=prod_name,
                        g_k_2_3_r_substances=lookup_known_substances(prod_name),
                        g_k_4_r_dosage=[
                            DrugDosage(
                                dose_value=dose_val or None,
                                dose_unit=dose_unit or None,
                                frequency_text=freq_norm or None,
                                start_date=st_e2b,
                                end_date=en_e2b,
                                ongoing=ongoing,
                                route=route_raw or None,
                                route_e2b_code=map_route_to_e2b_code(route_raw),
                                dosage_text=f"{dose_raw} {freq_raw}".strip() or None,
                            )
                        ],
                        g_k_7_r_indications=[
                            DrugIndication(
                                verbatim=ind_ko or None,
                                indication_ko=ind_ko or None,
                            )
                        ]
                        if ind_ko
                        else [],
                        g_k_8_action_taken=action_code,  # type: ignore[arg-type]
                        rechallenge_result=rechallenge_raw or None,
                        g_k_9_i_drug_reaction_matrix=[
                            DrugReactionAssessment(
                                reaction_id="ae-1",
                                rechallenge_result=rechallenge_raw or None,
                                reporter_causality=inv_who_umc,
                                company_causality_who_umc=inv_who_umc,
                                company_causality_binary=(inv_binary if inv_binary in ("Related", "Not Related") else None),
                            )
                        ],
                    )
                )
            continue

        # Detect H. 병용약물 정보 table (has '단위' and '투여목' / '투여경로' without '재투여')
        h_header = next(
            (i for i, r in enumerate(tbl) if any("단위" in c for c in r) and any("의약품" in c for c in r)),
            None,
        )
        if h_header is not None:
            for row in tbl[h_header + 1 :]:
                if len(row) < 11:
                    continue
                prod_raw = row[1].strip()
                if not prod_raw:
                    continue
                prod_name = _normalize_drug_name(prod_raw)
                ind_ko, ind_en = clean_concomitant_indication(row[3])
                dose_val = row[4].strip() or None
                dose_unit = row[5].strip() or None
                freq_raw = _collapse_wrapped_english_tokens(row[6])
                st_e2b, _ = normalize_partial_date(row[7])
                en_e2b, _ = normalize_partial_date(row[8])
                ongoing = "☑" in row[9]
                route_raw = _collapse_wrapped_english_tokens(row[10])
                action_raw = row[11].replace("▾", "").strip() if len(row) > 11 else ""
                action_code = "9" if "해당" in action_raw else ("4" if "유지" in action_raw else None)

                drugs.append(
                    DrugItem(
                        id=f"drug-{len(drugs) + 1}",
                        g_k_1_characterization="2",
                        g_k_2_2_medicinal_product_name=prod_name,
                        g_k_2_3_r_substances=lookup_known_substances(prod_name),
                        g_k_4_r_dosage=[
                            DrugDosage(
                                dose_value=dose_val,
                                dose_unit=dose_unit,
                                frequency_text=freq_raw or None,
                                start_date=st_e2b,
                                end_date=en_e2b,
                                ongoing=ongoing,
                                route=route_raw or None,
                                route_e2b_code=map_route_to_e2b_code(route_raw),
                                dosage_text=f"{dose_val or ''}{dose_unit or ''} {freq_raw}".strip() or None,
                            )
                        ],
                        g_k_7_r_indications=[
                            DrugIndication(
                                verbatim=ind_ko or ind_en,
                                indication_ko=ind_ko,
                                indication_en=ind_en,
                                meddra_pt_name=ind_en,
                            )
                        ]
                        if (ind_ko or ind_en)
                        else [],
                        g_k_8_action_taken=action_code,  # type: ignore[arg-type]
                    )
                )

    # --- 연구책임자 서명 ---
    pi_name = None
    pi_tel = None
    pi_email = None
    for tbl in all_tables:
        if any(any("연구책임자" in c for c in r) for r in tbl):
            for r in tbl:
                non_empty = [c for c in r if c]
                if len(non_empty) >= 2 and "연구책임자 이름" in non_empty[0]:
                    pi_name = non_empty[1]
                for idx_c, c in enumerate(r):
                    if c == "Tel." and idx_c + 1 < len(r) and r[idx_c + 1]:
                        pi_tel = r[idx_c + 1].replace(" ", "")
                    if c.lower() == "e-mail" and idx_c + 1 < len(r) and r[idx_c + 1]:
                        pi_email = r[idx_c + 1].replace(" ", "")

    reporters = [
        ReporterInfo(
            id="rep-1",
            c_2_r_1_4_family_name=pi_name,
            c_2_r_2_1_organization=institution_fmt or institution_raw,
            c_2_r_3_country_code="KR",
            c_2_r_4_qualification="1",
            c_2_r_5_primary_source_for_regulatory=True,
            phone=pi_tel,
            email=pi_email,
        )
    ]

    # Build E2BR3Data
    sender_case_id = management_no or (f"{protocol_no}_{subject_no or 'SUBJ'}_{ae_seq}_0" if protocol_no else None)
    e2b = E2BR3Data(
        safety_report=SafetyReportInfo(
            c_1_1_sender_case_id=sender_case_id,
            c_1_2_creation_date=datetime.now().strftime("%Y%m%d"),
            c_1_3_report_type="2" if protocol_no else "1",
            c_1_4_first_received_date=inv_aware_e2b,
            c_1_5_most_recent_info_date=inv_aware_e2b,
            c_1_7_expedited_criteria=seriousness.any_serious(),
            c_1_8_1_worldwide_unique_case_id=sender_case_id,
            report_source="solicited" if protocol_no else "unsolicited",
            report_category=report_category,  # type: ignore[arg-type]
            followup_number=followup_num,
            investigator_awareness_date=inv_aware_disp,
            sponsor_awareness_date=inv_aware_disp,
            management_no=management_no,
            ae_sequence_no=ae_seq,
            sender_organization="ILDONG",
            receiver_organization="MFDS",
        ),
        study=StudyInfo(
            c_5_3_sponsor_study_number=protocol_no,
            c_5_4_study_type="3" if protocol_no else None,
            institution_name_no=institution_fmt,
            site_id=site_id,
            subject_id=subject_no,
            subject_initials=subject_initials,
            principal_investigator=pi_name,
        ),
        reporters=reporters,
        patient=PatientInfo(
            d_1_patient_id=patient_id_display,
            d_2_1_birth_date=dob_e2b,
            d_2_1_birth_date_raw=dob_disp,
            d_2_2a_age_value=age_val,
            d_2_2b_age_unit="a",
            d_3_body_weight_kg=weight_val,
            d_4_height_cm=height_val,
            d_5_sex=sex_code,  # type: ignore[arg-type]
            d_7_1_r_medical_history=medical_history,
        ),
        reactions=[reaction],
        tests_and_procedures=labs,
        drugs=drugs,
    )

    # Pre-populate MedicalAssessment (including +15 day Reporting Timeline & Section B prefill)
    target_15d = compute_target_date_plus_days(inv_aware_e2b, 15)
    suspect_name = drugs[0].g_k_2_2_medicinal_product_name if drugs else (study_drug_header or "의심약물")
    assessment = MedicalAssessment(
        seriousness=SeriousnessAssessment(
            is_serious=seriousness.any_serious(),
            criteria=seriousness.active_labels(),
            rationale=(
                f"{ae_en or ae_verbatim}은(는) {', '.join(seriousness.active_labels())} 기준에 해당하여 중대한 이상사례(SAE)로 평가됨."
                if seriousness.any_serious()
                else "보고된 중대성 기준 없음."
            ),
        ),
        relatedness=RelatednessAssessment(
            primary_scale="WHO-UMC",
            who_umc_category=inv_who_umc,  # type: ignore[arg-type]
            binary_category=(inv_binary if inv_binary in ("Related", "Not Related") else None),
            rationale="",
        ),
        expectedness=ExpectednessAssessment(
            category="Undetermined",
            reference_type="Product Information",
            reference_document=f"{suspect_name} 최신 허가사항 (Product Information) 확인 필요",
            rationale=f"본 SAE의 예측성(Expectedness)은 {suspect_name} 최신 허가사항을 참고하여 검토자가 최종 확정해야 함.",
        ),
        reporting_timeline=ReportingTimeline(
            regulatory_applicable=True,
            regulatory_agency="MFDS",
            timeline_type="15_days",
            target_date_15d=target_15d,
        ),
        section_b_review=SectionBMedicalReview(
            who_umc_category=inv_who_umc,  # type: ignore[arg-type]
            binary_category=(inv_binary if inv_binary in ("Related", "Not Related") else None),
            expectedness=None,
            followup_required=False,
            comments="",
        ),
    )

    # Initial deterministic EN/KO narrative draft (enriched by LLM if available)
    sex_ko = "여성" if sex_code == "2" else ("남성" if sex_code == "1" else "성별 미기재")
    sex_en = "female" if sex_code == "2" else ("male" if sex_code == "1" else "unspecified-sex")
    age_ko = f"만 {int(age_val)}세" if age_val is not None else "연령 미기재"
    age_en = f"{int(age_val)}-year-old" if age_val is not None else "age-unreported"
    mh_ko_list = ", ".join(m.condition_ko or m.condition_verbatim or "" for m in medical_history) or "특이 병력 미기재"
    mh_en_list = ", ".join(m.condition_en or m.condition_ko or "" for m in medical_history) or "none reported"

    narratives = CaseNarratives(
        h_1_case_narrative_en=(
            f"This solicited post-marketing/observational study ({protocol_no or 'N/A'}) serious adverse event "
            f"report received from a physician concerns a {age_en} {sex_en} patient (Subject {subject_no or 'N/A'}, "
            f"height {height_val or 'N/A'} cm, weight {weight_val or 'N/A'} kg) with medical history of {mh_en_list}. "
            f"The patient initiated suspect product {suspect_name} and experienced {ae_en or ae_verbatim or 'an adverse event'} "
            f"on {ae_start_disp or 'unknown date'}, resulting in hospitalization. "
            f"The event resolved on {ae_end_disp or 'unknown date'} without discontinuation of the suspect drug. "
            f"Investigator causality assessment: {inv_who_umc or 'Not assessed'} ({inv_binary or 'N/A'})."
        ),
        case_narrative_ko=(
            f"본 증례는 관찰연구({protocol_no or '미기재'})에서 연구책임자가 보고한 중대한 이상사례(SAE)로, "
            f"{mh_ko_list} 병력이 있는 {age_ko} {sex_ko} 대상자(신장 {height_val or '미기재'} cm, 체중 {weight_val or '미기재'} kg)에서 "
            f"{suspect_name} 투여 중 {ae_start_disp or '미기재'}에 {ae_ko or ae_en or '이상사례'}({ae_en or ''})이 발생하여 입원 치료를 받은 사례입니다. "
            f"{ae_detail_text}"
        ).strip(),
        h_2_reporter_comments=investigator_opinion,
        h_4_sender_comments=None,
    )

    return e2b, assessment, narratives
