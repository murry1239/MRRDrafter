@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"

echo ============================================================
echo   MRRDrafter 0.1 - Windows One-Click Launcher (Python Only)
echo   * No Node.js installation required!
echo ============================================================
echo Root folder: "%ROOT_DIR%"
echo.

REM 1. Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.11+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

REM 2. Create .env from .env.example on first run
if not exist "%ROOT_DIR%\.env" (
    echo [1/3] Creating .env from .env.example...
    copy "%ROOT_DIR%\.env.example" "%ROOT_DIR%\.env" >nul
    echo       Tip: Add GEMINI_API_KEY inside .env anytime.
    echo       (Test Mode works even without an API key via Mock fallback.)
)

REM 3. Set up Backend Python venv and install dependencies if needed
if not exist "%ROOT_DIR%\backend\.venv\Scripts\python.exe" (
    echo [2/3] Creating Python virtual environment in backend\.venv...
    python -m venv "%ROOT_DIR%\backend\.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create Python venv.
        pause
        exit /b 1
    )
    echo       Installing Python packages (first run only, ~1-2 min)...
    "%ROOT_DIR%\backend\.venv\Scripts\pip.exe" install --upgrade pip
    "%ROOT_DIR%\backend\.venv\Scripts\pip.exe" install -r "%ROOT_DIR%\backend\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install Python packages.
        pause
        exit /b 1
    )
) else (
    echo [2/3] Python virtual environment ready.
)

REM 4. Start unified FastAPI server (API + Web UI on port 8000)
echo [3/3] Starting MRRDrafter server on http://localhost:8000 ...
start "MRRDrafter 0.1 Server (8000)" cmd /k "cd /d ""%ROOT_DIR%\backend"" && .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

echo.
echo Waiting 3 seconds for server to initialize, then opening browser...
timeout /t 3 /nobreak >nul
start "" "http://localhost:8000"

echo.
echo ============================================================
echo   MRRDrafter 0.1 is running!
echo   Web UI : http://localhost:8000
echo   API Doc: http://localhost:8000/docs
echo   Close the server window when you are done.
echo ============================================================
pause
