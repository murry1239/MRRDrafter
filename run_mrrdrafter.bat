@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"

echo ============================================================
echo   MRRDrafter 0.1 - Windows One-Click Launcher
echo ============================================================
echo Root folder: "%ROOT_DIR%"
echo.

REM 1. Check Python & Node.js
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.11+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

where npm >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js / npm is not installed or not in PATH.
    echo Please install Node.js LTS from https://nodejs.org/
    pause
    exit /b 1
)

REM 2. Create .env from .env.example on first run
if not exist "%ROOT_DIR%\.env" (
    echo [1/4] Creating .env from .env.example...
    copy "%ROOT_DIR%\.env.example" "%ROOT_DIR%\.env" >nul
    echo       Tip: You can add GEMINI_API_KEY inside .env anytime.
    echo       (Test Mode works even without an API key via Mock fallback.)
)

REM 3. Set up Backend Python venv and install dependencies if needed
if not exist "%ROOT_DIR%\backend\.venv\Scripts\python.exe" (
    echo [2/4] Creating Python virtual environment in backend\.venv...
    python -m venv "%ROOT_DIR%\backend\.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create Python venv.
        pause
        exit /b 1
    )
    echo       Installing backend Python packages (first run only, ~1-2 min)...
    "%ROOT_DIR%\backend\.venv\Scripts\pip.exe" install --upgrade pip
    "%ROOT_DIR%\backend\.venv\Scripts\pip.exe" install -r "%ROOT_DIR%\backend\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install backend Python packages.
        pause
        exit /b 1
    )
) else (
    echo [2/4] Backend virtual environment ready.
)

REM 4. Install Frontend npm dependencies if needed
if not exist "%ROOT_DIR%\frontend\node_modules" (
    echo [3/4] Installing frontend npm packages (first run only)...
    pushd "%ROOT_DIR%\frontend"
    call npm install
    if errorlevel 1 (
        popd
        echo [ERROR] Failed to install frontend npm packages.
        pause
        exit /b 1
    )
    popd
) else (
    echo [3/4] Frontend node_modules ready.
)

REM 5. Start Backend and Frontend in separate windows
echo [4/4] Starting MRRDrafter Backend (port 8000) and Frontend (port 5173)...
start "MRRDrafter Backend (8000)" cmd /k "cd /d ""%ROOT_DIR%\backend"" && .venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000"
start "MRRDrafter Frontend (5173)" cmd /k "cd /d ""%ROOT_DIR%\frontend"" && npm run dev"

echo.
echo Waiting 4 seconds for servers to initialize, then opening browser...
timeout /t 4 /nobreak >nul
start "" "http://localhost:5173"

echo.
echo ============================================================
echo   MRRDrafter 0.1 is running!
echo   Web UI : http://localhost:5173
echo   API Doc: http://localhost:8000/docs
echo   Close the two server windows when you are done.
echo ============================================================
pause
