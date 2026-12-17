"""label_form_parser / cdms_parser 일반화 수정 단위 테스트 (합성 데이터만 사용)."""

from app.schemas.case import ExtractedPage
from app.services import label_form_parser as lf
from app.services.cdms_parser import _check_seriousness_text


def _page(tables, text=""):
    return ExtractedPage(page_number=1, text=text, tables=tables)


def test_awareness_date_from_cell_text():
    pages = [_page([[["D. SAE", "", "Awareness Date of Investigator(YYYY/MM/DD) 2021/03/05\n◉ Initial"]]])]
    assert lf._find_awareness(pages, lf._DEFAULT_AWARE_RX) == "20210305"
    assert lf._find_awareness([_page([[["nothing"]]])], lf._DEFAULT_AWARE_RX) is None


def test_signature_skips_na_and_blank_tables_and_dedupes_name():
    blank = [["Reporting INVESTIGATOR’S SIGNATURE ☐ NA"], ["Investigator’s Name Investigator’s Signature & Date(YYYY/MM/DD)"]]
    filled = [["PRINCIPAL INVESTIGATOR’S SIGNATURE (if different)"],
              ["Kim Kim 2021/03/09\nInvestigator’s Name Investigator’s Signature & Date(YYYY/MM/DD)"]]
    assert lf._signature_name(blank) is None
    assert lf._signature_name(filled) == "Kim"


def test_kv_code_field_prefers_most_complete_cell_and_strips_wraps():
    tbl = [["", "Report Code", "AB-CD- 1", "S001", "", "AB-CD- 1_S 001_ 02"]]
    out = lf._read_kv([_page([tbl])], {"report_code": ["Report Code"]}, ["report_code"])
    assert out["report_code"] == "AB-CD-1_S001_02"


def test_narrative_sections_split_across_page_break():
    p1 = [[["K NARRATIVE/COMMENTS (if needed)"], ["Description of Event (Include ...)"],
           ["2021년 1월 2일 투약 시작함. 2021년 1월 5일 입원하\n였으며, 2021년 1월 9"]]]
    p2 = [[["일 퇴원함."], ["Comments (Include any ...)"], ["인과관계 없음."]],
          [["Investigator", "Signature", "x"]]]
    out = lf._read_narrative([p1, p2], {})
    assert out["description"].endswith("퇴원함.") and "입원하였으며" in out["description"]
    assert out["comments"] == "인과관계 없음."
    assert "NARRATIVE" not in out["description"] and "Comments" not in out["comments"]
    tl = lf._timeline_from_text(out["description"])
    assert tl[0].startswith("2021-01-02: 투약") and "2021-01-05" in tl[1]


def test_age_at_and_name_tidy():
    assert lf._age_at("19500214", "20200122") == 69
    assert lf._age_at("19500214", "20200214") == 70
    assert lf._age_at("1950", "20200122") == 70
    assert lf._age_at(None, "20200122") is None
    assert lf._tidy_name("가나\n 다 120mg /mL 라 마") == "가나다120mg/mL라마"


def test_seriousness_alternation_does_not_bypass_checkbox_prefix():
    text = "☑ 입원 또는 입원 기간의 연장이 필요한 경우\n☐ 위의 사례 외에 약물 의존성이나 남용의 발생 그 밖에 의학적으 로 중요한 상황"
    ser = _check_seriousness_text(text, [])
    assert ser.hospitalization and not ser.other_medically_important
    checked = "☑ 위의 사례 외에 약물 의존성이나 남용의 발생"
    assert _check_seriousness_text(checked, []).other_medically_important
