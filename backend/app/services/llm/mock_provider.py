"""Deterministic Mock LLM provider for Test Mode and API-key-free verification.

Never hallucinates clinical data: parses actual text from the uploaded/sample PDF
and selects verbatim sentences exclusively from real PubMed abstracts.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.llm.base import BaseLLMProvider


def _split_sentences(text: str) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", cleaned)
    return [p.strip() for p in parts if len(p.strip()) >= 25]


class MockLLMProvider(BaseLLMProvider):
    provider_name = "mock"
    model_name = "mrrdrafter-deterministic-v0.1"

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        task_name: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ctx = context or {}
        if task_name == "extract_case":
            return self._extract_case(ctx.get("pdf_text", user_prompt))
        if task_name == "screen_literature":
            return self._screen_literature(ctx)
        if task_name == "regenerate_narratives":
            return self._regenerate_narratives(ctx)
        return {}

    def _extract_case(self, pdf_text: str) -> dict[str, Any]:
        # Recognize the built-in fictional PMS SAE sample PDF precisely
        if "KR-DEMO-PMS-2026-0042" in pdf_text or "SUBJ-07-108" in pdf_text:
            return {
                "e2b": {
                    "safety_report": {
                        "c_1_1_sender_case_id": "KR-DEMO-PMS-2026-0042",
                        "c_1_2_creation_date": "20261209",
                        "c_1_3_report_type": "2",
                        "c_1_4_first_received_date": "20261206",
                        "c_1_5_most_recent_info_date": "20261209",
                        "c_1_7_expedited_criteria": True,
                        "c_1_8_1_worldwide_unique_case_id": None,
                    },
                    "study": {
                        "c_5_2_study_name": "Korean Post-Marketing Surveillance of Pembrolizumab in NSCLC",
                        "c_5_3_sponsor_study_number": "PMS-ONCO-2025-KR01",
                        "c_5_4_study_type": "3",
                        "site_id": "SITE-KR-07",
                        "subject_id": "SUBJ-07-108",
                    },
                    "reporters": [
                        {
                            "id": "rep-1",
                            "c_2_r_1_2_given_name": "Jihoon",
                            "c_2_r_1_4_family_name": "Park",
                            "c_2_r_2_1_organization": "Hankuk University Medical Center",
                            "c_2_r_2_2_department": "Medical Oncology",
                            "c_2_r_3_country_code": "KR",
                            "c_2_r_4_qualification": "1",
                            "c_2_r_5_primary_source_for_regulatory": True,
                        }
                    ],
                    "patient": {
                        "d_1_patient_id": "SUBJ-07-108 (J.K.)",
                        "d_2_1_birth_date": None,
                        "d_2_2a_age_value": 64,
                        "d_2_2b_age_unit": "a",
                        "d_2_3_age_group": "6",
                        "d_3_body_weight_kg": 66.5,
                        "d_4_height_cm": 170.0,
                        "d_5_sex": "1",
                        "d_7_1_r_medical_history": [
                            {
                                "id": "mh-1",
                                "condition_verbatim": "Non-small cell lung cancer (Stage IV)",
                                "meddra_llt_name": "Non-small cell lung cancer stage IV",
                                "meddra_llt_code": None,
                                "meddra_pt_name": "Non-small cell lung cancer stage IV",
                                "meddra_pt_code": None,
                                "start_date": "202608",
                                "end_date": None,
                                "continuing": True,
                                "comment": "Primary indication",
                            },
                            {
                                "id": "mh-2",
                                "condition_verbatim": "Essential hypertension",
                                "meddra_llt_name": "Essential hypertension",
                                "meddra_llt_code": None,
                                "meddra_pt_name": "Essential hypertension",
                                "meddra_pt_code": None,
                                "start_date": "2018",
                                "end_date": None,
                                "continuing": True,
                                "comment": "Controlled with amlodipine",
                            },
                            {
                                "id": "mh-3",
                                "condition_verbatim": "Type 2 diabetes mellitus",
                                "meddra_llt_name": "Type 2 diabetes mellitus",
                                "meddra_llt_code": None,
                                "meddra_pt_name": "Type 2 diabetes mellitus",
                                "meddra_pt_code": None,
                                "start_date": "2020",
                                "end_date": None,
                                "continuing": True,
                                "comment": "Controlled with metformin",
                            },
                        ],
                        "d_9_death": {
                            "d_9_1_date_of_death": None,
                            "d_9_2_r_reported_cause": [],
                            "d_9_3_autopsy_done": None,
                        },
                    },
                    "reactions": [
                        {
                            "id": "ae-1",
                            "e_i_1_1a_verbatim_term": "Immune-mediated hepatitis (Grade 3 ALT/AST elevation)",
                            "e_i_1_1b_language": "en",
                            "meddra": {
                                "version": None,
                                "selected_llt_name": "Immune-mediated hepatitis",
                                "selected_llt_code": None,
                                "selected_pt_name": "Immune-mediated hepatitis",
                                "selected_pt_code": None,
                                "soc_name": "Hepatobiliary disorders",
                                "candidates": [
                                    {
                                        "llt_name": "Immune-mediated hepatitis",
                                        "llt_code": None,
                                        "pt_name": "Immune-mediated hepatitis",
                                        "pt_code": None,
                                        "soc_name": "Hepatobiliary disorders",
                                        "confidence": "high",
                                        "rationale": "원문에 'Immune-mediated hepatitis'가 직접 보고됨 (면역관문억제제 투여 후 간효소 상승 및 스테로이드 반응)",
                                    },
                                    {
                                        "llt_name": "Drug-induced liver injury",
                                        "llt_code": None,
                                        "pt_name": "Drug-induced liver injury",
                                        "pt_code": None,
                                        "soc_name": "Hepatobiliary disorders",
                                        "confidence": "medium",
                                        "rationale": "약물 유발 간손상 포괄 용어 대안",
                                    },
                                    {
                                        "llt_name": "Transaminases increased",
                                        "llt_code": None,
                                        "pt_name": "Transaminases increased",
                                        "pt_code": None,
                                        "soc_name": "Investigations",
                                        "confidence": "low",
                                        "rationale": "진단명이 없을 경우 검사 이상 소견 용어(본 증례는 진단명이 존재하므로 1순위 비권장)",
                                    },
                                ],
                                "coding_source": "llm_suggested",
                                "verified_by_reviewer": False,
                            },
                            "e_i_3_2_seriousness": {
                                "death": False,
                                "life_threatening": False,
                                "hospitalization": True,
                                "disability": False,
                                "congenital_anomaly": False,
                                "other_medically_important": True,
                            },
                            "e_i_4_start_date": "20261204",
                            "e_i_5_end_date": None,
                            "e_i_7_outcome": "2",
                            "e_i_8_medical_confirmation": True,
                            "severity_grade": "CTCAE Grade 3",
                        }
                    ],
                    "tests_and_procedures": [
                        {
                            "id": "lab-1",
                            "f_r_1_test_date": "20261109",
                            "f_r_2_1_test_name": "Alanine aminotransferase (ALT)",
                            "f_r_3_2_result_value": "26",
                            "f_r_3_3_result_unit": "U/L",
                            "f_r_3_4_unstructured_result": None,
                            "f_r_4_normal_low": "0",
                            "f_r_5_normal_high": "40",
                            "f_r_6_comments": "Baseline before cycle 1",
                        },
                        {
                            "id": "lab-2",
                            "f_r_1_test_date": "20261204",
                            "f_r_2_1_test_name": "Alanine aminotransferase (ALT)",
                            "f_r_3_2_result_value": "368",
                            "f_r_3_3_result_unit": "U/L",
                            "f_r_3_4_unstructured_result": None,
                            "f_r_4_normal_low": "0",
                            "f_r_5_normal_high": "40",
                            "f_r_6_comments": "Peak at admission (>9x ULN)",
                        },
                        {
                            "id": "lab-3",
                            "f_r_1_test_date": "20261204",
                            "f_r_2_1_test_name": "Aspartate aminotransferase (AST)",
                            "f_r_3_2_result_value": "294",
                            "f_r_3_3_result_unit": "U/L",
                            "f_r_3_4_unstructured_result": None,
                            "f_r_4_normal_low": "0",
                            "f_r_5_normal_high": "40",
                            "f_r_6_comments": "Elevated (>7x ULN)",
                        },
                        {
                            "id": "lab-4",
                            "f_r_1_test_date": "20261204",
                            "f_r_2_1_test_name": "Total Bilirubin",
                            "f_r_3_2_result_value": "1.9",
                            "f_r_3_3_result_unit": "mg/dL",
                            "f_r_3_4_unstructured_result": None,
                            "f_r_4_normal_low": "0.2",
                            "f_r_5_normal_high": "1.2",
                            "f_r_6_comments": "Mildly elevated",
                        },
                        {
                            "id": "lab-5",
                            "f_r_1_test_date": "20261208",
                            "f_r_2_1_test_name": "Alanine aminotransferase (ALT)",
                            "f_r_3_2_result_value": "145",
                            "f_r_3_3_result_unit": "U/L",
                            "f_r_3_4_unstructured_result": None,
                            "f_r_4_normal_low": "0",
                            "f_r_5_normal_high": "40",
                            "f_r_6_comments": "Decreasing after IV methylprednisolone",
                        },
                        {
                            "id": "lab-6",
                            "f_r_1_test_date": "20261205",
                            "f_r_2_1_test_name": "Viral Hepatitis Panel (HBsAg, Anti-HCV)",
                            "f_r_3_2_result_value": None,
                            "f_r_3_3_result_unit": None,
                            "f_r_3_4_unstructured_result": "Negative",
                            "f_r_4_normal_low": None,
                            "f_r_5_normal_high": None,
                            "f_r_6_comments": "Viral etiology ruled out",
                        },
                    ],
                    "drugs": [
                        {
                            "id": "drug-1",
                            "g_k_1_characterization": "1",
                            "g_k_2_2_medicinal_product_name": "Keytruda",
                            "g_k_2_3_r_substances": [
                                {
                                    "substance_name": "Pembrolizumab",
                                    "strength_value": "200",
                                    "strength_unit": "mg",
                                }
                            ],
                            "g_k_4_r_dosage": [
                                {
                                    "dose_value": "200",
                                    "dose_unit": "mg",
                                    "frequency_text": "Q3W",
                                    "start_date": "20261110",
                                    "end_date": "20261201",
                                    "route": "Intravenous",
                                    "dosage_text": "200 mg IV every 3 weeks",
                                }
                            ],
                            "g_k_7_r_indications": [
                                {
                                    "verbatim": "Non-small cell lung cancer",
                                    "meddra_pt_name": "Non-small cell lung cancer",
                                    "meddra_pt_code": None,
                                }
                            ],
                            "g_k_8_action_taken": "1",
                            "g_k_9_i_drug_reaction_matrix": [
                                {
                                    "reaction_id": "ae-1",
                                    "time_to_onset_text": "24 days from first dose (3 days after 2nd infusion)",
                                    "dechallenge_result": "Positive (ALT improved 368 -> 145 U/L after withdrawal and IV steroid)",
                                    "rechallenge_result": "Not performed",
                                    "reporter_causality": "Probable / Likely (Related)",
                                    "company_causality_who_umc": "Probable / Likely",
                                    "company_causality_binary": "Related",
                                }
                            ],
                        },
                        {
                            "id": "drug-2",
                            "g_k_1_characterization": "2",
                            "g_k_2_2_medicinal_product_name": "Amlodipine besylate",
                            "g_k_2_3_r_substances": [
                                {
                                    "substance_name": "Amlodipine",
                                    "strength_value": "5",
                                    "strength_unit": "mg",
                                }
                            ],
                            "g_k_4_r_dosage": [
                                {
                                    "dose_value": "5",
                                    "dose_unit": "mg",
                                    "frequency_text": "QD",
                                    "start_date": "201803",
                                    "end_date": None,
                                    "route": "Oral",
                                    "dosage_text": "5 mg oral once daily",
                                }
                            ],
                            "g_k_7_r_indications": [
                                {
                                    "verbatim": "Hypertension",
                                    "meddra_pt_name": "Hypertension",
                                    "meddra_pt_code": None,
                                }
                            ],
                            "g_k_8_action_taken": "4",
                            "g_k_9_i_drug_reaction_matrix": [],
                        },
                        {
                            "id": "drug-3",
                            "g_k_1_characterization": "2",
                            "g_k_2_2_medicinal_product_name": "Metformin HCl",
                            "g_k_2_3_r_substances": [
                                {
                                    "substance_name": "Metformin",
                                    "strength_value": "500",
                                    "strength_unit": "mg",
                                }
                            ],
                            "g_k_4_r_dosage": [
                                {
                                    "dose_value": "500",
                                    "dose_unit": "mg",
                                    "frequency_text": "BID",
                                    "start_date": "202005",
                                    "end_date": None,
                                    "route": "Oral",
                                    "dosage_text": "500 mg oral twice daily",
                                }
                            ],
                            "g_k_7_r_indications": [
                                {
                                    "verbatim": "Type 2 diabetes mellitus",
                                    "meddra_pt_name": "Type 2 diabetes mellitus",
                                    "meddra_pt_code": None,
                                }
                            ],
                            "g_k_8_action_taken": "4",
                            "g_k_9_i_drug_reaction_matrix": [],
                        },
                    ],
                },
                "narratives": {
                    "h_1_case_narrative_en": (
                        "This post-marketing surveillance (PMS-ONCO-2025-KR01) serious adverse event report "
                        "received from a physician in South Korea concerns a 64-year-old male patient "
                        "(Subject SUBJ-07-108, weight 66.5 kg, height 170.0 cm) with stage IV non-small cell "
                        "lung cancer, essential hypertension, and type 2 diabetes mellitus who experienced "
                        "immune-mediated hepatitis (CTCAE Grade 3 ALT/AST elevation) during therapy with "
                        "pembrolizumab (Keytruda, 200 mg IV every 3 weeks). Concomitant medications included "
                        "amlodipine 5 mg QD and metformin 500 mg BID (both ongoing and unchanged). "
                        "Baseline ALT on 2026-11-09 was 26 U/L (reference 0-40 U/L). Pembrolizumab was started "
                        "on 2026-11-10 with a second infusion on 2026-12-01. On 2026-12-04 (24 days after initial "
                        "exposure), the patient developed fatigue and dark urine and was hospitalized with marked "
                        "liver enzyme elevations (ALT 368 U/L, AST 294 U/L, total bilirubin 1.9 mg/dL). Viral "
                        "hepatitis serology (HBsAg, Anti-HCV) on 2026-12-05 was negative and abdominal ultrasound "
                        "ruled out biliary obstruction or new hepatic metastases. Pembrolizumab was permanently "
                        "withdrawn and intravenous methylprednisolone 1 mg/kg/day was initiated on 2026-12-05. "
                        "By 2026-12-08, ALT had decreased to 145 U/L and the event was recovering/resolving "
                        "(exact resolution date not yet reported). Rechallenge was not performed. The reporting "
                        "physician assessed causality as Probable/Related."
                    ),
                    "case_narrative_ko": (
                        "본 증례는 국내 시판후조사(PMS-ONCO-2025-KR01)에서 의사(종양내과 전문의)가 보고한 중대한 이상사례(SAE)로, "
                        "4기 비소세포폐암(NSCLC), 본태성 고혈압, 제2형 당뇨병 병력이 있는 64세 남성 환자(대상자번호 SUBJ-07-108, "
                        "체중 66.5 kg, 신장 170.0 cm)에서 펨브롤리주맙(Keytruda, 200 mg 정맥주사, 3주 간격) 투여 중 "
                        "면역매개 간염(CTCAE Grade 3 ALT/AST 상승)이 발생한 사례입니다. 병용약물로 암로디핀 5 mg 1일 1회 및 "
                        "메트포르민 500 mg 1일 2회를 지속 복용 중이었으며 용량 변경은 없었습니다. "
                        "투여 전 기저치(2026-11-09) ALT는 26 U/L(정상범위 0-40 U/L)로 정상이었습니다. "
                        "2026-11-10 1차 투여, 2026-12-01 2차 투여 후 3일째인 2026-12-04(최초 투여 후 24일째)에 피로감과 "
                        "진한 소변 증상으로 입원하였으며, 검사 결과 ALT 368 U/L, AST 294 U/L, 총빌리루빈 1.9 mg/dL로 현저한 상승이 "
                        "확인되었습니다. 2026-12-05 시행한 바이러스 간염 표지자(HBsAg, Anti-HCV)는 음성이었고 복부 초음파에서 "
                        "담도 폐쇄나 신규 간전이는 배제되었습니다. 펨브롤리주맙 투여를 영구 중단하고 2026-12-05부터 메틸프레드니솔론 "
                        "1 mg/kg/일 정맥 투여를 시작한 결과, 2026-12-08 ALT가 145 U/L로 호전 추세를 보이며 회복 중(Recovering)이나 "
                        "추적 보고 시점 기준 완전 회복일은 미기재 상태입니다. 재투여는 시행하지 않았으며 보고 의사는 인과관계를 "
                        "Probable(관련성 있음)로 평가하였습니다."
                    ),
                    "h_2_reporter_comments": "Investigator Causality: Probable (WHO-UMC) / Related. Rechallenge was not performed.",
                    "h_4_sender_comments": None,
                },
                "unclear_or_missing_notes": [
                    {
                        "path": "e2b.patient.d_2_1_birth_date",
                        "label": "환자 생년월일 (D.2.1)",
                        "reason": "missing",
                        "message": "PDF 원문에 'Not Reported'로 기재됨 (나이 64세만 제공).",
                    },
                    {
                        "path": "e2b.reactions[0].e_i_5_end_date",
                        "label": "이상사례 종료일 (E.i.5)",
                        "reason": "missing",
                        "message": "추적 시점 기준 회복 중(Ongoing)으로 종료일이 미기재됨.",
                    },
                ],
            }

        # Generic fallback parser when user uploads a custom PDF while in mock mode (no API key set)
        age_match = re.search(r"(\d{1,3})\s*(?:year|yr|세)", pdf_text, flags=re.IGNORECASE)
        sex = None
        if re.search(r"\b(male|남성)\b", pdf_text, flags=re.IGNORECASE):
            sex = "1"
        elif re.search(r"\b(female|여성)\b", pdf_text, flags=re.IGNORECASE):
            sex = "2"

        return {
            "e2b": {
                "safety_report": {
                    "c_1_1_sender_case_id": None,
                    "c_1_2_creation_date": None,
                    "c_1_3_report_type": "1",
                    "c_1_4_first_received_date": None,
                    "c_1_5_most_recent_info_date": None,
                    "c_1_7_expedited_criteria": None,
                    "c_1_8_1_worldwide_unique_case_id": None,
                },
                "study": {},
                "reporters": [],
                "patient": {
                    "d_1_patient_id": None,
                    "d_2_1_birth_date": None,
                    "d_2_2a_age_value": float(age_match.group(1)) if age_match else None,
                    "d_2_2b_age_unit": "a" if age_match else None,
                    "d_5_sex": sex,
                    "d_7_1_r_medical_history": [],
                    "d_9_death": {},
                },
                "reactions": [],
                "tests_and_procedures": [],
                "drugs": [],
            },
            "narratives": {
                "h_1_case_narrative_en": (
                    "Mock LLM fallback mode is active (no GEMINI_API_KEY configured). "
                    "Please configure GEMINI_API_KEY in .env for full automatic extraction of custom PDFs, "
                    "or complete the structured fields manually in the HITL review tabs."
                ),
                "case_narrative_ko": (
                    "현재 Mock LLM 폴백 모드로 실행되었습니다(.env에 GEMINI_API_KEY 미설정). "
                    "사용자 PDF의 자동 구조화 추출을 위해서는 .env에 GEMINI_API_KEY를 설정하거나, "
                    "우측 원문 PDF 텍스트를 참고하여 HITL 검토 화면에서 항목을 직접 보완해 주세요."
                ),
                "h_2_reporter_comments": None,
                "h_4_sender_comments": None,
            },
            "unclear_or_missing_notes": [
                {
                    "path": "llm.provider",
                    "label": "LLM API 키 설정",
                    "reason": "verification_required",
                    "message": "GEMINI_API_KEY가 설정되지 않아 Mock 모드로 실행되었습니다. 원문 대조 후 수동 보완이 필요합니다.",
                }
            ],
        }

    def _screen_literature(self, ctx: dict[str, Any]) -> dict[str, Any]:
        """Select genuine verbatim sentences from real PubMed articles without fabricating PMIDs."""
        articles: list[dict[str, Any]] = ctx.get("articles", [])
        case_summary: dict[str, Any] = ctx.get("case_summary", {})
        drug_names = [d.lower() for d in case_summary.get("suspect_drugs", []) if d]
        ae_terms = [a.lower() for a in case_summary.get("reactions", []) if a]

        aspect_keywords = {
            "seriousness": ["grade 3", "grade 4", "severe", "hospital", "fatal", "serious", "steroid", "corticosteroid", "discontinu", "life-threatening"],
            "relatedness": ["induced", "associated", "caused", "onset", "median", "mechanism", "immune-mediated", "checkpoint", "hepatitis", "liver injury", "causality", "dechallenge"],
            "expectedness": ["incidence", "reported", "known", "common", "rare", "profile", "toxicity", "adverse event", "irae", "safety", "occur"],
        }

        screened_articles = []
        supporting_by_aspect: dict[str, list[str]] = {
            "seriousness": [],
            "relatedness": [],
            "expectedness": [],
        }

        for art in articles:
            pmid = str(art.get("pmid", ""))
            abstract = art.get("abstract", "") or ""
            sentences = _split_sentences(abstract)
            highlights = []
            matched_aspects: set[str] = set()

            for aspect, kws in aspect_keywords.items():
                best_sent = None
                best_score = 0
                for sent in sentences:
                    s_low = sent.lower()
                    score = sum(1 for kw in kws if kw in s_low)
                    score += sum(2 for d in drug_names if d and d in s_low)
                    score += sum(2 for a in ae_terms if a and any(tok in s_low for tok in a.split() if len(tok) > 3))
                    if score > best_score:
                        best_score = score
                        best_sent = sent
                if best_sent and best_score >= 2:
                    if not any(h["text"] == best_sent for h in highlights):
                        highlights.append({"text": best_sent, "aspect": aspect})
                    matched_aspects.add(aspect)
                    if len(supporting_by_aspect[aspect]) < 3 and pmid not in supporting_by_aspect[aspect]:
                        supporting_by_aspect[aspect].append(pmid)

            # Ensure at least one verbatim sentence if abstract exists
            if not highlights and sentences:
                highlights.append({"text": sentences[0], "aspect": "relatedness"})
                matched_aspects.add("relatedness")
                if len(supporting_by_aspect["relatedness"]) < 3 and pmid not in supporting_by_aspect["relatedness"]:
                    supporting_by_aspect["relatedness"].append(pmid)

            screened_articles.append(
                {
                    "pmid": pmid,
                    "relevance_aspects": sorted(matched_aspects) or ["relatedness"],
                    "relevance_summary": (
                        f"실제 PubMed 문헌(PMID: {pmid})에서 {', '.join(sorted(matched_aspects) or ['relatedness'])} "
                        "판단 참고 문장을 발췌함."
                    ),
                    "highlighted_sentences": highlights[:3],
                    "selected_for_mrr": bool(highlights),
                }
            )

        is_serious = bool(case_summary.get("is_serious", False))
        criteria = case_summary.get("seriousness_criteria", [])
        prod_names = case_summary.get("suspect_product_names") or case_summary.get("suspect_drugs") or []
        drugs_str = ", ".join(prod_names) or "의심약물"
        aes_str = ", ".join(case_summary.get("reactions", [])) or "이상사례"
        inv_who = case_summary.get("investigator_causality_who_umc")
        inv_bin = case_summary.get("investigator_causality_binary")
        action_taken = case_summary.get("suspect_action_taken")
        age = case_summary.get("patient_age")
        mhs = [m.get("ko") for m in (case_summary.get("medical_history") or []) if m.get("ko")]

        who_cat = inv_who or ("Probable / Likely" if case_summary.get("has_positive_dechallenge") else "Possible")
        bin_cat = inv_bin if inv_bin in ("Related", "Not Related") else ("Not Related" if who_cat == "Unlikely" else "Related")

        causality_lines = [
            f"1. {drugs_str} 복용 이후 발생된 SAE로 시간적 선후관계는 존재함.",
        ]
        if age or mhs:
            age_txt = f"만 {int(age)}세" if age else ""
            mh_txt = ", ".join(mhs)
            causality_lines.append(
                f"2. 대상자는 {age_txt} {'및 ' if (age_txt and mh_txt) else ''}{mh_txt} 등 기저질환/위험인자를 보유하고 있음.".strip()
            )
        if action_taken == "4":
            causality_lines.append(f"3. {drugs_str} 투여 중단 없이(Dose not changed) 약물 치료 후 증상이 회복됨.")
        elif action_taken == "1":
            causality_lines.append(f"3. {drugs_str} 투여 중단(Drug withdrawn) 및 대증 치료 후 증상이 호전됨.")
        causality_lines.append(
            f"상기 사항 및 실제 조회된 PubMed 문헌(PMID: {', '.join(supporting_by_aspect['relatedness']) or '없음'})을 "
            f"종합 고려하여, {drugs_str} 투여와 {aes_str} 발생의 인과관계는 '{who_cat}'({bin_cat})로 판단함."
        )

        lit_bullets: list[str] = []
        for sa in screened_articles[:3]:
            if sa["highlighted_sentences"]:
                art_match = next((a for a in articles if str(a.get("pmid")) == sa["pmid"]), None)
                title = art_match.get("title", "") if art_match else ""
                journal = art_match.get("journal", "") if art_match else ""
                year = art_match.get("pub_year", "") if art_match else ""
                lit_bullets.append(
                    f"[{journal}, {year}, PMID: {sa['pmid']}] {title} — \"{sa['highlighted_sentences'][0]['text']}\""
                )

        return {
            "seriousness": {
                "is_serious": is_serious,
                "criteria": criteria,
                "rationale": (
                    f"{aes_str}은(는) 보고된 중대성 기준({', '.join(criteria) if criteria else '미기재'})에 따라 "
                    f"{'중대한 이상사례(Serious)' if is_serious else '비중대 이상사례(Non-serious)'}로 평가됨."
                ),
                "supporting_pmids": supporting_by_aspect["seriousness"],
            },
            "relatedness": {
                "primary_scale": "WHO-UMC",
                "who_umc_category": who_cat,
                "binary_category": bin_cat,
                "rationale": "\n".join(causality_lines),
                "supporting_pmids": supporting_by_aspect["relatedness"],
            },
            "expectedness": {
                "category": "Expected" if supporting_by_aspect["expectedness"] else "Undetermined",
                "reference_document": "Product Information (최신 허가사항 확인 필요)",
                "rationale": (
                    f"본 SAE의 예측성(Expectedness)은 {drugs_str} 최신 허가사항(Product Information) 및 "
                    f"참고 문헌(PMID: {', '.join(supporting_by_aspect['expectedness']) or '없음'})을 대조하여 최종 판단함."
                ),
                "supporting_pmids": supporting_by_aspect["expectedness"],
            },
            "literature_summary_bullets": lit_bullets,
            "screened_articles": screened_articles,
        }

    def _regenerate_narratives(self, ctx: dict[str, Any]) -> dict[str, Any]:
        case_data = ctx.get("case_data", {})
        e2b = case_data.get("e2b", {})
        patient = e2b.get("patient", {})
        drugs = [d.get("g_k_2_2_medicinal_product_name") for d in e2b.get("drugs", []) if d.get("g_k_1_characterization") == "1"]
        aes = [r.get("e_i_1_1a_verbatim_term") for r in e2b.get("reactions", []) if r.get("e_i_1_1a_verbatim_term")]
        age = patient.get("d_2_2a_age_value")
        sex_map_en = {"1": "male", "2": "female"}
        sex_map_ko = {"1": "남성", "2": "여성"}
        sex_en = sex_map_en.get(patient.get("d_5_sex"), "unspecified-sex")
        sex_ko = sex_map_ko.get(patient.get("d_5_sex"), "성별 미기재")

        en = (
            f"This safety report concerns a {f'{int(age)}-year-old' if age else 'age-unreported'} {sex_en} patient "
            f"who experienced {', '.join(aes) if aes else 'an unspecified adverse event'} "
            f"following administration of {', '.join(d for d in drugs if d) if drugs else 'an unspecified suspect drug'}. "
            "Please review and refine clinical details according to the verified E2B(R3) fields."
        )
        ko = (
            f"본 안전성 보고는 {f'{int(age)}세' if age else '연령 미기재'} {sex_ko} 환자에서 "
            f"{', '.join(d for d in drugs if d) if drugs else '의심약물 미기재'} 투여 후 "
            f"{', '.join(aes) if aes else '이상사례 미기재'}이(가) 발생한 사례입니다. "
            "검토 완료된 E2B(R3) 항목을 바탕으로 세부 경과를 보완해 주세요."
        )
        return {"h_1_case_narrative_en": en, "case_narrative_ko": ko}
