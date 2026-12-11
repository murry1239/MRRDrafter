@echo off
setlocal
chcp 65001 >nul

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"

echo ============================================================
echo   MRRDrafter 0.1 - Windows One-Click Launcher (Python Only)
echo ============================================================
echo Folder: %ROOT_DIR%
echo.

REM 1. Find working Python (handles Windows Store python stub cleanly)
set "PY_CMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"

if "%PY_CMD%"=="" (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python 3.11+ was not found on this PC.
    echo Please install Python from https://www.python.org/downloads/
    echo (Be sure to check "Add Python to PATH" during installation.)
    echo.
    pause
    exit /b 1
)

echo [1/3] Using Python:
%PY_CMD% --version
echo.

REM 2. Create .env from .env.example on first run
if not exist "%ROOT_DIR%\.env" (
    echo Creating .env from .env.example...
    copy "%ROOT_DIR%\.env.example" "%ROOT_DIR%\.env" >nul
)

REM 3. Create venv & install requirements if uvicorn is not yet installed
set "VENV_PY=%ROOT_DIR%\backend\.venv\Scripts\python.exe"
set "VENV_UVICORN=%ROOT_DIR%\backend\.venv\Scripts\uvicorn.exe"

if not exist "%VENV_PY%" (
    echo [2/3] Creating virtual environment in backend\.venv...
    %PY_CMD% -m venv "%ROOT_DIR%\backend\.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create Python virtual environment.
        echo.
        pause
        exit /b 1
    )
)

if not exist "%VENV_UVICORN%" (
    echo [2/3] Installing Python packages (first run only, ~1-2 min)...
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r "%ROOT_DIR%\backend\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install Python packages.
        echo Check your internet connection or proxy settings and try again.
        echo.
        pause
        exit /b 1
    )
) else (
    echo [2/3] Python environment is ready.
)

echo.
echo [3/3] Starting MRRDrafter 0.1 server...
echo       Browser will open automatically at http://127.0.0.1:8000
echo.

"%VENV_PY%" "%ROOT_DIR%\backend\launch.py"

echo.
echo [INFO] MRRDrafter server stopped.
pause
