# MRRDrafter 0.2 — Windows 단독 데스크톱 앱 (`feat/desktop-exe`)

[![Windows 단독 앱(.exe) 다운로드](https://img.shields.io/badge/Download-Windows%20단독%20앱%20(.exe%20ZIP)-16a34a?style=for-the-badge&logo=windows)](https://github.com/murry1239/MRRDrafter/releases/latest/download/MRRDrafter-win64.zip)
[![GitHub Releases](https://img.shields.io/badge/GitHub-Releases%20목록%20보기-2563eb?style=for-the-badge&logo=github)](https://github.com/murry1239/MRRDrafter/releases/latest)
[![소스 ZIP 다운로드](https://img.shields.io/badge/Source-feat%2Fdesktop--exe%20ZIP-475569?style=for-the-badge&logo=github)](https://github.com/murry1239/MRRDrafter/archive/refs/heads/feat/desktop-exe.zip)

**MRRDrafter 0.2 (`feat/desktop-exe` 브랜치)**는 검은 명령 프롬프트(CMD) 창과 웹 브라우저 없이 **일반 Windows 프로그램 창(`MRRDrafter.exe`, Edge WebView2 기반)**으로 바로 실행되는 배포 전용 버전입니다.

CDMS SAE 보고서(**PDF 기본** · **다건 Excel 지원**)를 **100% 로컬 Zero-AI · Zero-PII**로 파싱해 **ICH E2B(R3) XML**을 만들고, **문헌검색기4MRR**로 공개 문헌을 검색·분석한 뒤 사용자가 직접 인과성·예측성을 작성해 **MRR 초안(`.docx`, 양식 `PV08B-V03`)**과 **E2B(R3) XML(`.xml`)**을 단일 화면(1~5단계)에서 완성합니다.

*(기존 CMD + 웹 브라우저 방식은 `main` 브랜치에서 그대로 유지되며, 이 브랜치에서도 `run_mrrdrafter.bat`으로 동일하게 실행할 수 있습니다.)*

---

## 1. 다운로드 링크

| 대상 사용자 | 다운로드 / 획득 방법 | 사전 설치 필요 여부 |
|---|---|---|
| **일반 사용자 (Windows 단독 `.exe` 바로 실행)** | [**GitHub Releases 최신 배포판 다운로드 (`MRRDrafter-win64.zip`)**](https://github.com/murry1239/MRRDrafter/releases/latest/download/MRRDrafter-win64.zip) · ([전체 릴리스 페이지](https://github.com/murry1239/MRRDrafter/releases/latest)) | **없음** (Python · Git · Node.js 불필요) |
| **직접 `.exe` 빌드하려는 담당자 (ZIP)** | [feat/desktop-exe 브랜치 ZIP 내려받기 (MRRDrafter-feat-desktop-exe.zip)](https://github.com/murry1239/MRRDrafter/archive/refs/heads/feat/desktop-exe.zip) | **Python 3.11 이상** ([공식 다운로드](https://www.python.org/downloads/windows/)) |
| **Git으로 브랜치 내려받기** | `git clone -b feat/desktop-exe https://github.com/murry1239/MRRDrafter.git` | **Python 3.11 이상** + Git |

---

## 2. 설치 및 실행 방법

### 방법 A. 빌드된 배포 폴더(`MRRDrafter.exe`)를 내려받은 일반 사용자

1. [**GitHub Releases 최신 배포판 (`MRRDrafter-win64.zip`)**](https://github.com/murry1239/MRRDrafter/releases/latest/download/MRRDrafter-win64.zip)을 내려받아 **한글과 공백이 없는 짧은 영문 경로**에 압축 해제합니다.
   - 권장: `C:\MRRDrafter` 또는 `D:\MRRDrafter`
   - 피할 경로: `바탕화면`, `OneDrive` 동기화 폴더, `C:\Program Files\`
2. 아래 **3. `.env` 설정**과 **4. `meddra.db` 복사**를 완료합니다.
3. 폴더 안의 **`MRRDrafter.exe`** 를 더블클릭합니다.
   - 검은 CMD 창이나 크롬/엣지 브라우저 없이 **전용 Windows 앱 창**이 바로 열립니다.
   - 창 오른쪽 위 `X` 버튼을 누르면 백그라운드 서버도 함께 안전하게 종료됩니다.

### 방법 B. 소스에서 직접 `MRRDrafter.exe` 빌드하기 (담당자/개발자용)

> 사전 준비: **Python 3.11 이상** 설치 ([python.org](https://www.python.org/downloads/windows/) 설치 시 **`Add python.exe to PATH`** 체크 필수). 빌드된 웹 UI(`backend\static`)가 이미 포함되어 있어 Node.js는 필요하지 않습니다.

1. [feat/desktop-exe 브랜치 ZIP](https://github.com/murry1239/MRRDrafter/archive/refs/heads/feat/desktop-exe.zip)을 내려받아 `C:\MRRDrafter_src`에 압축을 풉니다.
2. 폴더 안의 **`build_exe.bat`** 을 더블클릭(또는 CMD에서 실행)합니다.
   - 프론트엔드 소스(`frontend/`)를 수정한 뒤 UI까지 다시 빌드하려면 `build_exe.bat --rebuild-ui`로 실행합니다.
3. 빌드가 끝나면 **`dist\MRRDrafter\`** 폴더가 생성됩니다.
   - 실행 파일: `dist\MRRDrafter\MRRDrafter.exe`
   - 이 `dist\MRRDrafter\` 폴더 전체를 압축해 팀원 PC에 배포하면 됩니다(※ 배포 전 본인 `.env`와 환자 케이스가 들어있지 않은지 확인하세요).

### 참고: 기존 CMD + 웹 브라우저 방식으로 실행하고 싶을 때

소스 폴더에서 **`run_mrrdrafter.bat`** 을 더블클릭하면 기존과 동일하게 `http://127.0.0.1:8000` 웹 브라우저로 실행됩니다.

---

## 3. `.env` 파일 위치와 생성 방법

`.env` 파일은 **외부 문헌검색 AI API 키, Consensus API 키, 오픈액세스 다운로드 이메일** 등을 보관하는 설정 파일입니다. 보안상 GitHub 및 `.exe` 내부에는 포함되지 않습니다.

### 파일 위치

- **`.exe` 배포판 실행 시**: `MRRDrafter.exe`와 **같은 폴더** (`MRRDrafter\.env`)
- **소스 폴더(`run_mrrdrafter.bat`) 실행 시**: 프로젝트 최상위 폴더 (`MRRDrafter_src\.env`)

### 생성 및 입력 방법

1. 같은 폴더에 있는 **`.env.example`** 파일을 복사해 파일 이름을 **`.env`** 로 바꿉니다.
   - Windows 탐색기에서 확장자가 안 보이면 상단 **보기 → 표시 → 파일 확장명**을 켜고 `.env.txt`가 아닌 **`.env`** 로 저장하세요.
2. `.env` 파일을 **메모장**으로 열어 필요한 항목만 채우고 저장합니다.

```ini
# 외부 AI 문헌검색·요약 설정 (문헌검색기4MRR에서만 사용, 환자 개인정보 미전송)
LLM_PROVIDER=gemini
GEMINI_API_KEY=여기에_API_키_입력
GEMINI_MODEL=gemini-3.5-flash-lite

# PubMed / Unpaywall 오픈액세스 원문 다운로드용 (본인 사내 이메일 권장)
NCBI_EMAIL=your.name@company.com
UNPAYWALL_EMAIL=your.name@company.com

# Consensus 문헌검색 사용 시 (선택 — 앱 화면에서도 입력 가능)
CONSENSUS_API_KEY=

# 오프라인 로컬 MedDRA DB 경로 (기본값 유지 권장)
MEDDRA_DB_PATH=data/meddra.db

# 로컬 AI(Ollama) 사용 시 (선택 — 설치하지 않아도 정상 동작)
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3:4b-instruct
```

> **팁:** `GEMINI_API_KEY` 등 문헌검색 AI 키는 `.env`를 직접 수정하지 않고, `MRRDrafter.exe` 실행 후 화면 상단의 **문헌검색기 AI 설정** 버튼에서 바로 입력·저장할 수도 있습니다.

---

## 4. `meddra.db` 저장 폴더 안내 (오프라인 MedDRA 29.1)

MedDRA는 유료 라이선스 사전이므로 GitHub 저장소와 `.exe` 번들에 포함되지 않습니다. 사내 PV 담당자에게 전달받은 **`meddra.db`**(영문 + 한국어 MedDRA 29.1) 파일을 아래 위치에 복사해 넣으세요.

### 배포 폴더 구조 (`MRRDrafter.exe` 기준)

```text
MRRDrafter/
  MRRDrafter.exe          <-- 더블클릭으로 실행
  .env                    <-- .env.example을 복사해 생성 (API 키 설정)
  .env.example            <-- 설정 예시 파일
  _internal/              <-- PyInstaller 번들 폴더 (수정·삭제 금지)
  data/
    meddra.db             <-- [필수 권장] 사내 MedDRA 29.1 DB 파일을 여기에 복사
    cases/                <-- 작업 중인 임시 케이스 및 다운로드 문헌 저장 위치
  templates/
    mrr/                  <-- (선택) 사내 PV08B-V03 양식(.docx)을 여기에 복사
  logs/
    mrrdrafter.log        <-- 실행·오류 로그 자동 기록 (문제 발생 시 확인)
```

- `data\meddra.db` 파일이 없어도 프로그램은 오류 없이 실행되며, 상단에 **`MedDRA DB 미적재`** 안내만 표시됩니다.
- 파일을 복사한 뒤 프로그램을 다시 열거나 새로고침하면 상단이 **`MedDRA 29.1`** 로 바뀌고 이상사례·병력 코딩 시 오프라인 검색을 바로 사용할 수 있습니다.
- **PV08B MRR 공식 양식(선택)**: 사내 양식은 보안상 배포본에 포함되지 않습니다. 양식이 없으면 기본 범용 양식으로 출력되며, 아래 방법 중 하나로 등록하면 공식 PV08B-V03 서식으로 출력됩니다.
  - **앱에서 1회 업로드(권장)**: 5단계 MRR `.docx` 다운로드 위쪽의 **PV08B MRR 양식 설정** 막대에서 **PV08B 양식(.docx) 업로드**를 누릅니다. `data\mrr_template\`에 저장되며 "전체 삭제"를 해도 유지됩니다(**양식 교체** / **업로드 제거** 가능).
  - **폴더에 직접 복사**: `MRRDrafter.exe` 옆 `templates\mrr\` 폴더에 `.docx`를 넣거나, `PV08B*.docx` 파일을 `MRRDrafter.exe`와 같은 폴더에 둡니다.
  - 적용 우선순위: `.env`의 `CUSTOM_MRR_TEMPLATE_PATH` → 앱 업로드 → `templates\mrr\` → `.exe` 옆 `PV08B*.docx` → 기본 범용 양식.
- 새 MedDRA 버전(ASCII `.asc` 원본)을 직접 적재해야 하는 관리자는 소스 폴더에서 아래 명령으로 `data\meddra.db`를 생성할 수 있습니다.

```bat
py scripts\load_meddra.py --version 29.1 --en "D:\01 DL\04 MedDRA\MedDRA_29_1_English_v2" --ko "D:\01 DL\04 MedDRA\MedDRA_29_1_Korean_26.10.30"
```

---

## 5. 간단한 사용 방법 (단일 화면 1~5단계)

`MRRDrafter.exe`를 실행하면 상단에 **1~5단계 순서**가 표시됩니다. 왼쪽부터 순서대로 진행하면 최종 MRR 초안과 E2B(R3) XML이 완성됩니다.

1. **1. 업로드**
   - **SAE Report PDF 업로드**(단건 PDF, 취소선·삭제 행 자동 제외) 또는 **CDMS SAE Excel 데이터셋 업로드**(다건 일괄 변환)로 파일을 올립니다.
   - 여러 케이스가 있을 때는 목록을 클릭해 전환하며, 작업이 끝난 케이스는 `×`(개별 삭제) 또는 **전체 삭제**로 정리합니다.
2. **2. 로컬 JSON 및 수정**
   - 100% 로컬 Python이 추출한 환자·병력·이상사례·검사치·약물 정보를 검토·수정합니다.
   - **이상사례 · MedDRA · 검사** 탭에서 오프라인 MedDRA 29.1 용어를 검색해 코딩하고, **Narrative 탭**에서 Case Narrative를 작성·수정합니다.
3. **3. E2B XML**
   - 확정된 JSON으로 **ICH E2B(R3) XML**을 생성하고 필수 태그·날짜 형식·MedDRA LLT 코드 누락 여부를 사전 검증합니다.
4. **4. 문헌검색기4MRR**
   - 의심약물(성분명)과 이상사례명으로 **PubMed** 또는 **Consensus** 중 하나를 선택해 검색합니다.
   - 검색 결과를 화면과 Excel(`.xlsx`, `문헌정리` + `원문 초록` 2시트)로 검토한 뒤 채택할 문헌 번호(예: `1, 3, 5-7`)를 입력합니다. 오픈액세스 원문은 자동 저장되며 유료 논문은 **PDF 수동 첨부**로 추가할 수 있습니다.
   - **문헌조사 작성**을 실행하면 외부 AI가 선택 문헌의 발생률·병태생리·인과관계 근거를 정리해 초안을 만듭니다(환자 개인정보 미전송).
5. **5. 인과성·예측성 및 최종 MRR / XML 출력**
   - 담당자가 **인과성 평가(Causality)**와 **예측성 평가(Expectedness)**를 직접 작성하고 `[문헌조사]` 내용을 최종 확인합니다.
   - **MRR 초안(`.docx`, 양식 `PV08B-V03`)**과 **E2B(R3) XML(`.xml`)** 버튼을 눌러 Windows 저장 창에서 원하는 폴더에 저장합니다.
   - 업무 마무리 시 1단계의 **개별 삭제 / 전체 삭제** 버튼으로 PC에 남은 임시 환자 파일을 비워두세요(AI API 키 설정은 유지됩니다).

---

## 6. 문제 발생 시 확인 사항

- **Windows SmartScreen("Windows의 PC 보호") 경고가 뜰 때**: `추가 정보` → `실행`을 클릭합니다.
- **오류 원인을 확인하고 싶을 때**: 검은 창이 숨겨져 있으므로 `MRRDrafter\logs\mrrdrafter.log` 파일을 메모장으로 열어 마지막 오류 메시지를 확인해 담당자에게 전달하세요.
- **파일 저장이 안 될 때**: `MRRDrafter` 폴더가 `C:\Program Files\`나 `OneDrive` 안에 있지 않은지 확인하고, `C:\MRRDrafter` 같은 일반 영문 폴더로 옮겨 실행하세요.
