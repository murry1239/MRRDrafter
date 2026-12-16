# MRR 95% 일치율 검증용 정답셋 폴더 (`eval_samples/`)

이 폴더는 **Antigravity (`Gemini 4 Neon`) + 로컬 `Claude Code` CLI(방식 B)** 자동 개선 루프가 SAE 원본으로부터 생성된 MRR(`.docx`)을 기작성 정답 MRR(`.docx`)과 비교·채점할 때 사용하는 샘플 폴더입니다.

---

## ⚠️ 개인정보(PII) 및 GitHub 공개 범위 주의사항 (필독)

- 현재 저장소 `murry1239/MRRDrafter`는 **Public(공개) 저장소**입니다.
- **절대 원칙**:
  1. 모든 샘플 파일(SAE 원본, 정답 MRR `.docx`) 내부의 **실제 환자 성명·생년월일, 연구자 실명, 연락처, 기관명** 등은 반드시 가명(`oo병원`, `00대학교병원`, `홍O동` 등)으로 **비식별화**한 뒤 넣어주세요.
  2. 비식별화된 파일이라도 GitHub에 올리지 않고 내 PC에서만 루프를 돌릴 수도 있으며(`git add` 금지), 만약 GitHub를 통해 동기화해야 한다면 **먼저 GitHub 저장소 설정에서 Visibility를 `Private`으로 전환한 뒤** 푸시해 주세요.
  3. 채점 실행 시 생성되는 결과 파일(`eval_samples/output/`)은 `.gitignore`에 의해 Git에 올라가지 않습니다.

---

## 1. 폴더 구조 (3쌍 기준)

아래 3개 폴더에 각각 **(1) SAE 원본 파일 1개** + **(2) 기작성 정답 MRR `.docx` 파일 1개**를 넣어주세요.  
*(파일 이름은 원본 그대로 두셔도 되고, `sae.pdf` / `expected_mrr.docx`처럼 바꾸셔도 됩니다. 단, 폴더당 SAE 1개 + MRR `.docx` 1개만 두세요.)*

```text
eval_samples/
├── case_01/
│   ├── (SAER) 과제1_사례1.pdf        # 또는 .xlsx
│   └── (MRR) 과제1_사례1_정답.docx   # PV08B-V03 양식
├── case_02/
│   ├── (SAER) 과제2_사례2.pdf        # 또는 .xlsx
│   └── (MRR) 과제2_사례2_정답.docx
└── case_03/
    ├── (SAER) 과제3_사례3.pdf        # 또는 .xlsx
    └── (MRR) 과제3_사례3_정답.docx
```

### 다건 `.xlsx` 파일 사용 시 선택 파일 (`meta.json`)
만약 `.xlsx` 파일 안에 여러 대상자가 들어 있다면, 기본적으로 정답 `.docx`의 `Subject No.`(또는 파일명)와 자동 매칭합니다. 특정 대상자를 강제로 지정하려면 해당 폴더에 아래와 같은 `meta.json`을 함께 두세요.

```json
{
  "subject_id": "SAAAAA"
}
```

---

## 2. 채점 범위 및 95% 합격 기준 (`scripts/eval_mrr_diff.py`)

자동 채점기는 **SAE 원본으로부터 자동 추출·서술되는 영역만** 100% 만점으로 환산해 평가합니다.

- **채점 포함 영역 (총 100%)**
  1. `header` (**15%**): 머리글 표 (Source `■/□`, Product, Institution Name/No., Protocol No., Principal Investigator)
  2. `section_a_meta` (**25%**): 보고 구분(`Initial`/`Follow up`), 인지일, Management No., Subject No./Initials, AE Term, Onset Date, SAE Criteria(6개 체크박스), 연구자 인과관계 체크박스(9개), Reporting Timeline(4개 체크박스 + 15일 기한)
  3. `subject_and_ae_info` (**30%**):
     - `Subject 정보` (15%): 나이/생년월일/성별 요약 + 병력 리스트
     - `AE 정보` (15%): 인지일/AE/발현일/의심약물 + 활성 병용약물(취소선·적색음영 행 제외)
  4. `clinical_course_and_labs` (**30%**):
     - `검사항목 및 검사결과` 중첩 표 (15%): 행 수, 날짜순 정렬, 항목·수치(단위)·정상범위
     - `AE 발현 경위 및 경과` 서술 & 하단 요약 (15%): 날짜 토큰 재현율, `이상사례 결과`, `인과관계 평가`, `연구자 의견`, 전체 서술 유사도
- **채점 제외 영역 (사람/문헌 검색 의존 구간)**:
  - `Expectedness` & `Reference` (`T0[9]`)
  - `AE 평가` (`[문헌조사]`, `[References]`, `[인과관계 평가]`, `[예측성 평가]`, `T0[16]`)
  - `Prepared by` 및 `Section B. Medical Review` (`Body Table 1~4`)

---

## 3. 실행 방법

**Windows PC 기준**:
```bat
:: 1) 내장 데모 1쌍(ID-ATO-OS02)으로 먼저 동작 확인
backend\.venv\Scripts\python.exe scripts\eval_mrr_diff.py --demo

:: 2) case_01 ~ case_03 3쌍 일괄 채점 실행
backend\.venv\Scripts\python.exe scripts\eval_mrr_diff.py --cases-dir eval_samples
```

*(macOS/Linux 환경에서는 `backend/.venv/bin/python` 사용)*

- 실행 결과는 콘솔 요약과 함께 `eval_samples/output/eval_report.md` 및 `eval_samples/output/eval_report.json`에 저장됩니다.
- 모든 케이스 `>= 95.0%` 및 평균 `>= 95.0%` 여부를 종료 코드로 확인하려면 `--strict` 옵션을 추가하세요.
