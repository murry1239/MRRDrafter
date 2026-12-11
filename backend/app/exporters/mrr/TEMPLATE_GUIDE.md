# MRR Word Template (`.docx`) 교체 가이드

`MRRDrafter_0.1`은 **데이터 모델(`MRRDocumentData`)**과 **문서 렌더러(`DocxTplMRRRenderer`)**가 완전히 분리되어 있습니다.
추후 정식 MRR Word 양식(`.docx`)이 확정되면, 아래 Jinja2 변수를 해당 양식의 원하는 위치에 배치한 뒤 `.env`의 `CUSTOM_MRR_TEMPLATE_PATH`에 파일 경로만 지정하면 코드 수정 없이 즉시 적용됩니다.

## 사용 가능한 주요 템플릿 변수

### 1) 기본 정보 & 보고자
- `{{ case_id }}`, `{{ sender_case_id }}`, `{{ report_type }}`
- `{{ first_received_date }}`, `{{ most_recent_info_date }}`, `{{ generated_at }}`
- `{{ study_name }}`, `{{ study_number }}`, `{{ site_id }}`, `{{ subject_id }}`
- `{{ icsr_validity_status }}`
- `{{ reporter_name }}`, `{{ reporter_organization }}`, `{{ reporter_country }}`, `{{ reporter_qualification }}`

### 2) 환자 정보 & 병력
- `{{ patient_id }}`, `{{ patient_age }}`, `{{ patient_birth_date }}`, `{{ patient_sex }}`, `{{ patient_weight }}`, `{{ patient_height }}`
- 반복 테이블 `medical_history`: `mh.condition`, `mh.start_date`, `mh.end_date`, `mh.continuing`, `mh.comment`

### 3) 의심약물 / 병용약물 / 이상사례 / 검사결과
- 반복 테이블 `drugs`: `d.role`, `d.product_name`, `d.active_substances`, `d.dosage_regimen`, `d.route`, `d.therapy_dates`, `d.indication`, `d.action_taken`
- 반복 테이블 `reactions`: `rx.verbatim_term`, `rx.meddra_llt`, `rx.meddra_pt`, `rx.meddra_verified`, `rx.onset_date`, `rx.end_date`, `rx.outcome`, `rx.severity`, `rx.seriousness_criteria`
- 반복 테이블 `labs`: `lb.test_date`, `lb.test_name`, `lb.result`, `lb.normal_range`, `lb.comments`

### 4) 의학적 평가 3요소 & PubMed 근거 문헌
- 중대성: `{{ seriousness_result }}`, `{{ seriousness_criteria }}`, `{{ seriousness_rationale }}`, `{{ seriousness_pmids }}`
- 인과관계: `{{ relatedness_who_umc }}`, `{{ relatedness_binary }}`, `{{ relatedness_rationale }}`, `{{ relatedness_pmids }}`
- 예측성: `{{ expectedness_category }}`, `{{ expectedness_rsi_note }}`, `{{ expectedness_rationale }}`, `{{ expectedness_pmids }}`
- 반복 테이블 `pubmed_references`: `ref.pmid`, `ref.title`, `ref.citation`, `ref.pubmed_url`, `ref.aspects`, `ref.highlighted_quotes`

### 5) 경과 요약 & 검토자 서명
- `{{ narrative_en }}`, `{{ narrative_ko }}`
- `{{ reporter_comments }}`, `{{ sender_comments }}`
- `{{ reviewer_name }}`, `{{ reviewed_at }}`, `{{ reviewer_notes }}`
