"""Header-driven parser for Korean CDMS / EDC SAE Report PDFs (supports multiple EDC layouts).

Key improvements (4th-spec multi-EDC robustness):
1. NEVER assumes fixed column indices — resolves every table column dynamically
   by header label (handles tables with or without a `No.` column, merged headers,
   `[의약품등 정보_의심]`, `[의약품등 정보_병용]`, `G. 의약품등 정보`, `H. 병용약물 정보`, etc.).
2. Carries active table headers across multi-page continuations (handles 88+
   concomitant medication rows spanning many pages cleanly).
3. Recognizes EDC metadata label variations:
   - Institution: `기관명/No.`, `기관명`, `실시기관명` -> Study & Reporter organization
   - Investigator/Reporter: `연구책임자 이름`, `조사자`, `조사자명`, `연구책임자`
   - Subject ID: `Subject No.`, `연구대상자 번호`, `대상자번호`
4. Whitespace-tolerant seriousness checkbox matching (`입원 기간` vs `입원기간`,
   `☑`/`■`/`✔`/`✓`/`●`/`◉`, plus adjacent checkbox table columns).
5. Dynamic header-driven Lab (`검사일`, `검사항목`, `검사결과(단위)`, `상세내용`)
   and Medical History (`질환명`/`병력명`, `시작일`/`진단일`, `종료일`, `현병력`/`과거병력`).
6. Removes narrow-column Korean wrap spaces inside product & active substance names.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional

from app.schemas.assessment import (
    ExpectednessAssessment,
    MedicalAssessment,
    RelatednessAssessment,
    ReportingTimeline,
    SectionBMedicalReview,
    SeriousnessAssessment,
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
    "inhalation": "055",
    "흡입": "055",
}

from app.services.causality_assessment import build_suspect_assessment, detect_assessment_method  # noqa: E402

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
    "회복 중": "2",
    "회복되지 않음": "3",
    "미회복": "3",
    "후유증을 동반한 회복": "4",
    "사망": "5",
    "알 수 없음": "0",
    "모름": "0",
}

CHECKED_SYMBOLS = ("☑", "■", "✔", "✓", "●", "◉")


def _compact(text: str | None) -> str:
    """Remove all whitespace and lowercase for resilient Korean/English header matching."""
    if not text:
        return ""
    return re.sub(r"\s+", "", text).lower()


def is_cdms_9block_saer(pages: list[ExtractedPage]) -> bool:
    """Detect whether the parsed PDF is a Korean CDMS / EDC SAE Report."""
    joined = "\n".join(p.text for p in pages)
    markers = [
        "연구 정보",
        "과제 정보",
        "보고서 정보",
        "환자 정보",
        "대상자 정보",
        "이상사례 정보",
        "의약품등 정보",
        "병용약물",
        "검사치",
    ]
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
    text = text.replace("▾", "").strip()
    if re.search(r"[가-힣]", text):
        return text, None
    return None, text or None


def _collapse_wrapped_korean_tokens(text: str) -> str:
    tokens = text.split()
    if not tokens:
        return ""
    result: list[str] = []
    for tok in tokens:
        if (
            result
            and re.fullmatch(r"[가-힣0-9®]+", tok)
            and re.fullmatch(r"[가-힣0-9®]+", result[-1])
            and (len(tok) <= 2 or len(result[-1]) <= 2)
        ):
            if re.fullmatch(r"\d+형", result[-1]):
                result.append(tok)
            else:
                result[-1] = result[-1] + tok
        else:
            result.append(tok)
    return " ".join(result).strip()


def _collapse_wrapped_english_tokens(text: str) -> str:
    s = re.sub(r"\bAngin\s+a\b", "Angina", text)
    s = re.sub(r"\bpect\s+oris\b", "pectoris", s)
    s = re.sub(r"\bdiab\s+etes\b", "diabetes", s)
    s = re.sub(r"\bmellit\s+us\b", "mellitus", s)
    s = re.sub(r"\bOste\s+oporo\s+sis\b", "Osteoporosis", s)
    s = re.sub(r"\bIntrav\s+enous\b", "Intravenous", s)
    s = re.sub(r"\bMo\s+nth\b", "Month", s)
    s = re.sub(r"\bnot\s+cha\s+nged\b", "not changed", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_concomitant_indication(raw: str | None) -> tuple[Optional[str], Optional[str]]:
    """Clean `병력(4^협심증[[Angina pectoris]])` -> ('협심증', 'Angina pectoris')."""
    if not raw:
        return None, None
    text = re.sub(r"\s+", " ", raw).strip()
    m = re.match(r"^(?:병력|이상사례)\s*\(\s*\d+\^\s*(.*)\)\s*$", text)
    if m:
        text = m.group(1).strip()
    else:
        text = re.sub(r"^(?:병력|이상사례)\s*\(\s*\d+\^\s*", "", text).rstrip(")")
    ko, en = split_bilingual_term(text)
    if ko:
        ko = _collapse_wrapped_korean_tokens(ko)
    if en:
        en = _collapse_wrapped_english_tokens(en)
    return ko, en


def normalize_partial_date(raw: str | None) -> tuple[Optional[str], Optional[str]]:
    """Return (e2b_date_yyyymmdd_or_partial, raw_display_date)."""
    if not raw:
        return None, None
    s = re.sub(r"\s+", "", raw.strip())
    if not s or s in ("-", "NA", "N/A", "미기재"):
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


def clean_substance_name(raw: str | None) -> Optional[str]:
    """Remove stray PDF line-wrap spaces inside Korean/ingredient substance names."""
    if not raw:
        return None
    s = raw.replace("▾", "").strip()
    # If Hangul-dominant, remove all spaces per user rule ('성분명은 띄어쓰기 없이')
    if re.search(r"[가-힣]", s) and not re.search(r"[A-Za-z]{4,}", s):
        return re.sub(r"\s+", "", s)
    return re.sub(r"\s+", " ", s).strip() or None


def _normalize_drug_name(raw: str) -> str:
    s = raw.replace("▾", "").strip()
    s = re.sub(r"\s*®\s*", "®", s)
    s = re.sub(r"(\d+)\s*/\s*(\d+)", r"\1/\2", s)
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


def _extract_product_and_paren_substance(raw_prod: str) -> tuple[str, list[DrugSubstance]]:
    """Extract product name and any parenthesized/bracketed active substance without stray spaces."""
    norm = _normalize_drug_name(raw_prod)
    substances = lookup_known_substances(norm)
    # Check if product cell explicitly includes `(성분명)` or `[성분명]`, e.g., `제품명(아토르바스타틴) 10mg`
    for m in re.finditer(r"[\(\[]([^\(\)\[\]]{2,})[\)\]]", norm):
        inner = m.group(1).strip()
        if re.fullmatch(r"[\d.,/\s%]+(?:mg|mcg|g|mL|ml|IU|U|정|캡슐|주|병|포)?", inner, flags=re.IGNORECASE):
            continue
        for part in re.split(r"[,/+]", inner):
            cand = clean_substance_name(part)
            if cand and not any((s.substance_name or "").lower() == cand.lower() for s in substances):
                substances.append(DrugSubstance(substance_name=cand))
    return norm, substances


def _find_col(headers: list[str], patterns: list[str], *, exclude: list[str] | None = None) -> Optional[int]:
    """Find column index matching any compact keyword pattern in header cells."""
    exc = [e.lower() for e in (exclude or [])]
    for idx, h in enumerate(headers):
        hc = _compact(h)
        if not hc:
            continue
        if any(e in hc for e in exc):
            continue
        for pat in patterns:
            if pat.lower() in hc:
                return idx
    return None


def _cell(row: list[str], idx: Optional[int]) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return row[idx].strip()


def _parse_action_taken(raw: str) -> Optional[str]:
    low = raw.lower()
    if "4." in raw or "유지" in raw or "not changed" in low or "변경없" in _compact(raw):
        return "4"
    if "1." in raw or "중단" in raw or "withdrawn" in low:
        return "1"
    if "2." in raw or "감량" in raw or "reduced" in low:
        return "2"
    if "3." in raw or "증량" in raw or "increased" in low:
        return "3"
    if "해당없" in _compact(raw) or "not applicable" in low or "n/a" in low:
        return "9"
    if "모름" in raw or "unknown" in low:
        return "0"
    return None


def _parse_kv_from_tables(tables: list[list[list[str]]]) -> dict[str, str]:
    kv: dict[str, str] = {}
    for tbl in tables:
        for row in tbl:
            non_empty = [c.strip() for c in row if c and c.strip()]
            if len(non_empty) == 2:
                kv.setdefault(non_empty[0], non_empty[1])
            elif len(non_empty) == 4:
                kv.setdefault(non_empty[0], non_empty[1])
                kv.setdefault(non_empty[2], non_empty[3])
            elif len(non_empty) == 6:
                kv.setdefault(non_empty[0], non_empty[1])
                kv.setdefault(non_empty[2], non_empty[3])
                kv.setdefault(non_empty[4], non_empty[5])
            elif len(row) >= 2:
                for i in range(0, len(row) - 1):
                    k = row[i].strip()
                    v = row[i + 1].strip()
                    if k and v and k not in kv and len(k) < 45:
                        kv[k] = v
    return kv


def _find_kv(kv: dict[str, str], keys: list[str]) -> Optional[str]:
    for want in keys:
        wc = _compact(want)
        for k, v in kv.items():
            if wc in _compact(k) and v.strip():
                return v.strip()
    return None


def _check_seriousness_text(full_text: str, all_tables: list[list[list[str]]]) -> SeriousnessCriteria:
    """Detect all 6 ICH seriousness checkboxes without bleeding across adjacent criteria."""
    sym = r"[☑■✔✓●◉]"
    any_box = r"[☐□○☑■✔✓●◉]"

    def matched(pattern: str) -> bool:
        # 대안(|)이 포함된 패턴이 접두 체크 기호 조건을 우회하지 않도록 반드시 그룹으로 묶는다.
        pattern = f"(?:{pattern})"
        # Strict inline match: checked symbol directly precedes this criterion with NO intervening box symbol
        if re.search(rf"{sym}\s*[^☐□○☑■✔✓●◉\n]{{0,12}}{pattern}", full_text):
            return True
        # Table-cell match for split checkbox/label columns: e.g., ["☑", "입원 또는 입원기간..."]
        for tbl in all_tables:
            for row in tbl:
                for idx, cell in enumerate(row):
                    if not re.search(pattern, cell):
                        continue
                    # Case 1: Symbol is inside the same cell -> require strict no-intervening-box match
                    if re.search(any_box, cell):
                        if re.search(rf"{sym}\s*[^☐□○☑■✔✓●◉\n]{{0,12}}{pattern}", cell):
                            return True
                        continue
                    # Case 2: Cell has NO box symbol at all -> inspect immediate neighbor cell only
                    neighbors: list[str] = []
                    if idx > 0:
                        neighbors.append(row[idx - 1].strip())
                    if idx + 1 < len(row):
                        neighbors.append(row[idx + 1].strip())
                    for nb in neighbors:
                        if any(s in nb for s in CHECKED_SYMBOLS) and "☐" not in nb:
                            return True
                        if _compact(nb) in ("y", "yes", "예", "v", "x", "checked"):
                            return True
        return False

    return SeriousnessCriteria(
        death=matched(r"사망을?\s*초래"),
        life_threatening=matched(r"생명을?\s*위협"),
        hospitalization=matched(r"입원\s*또는\s*입원\s*기간"),
        disability=matched(r"지속적\s*또는\s*중대한\s*장애"),
        congenital_anomaly=matched(r"선천적\s*기형"),
        other_medically_important=matched(r"의학적으\s*로\s*중요한|약물\s*의존성"),
    )


def _is_drug_header_row(row: list[str]) -> bool:
    joined = _compact(" ".join(row))
    has_name = any(k in joined for k in ("의약품명", "제품명", "약물명", "상품명"))
    has_meta = any(k in joined for k in ("투여량", "투여경로", "투여시작", "투여목적", "의심/병용", "투여횟수", "조치"))
    return has_name and has_meta


def _parse_drug_row_by_headers(
    row: list[str],
    headers: list[str],
    default_role: str,
    inv_who_umc: Optional[str],
    inv_binary: Optional[str],
    drug_index: int,
    assessment_method: Optional[str] = None,
) -> Optional[DrugItem]:
    col_prod = _find_col(headers, ["제품명", "의약품명", "약물명", "상품명"])
    col_sub = _find_col(headers, ["성분명"], exclude=["제품명", "의약품명"])
    col_role = _find_col(headers, ["의심/병용", "의심병용", "구분", "역할", "의심"])
    col_ind = _find_col(headers, ["투여목적", "적응증", "사용목적"])
    col_dose = _find_col(headers, ["1회투여량", "투여량", "1회용량", "용량"], exclude=["조치", "유지"])
    col_unit = _find_col(headers, ["단위"], exclude=["투여량", "포함"])
    col_freq = _find_col(headers, ["횟수", "빈도", "용법"])
    col_start = _find_col(headers, ["시작일", "투여시작"])
    col_end = _find_col(headers, ["종료일", "투여종료"])
    col_ongoing = _find_col(headers, ["투여중", "진행중", "계속"])
    col_route = _find_col(headers, ["투여경로", "경로"])
    col_action = _find_col(headers, ["조치"])
    col_rechal = _find_col(headers, ["재투여"])

    prod_raw = _cell(row, col_prod)
    if not prod_raw or _compact(prod_raw) in ("의심", "병용", "제품명", "의약품명", "no.", "no"):
        return None

    prod_name, substances = _extract_product_and_paren_substance(prod_raw)
    explicit_sub = clean_substance_name(_cell(row, col_sub))
    if explicit_sub and not any((s.substance_name or "").lower() == explicit_sub.lower() for s in substances):
        substances.insert(0, DrugSubstance(substance_name=explicit_sub))

    # Role: check explicit column first, then section default
    role_raw = _collapse_wrapped_korean_tokens(_cell(row, col_role))
    if "의심" in role_raw or "suspect" in role_raw.lower():
        char_code = "1"
    elif "병용" in role_raw or "concomitant" in role_raw.lower():
        char_code = "2"
    elif "상호작용" in role_raw or "interacting" in role_raw.lower():
        char_code = "3"
    else:
        char_code = default_role

    ind_raw = _cell(row, col_ind)
    ind_ko, ind_en = clean_concomitant_indication(ind_raw)

    dose_raw = _cell(row, col_dose)
    unit_raw = _cell(row, col_unit)
    freq_raw = _collapse_wrapped_english_tokens(_cell(row, col_freq))

    dose_val: Optional[str] = None
    dose_unit: Optional[str] = unit_raw or None
    if dose_raw:
        if dose_unit:
            dose_val = dose_raw
        else:
            dm = re.match(r"^([\d.]+)\s*(.*)$", dose_raw)
            if dm:
                dose_val = dm.group(1)
                dose_unit = dm.group(2).strip() or None
            else:
                dose_val = dose_raw

    freq_norm = "QD" if _compact(freq_raw) in ("1일1회",) else (freq_raw or None)
    dosage_parts = [p for p in [f"{dose_val or ''}{dose_unit or ''}".strip(), freq_raw] if p]
    dosage_text = " ".join(dosage_parts).strip() or None

    st_e2b, _ = normalize_partial_date(_cell(row, col_start))
    en_e2b, _ = normalize_partial_date(_cell(row, col_end))
    ongoing_cell = _cell(row, col_ongoing)
    ongoing = any(s in ongoing_cell for s in CHECKED_SYMBOLS) or _compact(ongoing_cell) in ("y", "yes", "예", "ongoing")

    route_raw = _collapse_wrapped_english_tokens(_collapse_wrapped_korean_tokens(_cell(row, col_route))).replace("(P O)", "(PO)")
    action_raw = _collapse_wrapped_english_tokens(_cell(row, col_action))
    action_code = _parse_action_taken(action_raw)
    rechallenge_raw = _cell(row, col_rechal).replace("▾", "").strip() or None

    matrix: list[DrugReactionAssessment] = []
    if char_code == "1":
        matrix.append(
            build_suspect_assessment(
                "ae-1",
                result=inv_who_umc,
                who_umc=inv_who_umc,
                binary=inv_binary,
                method=assessment_method,
                rechallenge_result=rechallenge_raw,
            )
        )

    return DrugItem(
        id=f"drug-{drug_index}",
        g_k_1_characterization=char_code,  # type: ignore[arg-type]
        g_k_2_2_medicinal_product_name=prod_name,
        g_k_2_3_r_substances=substances,
        g_k_4_r_dosage=[
            DrugDosage(
                dose_value=dose_val,
                dose_unit=dose_unit,
                frequency_text=freq_norm,
                start_date=st_e2b,
                end_date=en_e2b,
                ongoing=ongoing if ongoing_cell else None,
                route=route_raw or None,
                route_e2b_code=map_route_to_e2b_code(route_raw),
                dosage_text=dosage_text,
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
        rechallenge_result=rechallenge_raw,
        g_k_9_i_drug_reaction_matrix=matrix,
    )


def parse_cdms_9block_saer(
    pages: list[ExtractedPage],
    filename: str = "",
) -> tuple[E2BR3Data, MedicalAssessment, CaseNarratives]:
    """Header-driven parser for Korean CDMS / EDC SAE Report PDFs."""
    all_tables = [tbl for p in pages for tbl in p.tables]
    full_text = "\n".join(p.text for p in pages)
    kv = _parse_kv_from_tables(all_tables)

    # --- A. 연구 / 과제 정보 ---
    protocol_no = _find_kv(kv, ["연구계획서번호", "ProtocolNo", "과제번호", "과제코드"])
    if not protocol_no:
        m = re.search(r"(?:연구\s*계획서\s*번호|Protocol\s*No\.?|과제\s*번호)[^\n]*\n([A-Z0-9_-]{4,})", full_text)
        if m:
            protocol_no = m.group(1).strip()

    study_drug_header = _find_kv(kv, ["연구의약품", "시험약", "조사대상약물"])
    inv_product_raw = _find_kv(kv, ["조사대상의약품", "연구대상의약품", "임상시험용의약품", "제품명"])
    inv_product = re.sub(r"\s+", " ", inv_product_raw).strip() if inv_product_raw else None
    institution_raw = _find_kv(kv, ["기관명/No", "기관명", "실시기관명", "병원명"])
    if not institution_raw:
        m = re.search(r"(?:기관명(?:/No\.?)?|실시기관명)\s*[:：]\s*([^\n|]+)", full_text)
        if m:
            institution_raw = m.group(1).strip()
    institution_fmt = format_institution_with_hash(institution_raw)
    site_id = None
    if institution_raw and "/" in institution_raw:
        site_id = institution_raw.rsplit("/", 1)[1].strip().lstrip("#")

    # --- B. 보고서 정보 ---
    report_category = "followup" if re.search(r"[◉☑■●]\s*추적\s*보고", full_text) else "initial"
    followup_num = None
    if report_category == "followup":
        fm = re.search(r"F/U\s*#?\s*(\d+)", full_text)
        if fm:
            followup_num = fm.group(1)

    inv_aware_raw = _find_kv(kv, ["발생인지일", "인지일", "최초인지일"])
    management_no = _find_kv(kv, ["의뢰자관리번호", "관리번호"])
    inv_aware_e2b, inv_aware_disp = normalize_partial_date(inv_aware_raw)

    ae_seq = "00"
    fn_match = re.search(r"_(\d{2})_\d+\(", filename)
    if fn_match:
        ae_seq = fn_match.group(1)

    # --- C. 환자 / 대상자 정보 ---
    subject_no = _find_kv(kv, ["SubjectNo", "연구대상자번호", "대상자번호", "스크리닝번호"])
    if not subject_no:
        m = re.search(r"(?:Subject\s*No\.?|연구대상자\s*번호|대상자\s*번호)\s*[:：]\s*([A-Za-z0-9_-]+)", full_text, flags=re.IGNORECASE)
        if m:
            subject_no = m.group(1).strip()
    subject_initials = _find_kv(kv, ["이름(이니셜", "이니셜", "Initials"])
    dob_raw_in = _find_kv(kv, ["생년월일", "DateofBirth"])
    age_raw = _find_kv(kv, ["발생당시나이", "나이", "연령", "Age"])
    height_raw = _find_kv(kv, ["키", "신장", "Height"])
    weight_raw = _find_kv(kv, ["체중", "몸무게", "Weight"])

    age_val = float(m.group(1)) if (age_raw and (m := re.search(r"(\d+(?:\.\d+)?)", age_raw))) else None
    height_val = float(m.group(1)) if (height_raw and (m := re.search(r"(\d+(?:\.\d+)?)", height_raw))) else None
    weight_val = float(m.group(1)) if (weight_raw and (m := re.search(r"(\d+(?:\.\d+)?)", weight_raw))) else None

    sex_code: Optional[str] = None
    if re.search(r"[◉☑■●]\s*남", full_text):
        sex_code = "1"
    elif re.search(r"[◉☑■●]\s*여", full_text):
        sex_code = "2"
    else:
        sex_kv = _find_kv(kv, ["성별", "Sex"]) or ""
        if "남" in sex_kv or "male" in sex_kv.lower():
            sex_code = "1"
        elif "여" in sex_kv or "female" in sex_kv.lower():
            sex_code = "2"

    dob_e2b, dob_disp = normalize_partial_date(dob_raw_in)
    patient_id_display = (
        f"{subject_no} / {subject_initials}"
        if subject_no and subject_initials and subject_initials != subject_no
        else (subject_no or subject_initials)
    )

    # --- D. 환자 병력 (header-driven) ---
    medical_history: list[MedicalHistoryItem] = []
    for tbl in all_tables:
        header_idx = next(
            (
                i
                for i, r in enumerate(tbl)
                if (
                    any(k in _compact(" ".join(r)) for k in ("질환명", "질병명", "병력명", "진단명", "수술명", "병력내용"))
                    or (
                        ("병력" in _compact(" ".join(r)) or "질환" in _compact(" ".join(r)))
                        and ("시작일" in _compact(" ".join(r)) or "진단일" in _compact(" ".join(r)))
                    )
                )
            ),
            None,
        )
        if header_idx is None:
            continue
        headers = tbl[header_idx]
        c_cond = _find_col(
            headers,
            ["질환명", "질병명", "병력명", "진단명", "수술명", "병력내용", "질환", "병력"],
            exclude=["현병력", "과거병력", "구분", "여부", "상태"],
        )
        c_start = _find_col(headers, ["진단일", "시작일", "수술일"])
        c_end = _find_col(headers, ["종료일"])
        c_status = _find_col(headers, ["현재진행", "진행여부", "현병력", "과거병력", "병력구분", "구분", "상태"])
        c_detail = _find_col(headers, ["상세내용", "비고", "내용"], exclude=["병력내용"])

        for row in tbl[header_idx + 1 :]:
            cond_cell = _cell(row, c_cond)
            if not cond_cell or _compact(cond_cell) in (
                "◉현병력",
                "○과거병력",
                "현병력",
                "과거병력",
                "질환명",
                "질병명",
                "병력명",
            ):
                continue
            ko, en = split_bilingual_term(cond_cell)
            if ko:
                ko = _collapse_wrapped_korean_tokens(ko)
            if en:
                en = _collapse_wrapped_english_tokens(en)

            st_e2b, st_disp = normalize_partial_date(_cell(row, c_start))
            en_e2b, en_disp = normalize_partial_date(_cell(row, c_end))
            status_cell = _cell(row, c_status)
            sc = _compact(status_cell)
            continuing: Optional[bool] = None
            if re.search(r"[◉☑■●]\s*현\s*병력", status_cell):
                continuing = True
            elif re.search(r"[◉☑■●]\s*과거\s*병력", status_cell):
                continuing = False
            elif "현병력" in sc and "과거병력" not in sc:
                continuing = True
            elif "과거병력" in sc and "현병력" not in sc:
                continuing = False
            elif sc in ("진행중", "ongoing", "y", "yes"):
                continuing = True
            elif sc in ("종료", "n", "no"):
                continuing = False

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
                    comment=_cell(row, c_detail) or None,
                )
            )

    # --- E. 이상사례 정보 ---
    ae_verbatim = _find_kv(kv, ["이상사례명", "AdverseEvent"])
    ae_start_raw = _find_kv(kv, ["증상발현일", "발현일", "OnsetDate"])
    ae_end_raw = _find_kv(kv, ["증상종료일", "종료일"])
    ae_detail_text = _find_kv(kv, ["이상사례상세내용", "상세내용(연구책임자", "경과내용"]) or ""
    if not ae_detail_text:
        dm = re.search(r"이상사례\s*상세\s*내용[^\n]*\n(.*?)(?:F\.\s*검사치|검사치|$)", full_text, flags=re.DOTALL)
        if dm:
            ae_detail_text = " ".join(dm.group(1).split())

    ae_ko, ae_en = split_bilingual_term(ae_verbatim)
    ae_start_e2b, ae_start_disp = normalize_partial_date(ae_start_raw)
    ae_end_e2b, ae_end_disp = normalize_partial_date(ae_end_raw)

    seriousness = _check_seriousness_text(full_text, all_tables)

    severity_grade = None
    for sev_kr, sev_en in [("경증", "Mild (경증)"), ("중등증", "Moderate (중등증)"), ("중증", "Severe (중증)")]:
        if re.search(rf"[◉☑■●]\s*{sev_kr}", full_text):
            severity_grade = sev_en
            break

    outcome_code = None
    for out_kr, code in OUTCOME_KR_MAP.items():
        if re.search(rf"[◉☑■●]\s*{re.escape(out_kr)}", full_text):
            outcome_code = code
            break

    inv_who_umc = None
    inv_binary = None
    for kr_lbl, (who_lbl, bin_lbl) in CAUSALITY_KR_MAP.items():
        if re.search(rf"[◉☑■●]\s*{re.escape(kr_lbl)}", full_text):
            inv_who_umc = who_lbl
            inv_binary = bin_lbl
            break

    investigator_opinion = None
    if ae_detail_text:
        op_m = re.search(r"(해당\s*SAE.*$)", ae_detail_text)
        if op_m:
            investigator_opinion = op_m.group(1).strip()

    timeline_bullets: list[str] = []
    if ae_detail_text:
        sentences = [s.strip() for s in re.split(r"(?<=[.다함음])\s+", ae_detail_text) if s.strip()]
        for sent in sentences:
            if investigator_opinion and sent in investigator_opinion:
                continue
            date_m = re.search(r"(\d{4}-\d{2}-\d{2})", sent)
            timeline_bullets.append(f"{date_m.group(1)}: {sent}" if date_m else sent)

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

    # --- F. 검사치 (100% header-driven, sorted ascending by date) ---
    labs: list[TestResultItem] = []
    last_lab_headers: list[str] | None = None
    for tbl in all_tables:
        header_idx = next(
            (i for i, r in enumerate(tbl) if any("검사항목" in _compact(c) or "검사일" in _compact(c) for c in r)),
            None,
        )
        if header_idx is not None:
            headers = tbl[header_idx]
            last_lab_headers = headers
            data_rows = tbl[header_idx + 1 :]
        elif last_lab_headers and tbl and len(tbl[0]) == len(last_lab_headers) and re.search(r"\d{4}-\d{2}-\d{2}", " ".join(tbl[0])):
            headers = last_lab_headers
            data_rows = tbl
        else:
            continue

        c_date = _find_col(headers, ["검사일", "시행일", "일자", "date"])
        c_name = _find_col(headers, ["검사항목", "항목명", "항목", "testname"])
        c_res = _find_col(headers, ["검사결과", "결과", "result"])
        c_unit = _find_col(headers, ["단위"], exclude=["검사결과", "결과"])
        c_detail = _find_col(headers, ["상세내용", "정상범위", "참고치", "비고"])

        for row in data_rows:
            test_name = _cell(row, c_name)
            if not test_name or _compact(test_name) in ("검사항목", "항목명"):
                continue
            td_e2b, _ = normalize_partial_date(_cell(row, c_date))
            result_raw = _cell(row, c_res)
            explicit_unit = _cell(row, c_unit)
            detail_raw = _cell(row, c_detail)

            res_val = None
            res_unit = explicit_unit or None
            res_unstructured = None

            m_paren = re.match(r"^([<>≤≥]?\s*[\d.,]+)\s*\(([^)]+)\)$", result_raw)
            m_unit = re.match(r"^([<>≤≥]?\s*[\d.,]+)\s*([^\d\s.,].*)$", result_raw)
            if m_paren:
                res_val = m_paren.group(1).strip()
                res_unit = res_unit or m_paren.group(2).strip()
            elif m_unit and not explicit_unit:
                res_val = m_unit.group(1).strip()
                res_unit = m_unit.group(2).strip()
            elif result_raw and result_raw != "-":
                if re.fullmatch(r"[<>≤≥]?\s*[\d.,]+", result_raw):
                    res_val = result_raw.strip()
                else:
                    res_unstructured = result_raw
            else:
                res_unstructured = "-"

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

    labs.sort(key=lambda lb: (lb.f_r_1_test_date or "99999999", lb.f_r_2_1_test_name or ""))
    for i, lb in enumerate(labs, start=1):
        lb.id = f"lab-{i}"

    # --- G/H. 의심약물 & 병용약물 (header-driven + multi-page continuation for 88+ drugs!) ---
    drugs: list[DrugItem] = []
    current_drug_section_role = "1"
    last_drug_headers: list[str] | None = None

    for page in pages:
        # Collect ordered drug section titles appearing on this page
        page_markers: list[str] = []
        for line in page.text.splitlines():
            lc = _compact(line)
            if "의약품등정보_의심" in lc or "g.의약품등정보" in lc or "의심약물정보" in lc:
                if not page_markers or page_markers[-1] != "1":
                    page_markers.append("1")
            elif "의약품등정보_병용" in lc or "h.병용약물정보" in lc or "병용약물정보" in lc:
                if not page_markers or page_markers[-1] != "2":
                    page_markers.append("2")

        if len(page_markers) == 1:
            current_drug_section_role = page_markers[0]
        drug_header_tables_on_page = 0

        for tbl in page.tables:
            # Check if table title row explicitly declares section
            first_row_c = _compact(" ".join(tbl[0])) if tbl else ""
            explicit_tbl_role: Optional[str] = None
            if "의약품등정보_의심" in first_row_c or "g.의약품등정보" in first_row_c:
                explicit_tbl_role = "1"
            elif "의약품등정보_병용" in first_row_c or "h.병용약물정보" in first_row_c or "병용약물" in first_row_c:
                explicit_tbl_role = "2"

            header_idx = next((i for i, r in enumerate(tbl) if _is_drug_header_row(r)), None)
            if header_idx is not None:
                headers = tbl[header_idx]
                last_drug_headers = headers
                if explicit_tbl_role:
                    current_drug_section_role = explicit_tbl_role
                elif len(page_markers) >= 2 and drug_header_tables_on_page < len(page_markers):
                    current_drug_section_role = page_markers[drug_header_tables_on_page]
                elif any("재투여" in _compact(h) for h in headers) and "의약품등정보_병용" not in first_row_c:
                    current_drug_section_role = "1"
                drug_header_tables_on_page += 1
                data_rows = tbl[header_idx + 1 :]
            elif (
                last_drug_headers is not None
                and tbl
                and len(tbl[0]) == len(last_drug_headers)
                and not any(k in first_row_c for k in ("연구책임자", "조사자서명", "검사항목", "질환명", "질병명"))
            ):
                if explicit_tbl_role:
                    current_drug_section_role = explicit_tbl_role
                headers = last_drug_headers
                data_rows = tbl
            else:
                continue

            for row in data_rows:
                item = _parse_drug_row_by_headers(
                    row=row,
                    headers=headers,
                    default_role=current_drug_section_role,
                    inv_who_umc=inv_who_umc,
                    inv_binary=inv_binary,
                    drug_index=len(drugs) + 1,
                    assessment_method=detect_assessment_method(full_text),
                )
                if item is not None:
                    drugs.append(item)

    # --- 연구책임자 / 조사자 서명 ---
    pi_name = _find_kv(kv, ["연구책임자이름", "조사자이름", "조사자명", "조사자", "연구책임자", "PrincipalInvestigator"])
    if not pi_name:
        m = re.search(r"(?:연구책임자\s*이름|조사자\s*이름|조사자명|조사자)\s*[:：]\s*([^\n|]+)", full_text)
        if m:
            pi_name = m.group(1).strip()
    pi_tel = _find_kv(kv, ["Tel.", "Tel", "전화번호", "연락처"])
    pi_email = _find_kv(kv, ["e-mail", "email", "이메일"])
    if pi_tel:
        pi_tel = pi_tel.replace(" ", "")
    if pi_email:
        pi_email = pi_email.replace(" ", "")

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
            investigational_product=inv_product or None,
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

    target_15d = compute_target_date_plus_days(inv_aware_e2b, 15)
    suspect_first = next((d for d in drugs if d.g_k_1_characterization == "1"), None)
    suspect_name = (suspect_first.g_k_2_2_medicinal_product_name if suspect_first else None) or study_drug_header or "의심약물"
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
            f"on {ae_start_disp or 'unknown date'}. "
            f"Investigator causality assessment: {inv_who_umc or 'Not assessed'} ({inv_binary or 'N/A'})."
        ),
        case_narrative_ko=(
            f"본 증례는 관찰연구({protocol_no or '미기재'})에서 연구책임자가 보고한 중대한 이상사례(SAE)로, "
            f"{mh_ko_list} 병력이 있는 {age_ko} {sex_ko} 대상자(신장 {height_val or '미기재'} cm, 체중 {weight_val or '미기재'} kg)에서 "
            f"{suspect_name} 투여 중 {ae_start_disp or '미기재'}에 {ae_ko or ae_en or '이상사례'}({ae_en or ''})이 발생한 사례입니다. "
            f"{ae_detail_text}"
        ).strip(),
        h_2_reporter_comments=investigator_opinion,
        h_4_sender_comments=None,
    )

    return e2b, assessment, narratives
