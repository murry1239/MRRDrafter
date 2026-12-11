# MRRDrafter 0.1

CDMS에서 추출한 **SAE Report (PDF)**를 입력받아 **ICH E2B(R3) 구조화 추출**, **실제 PubMed(NCBI E-utilities) 문헌 스크리닝**, **Human-in-the-Loop(HITL) 의학 검토 및 수정**을 거쳐 아래 두 가지 결과물을 생성하는 약물감시(PV) 웹 애플리케이션입니다.

1. **Medical Review Report (MRR) 초안 (`.docx`, 양식 `PV08B-V03`)** — 제공된 `PV08B-V03` 원본 Word 양식을 베이스 템플릿으로 사용하여 머리글·바닥글·로고·레거시 체크박스 서식을 그대로 유지하며 데이터를 채웁니다.
2. **SafetyDB 입력용 ICH E2B(R3) XML (`.xml`)** — HL7 v3 ICSR (`MCCI_IN200100UV01` / `PORR_IN049016UV`) 표준 구조 및 필수 태그/날짜 형식 사전 검증기 포함.

---

## 주요 기능 (2차 명세 반영)

- **CDMS 9블록 SAER PDF 파싱 & 예외 처리**:
  - `A. 연구 정보` ~ `H. 병용약물 정보` + `연구책임자 서명` 구조 정밀 파싱 및 동적 `과제번호(Protocol No.)` 추출
  - **취소선/연분홍 음영(삭제 처리된 행) 자동 제외** 및 HITL 참고용 감사 로그 표시
  - 공백 행 자동 스킵, `◉`/`☑` vs `○`/`☐` 판독, `국문[[English]]` 이중 대괄호 분리, 병용약물 투여목적 접두어(`병력(4^...`) 정제
  - 부분 날짜(`1950-05-UK`, `2013-UK-UK`) 원문 보존(MRR) 및 표준 부분날짜(`195005`, `2013`) 변환(E2B XML)
- **유효 ICSR 4요소 자동 점검**: 환자, 의심약물, 이상사례, 보고자 충족 여부 및 누락/확인 필요 항목 자동 표시
- **검토자 주도 MedDRA 코딩 (v0.1)**: 로컬 사전 미연동 상태에서 LLM 추천 후보를 참고용으로 제공하고 검토자가 직접 LLT/PT 확정
- **PubMed 근거 문헌 스크리닝 (Anti-Hallucination Guard)**: 실제 NCBI E-utilities(`esearch` + `efetch`) 조회 문헌과 초록 원문 일치 문장만 채택
- **의학적 평가 3요소 + PV08B-V03 Section B**: 중대성, 인과관계(**WHO-UMC 6단계** + **Related/Not Related**), 예측성(`IB` / `Product Information` / `Other`), 보고 기한(`MFDS` / 15일 자동 계산), 독립 편집 가능한 `Section B. Medical Review`
- **LLM 추상화**: 기본값 **Google Gemini 무료 티어(`gemini-2.5-flash`)** 사용. API 키 미설정 시 Mock 폴백으로 테스트 모드 실행 가능

---

## 빠른 시작 (Quick Start)

### Windows 사용자 (가장 쉬운 방법 — 원클릭 실행)

1. `cmd`를 열고 프로젝트를 내려받습니다.
```bat
git clone https://github.com/murry1239/MRRDrafter.git
cd MRRDrafter
```
2. 폴더 안의 **`run_mrrdrafter.bat`** 파일을 **더블클릭**합니다.
   - 최초 실행 시 `.env` 생성, Python 가상환경(`backend\.venv`) 설치, 프론트엔드 패키지(`npm install`) 설치 후 백엔드(`8000`)와 프론트엔드(`5173`)를 자동으로 띄우고 브라우저(`http://localhost:5173`)를 엽니다.
3. Gemini API 키를 적용하려면 프로젝트 폴더의 `.env` 파일을 메모장으로 열어 `GEMINI_API_KEY=` 뒤에 키를 입력하고 저장한 뒤 서버 창을 재시작하면 됩니다.

### Windows `cmd` 수동 실행 (창 2개)
```bat
REM 1) .env 생성 (최초 1회)
copy .env.example .env

REM 2) cmd 창 1 — 백엔드 실행
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

REM 3) cmd 창 2 — 프론트엔드 실행
cd frontend
npm install
npm run dev
```

### macOS / Linux 실행
```bash
cp .env.example .env

# 터미널 1 — 백엔드
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 터미널 2 — 프론트엔드
cd frontend
npm install
npm run dev
```

브라우저에서 **`http://localhost:5173`** 접속 후:
- 실무 SAE Report PDF → **"1. CDMS SAE Report PDF 업로드"**에 직접 업로드
- 샘플 테스트 → **"샘플 SAE 케이스로 전체 파이프라인 실행 (테스트 모드)"** 버튼 클릭

---

## 자동화 테스트 실행

```bash
cd backend
.venv/bin/pytest -v
```
