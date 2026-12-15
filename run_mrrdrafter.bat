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
echo [3/3] Starting MRRDrafter 0.2 server...
echo       Browser will open automatically at http://127.0.0.1:8000
echo.

"%VENV_PY%" "%ROOT_DIR%\backend\launch.py"

echo.
echo [INFO] MRRDrafter server stopped.
pause
exit /b 0
