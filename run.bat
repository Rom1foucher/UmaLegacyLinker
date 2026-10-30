@echo off
setlocal
cd /d "%~dp0"

rem Resolve the same PATH Python used by build_windows_qt.ps1 (including an
rem activated virtual environment), then use its windowed sibling.
set "ULL_PYTHON="
where python >nul 2>nul
if %errorlevel%==0 (
    for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)" 2^>nul') do set "ULL_PYTHON=%%P"
)
if not defined ULL_PYTHON (
    where py >nul 2>nul
    if not errorlevel 1 (
        for /f "delims=" %%P in ('py -c "import sys; print(sys.executable)" 2^>nul') do set "ULL_PYTHON=%%P"
    )
)
if not defined ULL_PYTHON (
    echo Python was not found. Install Python and requirements-qt.txt.
    pause
    exit /b 1
)

for %%P in ("%ULL_PYTHON%") do set "ULL_PYTHON_DIR=%%~dpP"
if exist "%ULL_PYTHON_DIR%pythonw.exe" (
    start "" "%ULL_PYTHON_DIR%pythonw.exe" "%~dp0qt_app.py"
    goto :eof
)
"%ULL_PYTHON%" "%~dp0qt_app.py"
if errorlevel 1 pause
