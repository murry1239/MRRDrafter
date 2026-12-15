@echo off
setlocal
chcp 65001 >nul

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"

echo ============================================================
echo   MRRDrafter 0.2 - Windows One-Click Launcher
echo ============================================================
echo Folder: %ROOT_DIR%
echo.

REM 1. Find working Python
set "PY_CMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if not "%PY_CMD%"=="" goto :FOUND_PYTHON

python --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"
if not "%PY_CMD%"=="" goto :FOUND_PYTHON

echo [ERROR] Python 3.11+ was not found on this PC.
echo Please install Python from https://www.python.org/downloads/
echo Check "Add Python to PATH" during installation.
echo.
pause
exit /b 1

:FOUND_PYTHON
echo [1/3] Using Python:
%PY_CMD% --version
echo.

REM 2. Create .env from .env.example on first run
if exist "%ROOT_DIR%\.env" goto :CHECK_VENV
echo Creating .env from .env.example...
copy "%ROOT_DIR%\.env.example" "%ROOT_DIR%\.env" >nul

:CHECK_VENV
set "VENV_PY=%ROOT_DIR%\backend\.venv\Scripts\python.exe"

if exist "%VENV_PY%" goto :CHECK_DEPS
echo [2/3] Creating virtual environment in backend\.venv...
%PY_CMD% -m venv "%ROOT_DIR%\backend\.venv"
if errorlevel 1 goto :ERR_VENV

:CHECK_DEPS
"%VENV_PY%" -c "import uvicorn, fastapi, pdfplumber, openpyxl, httpx, pymupdf, docx, docxtpl, lxml" >nul 2>&1
if not errorlevel 1 goto :START_SERVER
echo [2/3] Installing or updating required Python packages...
"%VENV_PY%" -m pip install --upgrade pip
"%VENV_PY%" -m pip install -r "%ROOT_DIR%\backend\requirements.txt"
if errorlevel 1 goto :ERR_PIP
goto :START_SERVER

:ERR_VENV
echo [ERROR] Failed to create Python virtual environment.
echo.
pause
exit /b 1

:ERR_PIP
echo [ERROR] Failed to install Python packages.
echo Check internet connection or corporate proxy settings and try again.
echo.
pause
exit /b 1

:START_SERVER
echo [2/3] Python environment is ready.
echo.
call :CHECK_OLLAMA
echo [3/3] Starting MRRDrafter 0.2 server...
echo       Browser will open automatically at http://127.0.0.1:8000
echo.

"%VENV_PY%" "%ROOT_DIR%\backend\launch.py"

echo.
echo [INFO] MRRDrafter server stopped.
pause
exit /b 0

REM ------------------------------------------------------------
REM  Local AI (Ollama) check - optional. Used ONLY for the final Narrative step.
REM  Never blocks the app: if missing, the user can choose "no local AI" and write manually.
REM ------------------------------------------------------------
:CHECK_OLLAMA
set "OLLAMA_MODEL_NAME=qwen3:4b-instruct"
if exist "%ROOT_DIR%\.env" (
    for /f "usebackq tokens=1,* delims==" %%A in (`findstr /b /c:"OLLAMA_MODEL=" "%ROOT_DIR%\.env" 2^>nul`) do set "OLLAMA_MODEL_NAME=%%B"
)
set "OLLAMA_EXE="
where ollama >nul 2>&1
if not errorlevel 1 set "OLLAMA_EXE=ollama"
if "%OLLAMA_EXE%"=="" if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if "%OLLAMA_EXE%"=="" goto :OLLAMA_MISSING

"%OLLAMA_EXE%" list >"%TEMP%\mrr_ollama_list.txt" 2>nul
if errorlevel 1 goto :OLLAMA_NOT_RUNNING
findstr /b /i /c:"%OLLAMA_MODEL_NAME%" "%TEMP%\mrr_ollama_list.txt" >nul
if errorlevel 1 goto :OLLAMA_MODEL_MISSING

echo [AI] 로컬 AI 사용 가능: Ollama / %OLLAMA_MODEL_NAME%
echo.
exit /b 0

:OLLAMA_MISSING
echo ------------------------------------------------------------
echo [AI] Ollama 가 설치되어 있지 않습니다.
echo      Narrative 단계에서 로컬 AI 를 쓰려면 아래 명령으로 설치하세요.
echo        winget install Ollama.Ollama
echo        ollama pull %OLLAMA_MODEL_NAME%
echo      설치하지 않아도 됩니다: Narrative 단계에서 "미사용" 을 선택하고 직접 작성하면 됩니다.
echo ------------------------------------------------------------
echo.
ping -n 7 127.0.0.1 >nul
exit /b 0

:OLLAMA_NOT_RUNNING
echo ------------------------------------------------------------
echo [AI] Ollama 가 실행 중이 아닙니다. Ollama 앱을 실행한 뒤 다시 시작하거나,
echo      Narrative 단계에서 "미사용" 을 선택하고 직접 작성하세요.
echo ------------------------------------------------------------
echo.
ping -n 7 127.0.0.1 >nul
exit /b 0

:OLLAMA_MODEL_MISSING
echo ------------------------------------------------------------
echo [AI] 모델 %OLLAMA_MODEL_NAME% 이 설치되어 있지 않습니다.
echo      로컬 AI 를 쓰려면 아래 명령으로 설치하세요.
echo        ollama pull %OLLAMA_MODEL_NAME%
echo      설치하지 않으려면 Narrative 단계에서 "미사용" 을 선택하고 직접 작성하세요.
echo ------------------------------------------------------------
echo.
ping -n 7 127.0.0.1 >nul
exit /b 0
