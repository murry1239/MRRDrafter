# MRRDrafter 0.1

CDMS에서 추출한 **SAE Report (PDF)**를 입력받아 **ICH E2B(R3) 구조화 추출**, **실제 PubMed(NCBI E-utilities) 문헌 스크리닝**, **Human-in-the-Loop(HITL) 의학 검토 및 수정**을 거쳐 아래 두 가지 결과물을 생성하는 약물감시(PV) 웹 애플리케이션입니다.

1. **Medical Review Report (MRR) 초안 (`.docx`)** — 데이터 모델(`MRRDocumentData`)과 `docxtpl` 렌더러가 완전 분리되어 있어, 추후 정식 MRR Word 템플릿만 교체하면 즉시 반영됩니다.
2. **SafetyDB 입력용 ICH E2B(R3) XML (`.xml`)** — HL7 v3 ICSR (`MCCI_IN200100UV01` / `PORR_IN049016UV`) 표준 구조 및 필수 태그 사전 검증기 포함.

---

## 주요 기능

- **PDF 파싱 & E2B(R3) 추출**: `pdfplumber` / `PyMuPDF`로 텍스트 및 다중 페이지 표 추출. 원문에 없는 임상 수치·날짜는 추측하지 않고 `null`(미기재)로 유지.
- **유효 ICSR 4요소 자동 점검**: 환자, 의심약물, 이상사례, 보고자 충족 여부 및 누락/불명확 항목(`field_flags`) 자동 표시.
- **검토자 주도 MedDRA 코딩 (v0.1)**: 로컬 사전 미연동 상태에서 LLM 추천 후보를 참고용으로 제공하고, 검토자가 직접 LLT/PT 및 코드(선택)를 확정. (추후 로컬 MedDRA 사전 파일 연동 훅 구비)
- **PubMed 근거 문헌 스크리닝 (Anti-Hallucination Guard)**: 실제 NCBI E-utilities(`esearch` + `efetch`) 조회 결과만 허용하며, 발췌된 하이라이트 문장이 실제 PubMed 초록 원문에 존재하는지 코드로 검증.
- **의학적 평가 3요소**: 중대성(Seriousness), 인과관계(Relatedness — **시판후 기본 WHO-UMC 6단계** + **임상시험 이분법 Related/Not Related 병기**), 예측성(Expectedness).
- **LLM 추상화**: 기본값 **Google Gemini 무료 티어(`gemini-2.5-flash`)** 사용. `.env` 설정만으로 OpenAI / Anthropic / Mock 전환 가능.
- **테스트 모드 (Test Mode)**: 실제 환자 정보 없는 가상 시판후조사(PMS) CDMS SAE PDF를 내장 생성해 API 키 없이도 전체 파이프라인 테스트 가능.

---

## 빠른 시작 (Quick Start)

### 1. 환경 변수 설정
```bash
cp .env.example .env
# .env 파일에 GEMINI_API_KEY 입력 (미입력 시 테스트 모드에서 Mock LLM 폴백으로 동작)
```

### 2. 백엔드 실행 (FastAPI)
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 3. 프론트엔드 실행 (React + Vite)
```bash
cd frontend
npm install
npm run dev
```

브라우저에서 `http://localhost:5173` 접속 후 **"샘플 SAE 케이스로 전체 파이프라인 실행"** 버튼으로 즉시 테스트할 수 있습니다.

---

## 정식 MRR 템플릿(`.docx`) 교체 방법

추후 제공될 정식 MRR Word 양식에 [TEMPLATE_GUIDE.md](backend/app/exporters/mrr/TEMPLATE_GUIDE.md)에 정의된 Jinja2 변수를 배치한 뒤, `.env`에 경로만 지정하면 코드 변경 없이 즉시 적용됩니다.

```env
CUSTOM_MRR_TEMPLATE_PATH=/path/to/your_official_mrr_template.docx
```

---

## 테스트 실행

```bash
cd backend
.venv/bin/pytest -v
```
