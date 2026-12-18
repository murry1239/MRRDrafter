@echo off
setlocal enableextensions
chcp 65001 >nul
cd /d "%~dp0"

REM ============================================================
REM  MRRDrafter 0.2 - Windows desktop (.exe) build script
REM  Usage: build_exe.bat [--rebuild-ui]
REM ============================================================

set "REBUILD_UI=0"
if /I "%~1"=="--rebuild-ui" set "REBUILD_UI=1"

REM --- 1. Find Python 3.11+ ---
set "PYEXE="
py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
if not errorlevel 1 set "PYEXE=py -3"
if not defined PYEXE (
  python -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
  if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE (
  echo [ERROR] Python 3.11 or newer was not found. Install it from python.org and retry.
  exit /b 1
)

REM --- 2. Virtual environment + dependencies ---
if not exist "backend\.venv\Scripts\python.exe" (
  echo [INFO] Creating backend\.venv ...
  %PYEXE% -m venv backend\.venv
  if errorlevel 1 ( echo [ERROR] venv creation failed. & exit /b 1 )
)
echo [INFO] Installing backend\requirements-desktop.txt ...
"backend\.venv\Scripts\python.exe" -m pip install --upgrade pip
"backend\.venv\Scripts\python.exe" -m pip install -r backend\requirements-desktop.txt
if errorlevel 1 ( echo [ERROR] Dependency installation failed. & exit /b 1 )

REM --- 3. Frontend bundle (optional rebuild) ---
if "%REBUILD_UI%"=="1" (
  where npm >nul 2>&1
  if errorlevel 1 (
    echo [WARN] npm not found - skipping UI rebuild and using committed backend\static.
  ) else (
    echo [INFO] Rebuilding frontend ...
    pushd frontend
    call npm ci
    call npm run build
    popd
    echo [INFO] Sync frontend\dist to backend\static manually if not automated by your workflow.
  )
)
if not exist "backend\static\index.html" (
  echo [ERROR] backend\static\index.html is missing. Run: build_exe.bat --rebuild-ui
  exit /b 1
)

REM --- 4. PyInstaller (onedir, noconsole) ---
"backend\.venv\Scripts\pyinstaller.exe" --clean --noconfirm build_exe.spec
if errorlevel 1 ( echo [ERROR] PyInstaller build failed. & exit /b 1 )

REM --- 5. External user-facing skeleton (never copies .env or meddra.db) ---
set "OUT=dist\MRRDrafter"
if exist ".env.example" copy /Y ".env.example" "%OUT%\.env.example" >nul
if not exist "%OUT%\data" mkdir "%OUT%\data"
if not exist "%OUT%\logs" mkdir "%OUT%\logs"
if not exist "%OUT%\templates\mrr" mkdir "%OUT%\templates\mrr"

echo.
echo ============================================================
echo  Build complete: %OUT%\MRRDrafter.exe
echo  Next steps:
echo   1. Copy %OUT%\.env.example to %OUT%\.env and fill in your keys.
echo   2. Place your licensed meddra.db at %OUT%\data\meddra.db.
echo   3. Run %OUT%\MRRDrafter.exe  (log: %OUT%\logs\mrrdrafter.log).
echo ============================================================
endlocal
