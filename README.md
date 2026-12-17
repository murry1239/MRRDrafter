# MRRDrafter 0.2

[![외부 배포용 ZIP 다운로드](https://img.shields.io/badge/Download-외부%20배포용%20ZIP%20(최신%20버전)-2563eb?style=for-the-badge&logo=github)](https://github.com/murry1239/MRRDrafter/archive/refs/heads/main.zip)

> **바로 다운로드 (Git · Node.js 설치 불필요):** [MRRDrafter 최신 외부 배포용 ZIP 내려받기 (`MRRDrafter-main.zip`)](https://github.com/murry1239/MRRDrafter/archive/refs/heads/main.zip)  
> 압축 해제 후 폴더 안의 **`run_mrrdrafter.bat`** 을 더블클릭하면 **Python 3.11+**만으로 즉시 실행됩니다 (`http://127.0.0.1:8000` 자동 열림).

CDMS에서 추출한 **SAE Report PDF (기본)** 또는 **다건 SAE Excel 데이터셋(`.xlsx`)**을 입력받아 **100% 로컬 Zero-AI & Zero-PII 파싱(pdfplumber / openpyxl + Pydantic)**으로 JSON 및 **ICH E2B(R3) XML**을 작성하고, **문헌검색기4MRR (`LTR-ID` `문헌검색기4MRR` 브랜치 연계 · 유일한 AI 사용 구간)**으로 문헌 검색·엑셀 검토·번호 선택 후 사용자가 직접 인과성·예측성을 판단하여 **MRR 초안(`.docx`, 양식 `PV08B-V03`)**과 **E2B(R3) XML**을 **단일 화면(1~6단계)**에서 완성하는 약물감시(PV) 웹 애플리케이션입니다.

1. **Medical Review Report (MRR) 초안 (`.docx`, 양식 `PV08B-V03`)** — 제공된 `PV08B-V03` 원본 Word 양식을 베이스 템플릿으로 사용하여 머리글·바닥글·로고·레거시 체크박스 서식을 그대로 유지하며 데이터를 채웁니다.
2. **SafetyDB 입력용 ICH E2B(R3) XML (`.xml`)** — HL7 v3 ICSR (`MCCI_IN200100UV01` / `PORR_IN049016UV`) 표준 구조 및 필수 태그/날짜 형식 사전 검증기 포함.
3. **문헌검색기4MRR 검색 결과 Excel (`.xlsx`)** — `LTR-ID`(`문헌검색기4MRR` 브랜치)와 동일한 `문헌정리` + `원문 초록` 2시트 형식(번호 `1..N`), 검토 후 선택 번호 입력으로 MRR 근거 문헌 반영.

---

## 주요 기능 (v0.2 단일 화면 1~6단계 통합)

- **Step 1 · PDF 기본 + 다건 SAE Excel 업로드**:
  - 모든 과제에서 제공되는 **PDF 분석이 기본**이며, CDMS 다건 SAE 데이터셋 Excel(`SAE_PI`/`SAE_RI`/`SAE_SI`/`SAE_AE`/`SAE_IP`/`SAE_CM`/`SAE_LB`/`SAE_MH`/`SAE_NC`/`SAE_GV`) 일괄 파싱 및 케이스 즉시 전환 지원
- **Step 2~3 · 100% Zero-AI & Zero-PII 로컬 파싱 → Pydantic JSON**:
  - 순수 Python(`pdfplumber` + `PyMuPDF` 취소선/삭제행 제외 + `openpyxl` + `Pydantic`)만으로 외부 AI 전송 없이 100% 로컬 JSON 변환 및 다운로드 지원
  - 부분 날짜(`1950-05-UK`, `2025-01-UK`, `UKUK-UK-UK`) 원문 보존 및 E2B 표준 부분날짜 변환, 유효 ICSR 4요소 자동 점검
- **Step 4 · JSON → ICH E2B(R3) XML 검증 및 작성**:
  - 로컬 파싱 JSON으로부터 즉시 E2B(R3) XML 사전 검증, 미리보기, 다운로드
- **Step 5 · 문헌검색기4MRR (유일한 AI 사용 구간) · Excel 출력 · 번호 선택**:
  - `[의심약물명(또는 성분명) + 이상사례명]` 조합 검색 (PubMed · KoreaMed · RISS, 단독 앱은 국회도서관 포함)
  - AI는 공개 논문 제목/초록 한글 번역·요약에만 사용(환자 PII 미전송), Excel(`.xlsx`) 다운로드 후 채택할 문헌 번호(`1, 3, 5-7`) 입력
- **Step 6 · 사용자 주도 인과성·예측성 평가 및 최종 출력**:
  - Step 1~5 작업물과 선택 문헌을 보며 사용자가 직접 WHO-UMC / Related·Not Related 인과성, Expectedness, Section B Medical Review 작성 후 최종 XML / MRR `.docx` 출력

---

## 외부 배포용 ZIP 다운로드 및 빠른 시작 (Quick Start)

### 1. 일반 사용자 · Windows 원클릭 실행 (가장 쉬운 방법 — Git · Node.js 불필요)

> 사전 준비: **Python 3.11 이상**만 설치되어 있으면 됩니다 ([python.org](https://www.python.org/downloads/) 설치 시 `Add Python to PATH` 체크).

1. 아래 링크를 클릭해 최신 외부 배포용 ZIP 파일을 내려받습니다.
   - **[MRRDrafter 최신 외부 배포용 ZIP 다운로드 (`MRRDrafter-main.zip`)](https://github.com/murry1239/MRRDrafter/archive/refs/heads/main.zip)**
2. 내려받은 ZIP 파일의 압축을 원하는 폴더에 풉니다.
3. 압축을 푼 폴더 안의 **`run_mrrdrafter.bat`** 파일을 **더블클릭**합니다.
   - 최초 실행 시 `.env` 생성, Python 가상환경(`backend\.venv`) 구성 및 필수 패키지 설치 후 서버를 자동으로 띄우고 브라우저(**`http://127.0.0.1:8000`**)를 엽니다. (빌드된 웹 UI가 포함되어 있어 Node.js 설치가 필요 없습니다.)
4. 외부 AI 문헌 요약 기능을 쓰려면 화면 상단의 **AI 설정**에서 API 키를 입력하거나, 프로젝트 폴더의 `.env` 파일을 메모장으로 열어 `GEMINI_API_KEY=`(또는 `OPENAI_API_KEY=` / `ANTHROPIC_API_KEY=`) 뒤에 키를 입력·저장한 뒤 서버 창을 재시작하면 됩니다.

### 2. Git으로 내려받아 실행 (업데이트가 잦은 경우)
```bat
git clone https://github.com/murry1239/MRRDrafter.git
cd MRRDrafter
run_mrrdrafter.bat
```
- 이후 최신 버전으로 업데이트할 때는 폴더에서 `git pull` 후 `run_mrrdrafter.bat`을 다시 실행하면 됩니다.

### 3. 개발자용 Windows `cmd` 수동 실행 (프론트엔드 개발 서버 포함, 창 2개)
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

브라우저에서 **`http://127.0.0.1:8000`**(원클릭 실행) 또는 **`http://localhost:5173`**(개발 서버 실행) 접속 후:
- 실무 SAE Report PDF → **"1. CDMS SAE Report PDF 업로드"**에 직접 업로드
- 샘플 테스트 → **"샘플 SAE 케이스로 전체 파이프라인 실행 (테스트 모드)"** 버튼 클릭

---

## 자동화 테스트 실행

```bash
cd backend
.venv/bin/pytest -v
```
