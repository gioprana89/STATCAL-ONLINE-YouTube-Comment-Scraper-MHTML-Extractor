@echo off
setlocal
cd /d "%~dp0"
title STATCAL ONLINE - YouTube Comment Scraper and MHTML Extractor

echo ============================================================
echo STATCAL ONLINE - YouTube Comment Scraper and MHTML Extractor
echo First-time installation and launch
echo ============================================================

where py >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_CMD=py"
) else (
    where python >nul 2>nul
    if %errorlevel% neq 0 (
        echo Python was not found. Install Python 3.10 or newer first.
        echo During installation, activate "Add Python to PATH".
        pause
        exit /b 1
    )
    set "PYTHON_CMD=python"
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating the virtual environment...
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 goto :error
)

call ".venv\Scripts\activate.bat"
echo Upgrading pip...
python -m pip install --upgrade pip
if errorlevel 1 goto :error

echo Installing application requirements...
pip install -r requirements.txt
if errorlevel 1 goto :error

echo Starting the application...
streamlit run main.py
exit /b 0

:error
echo.
echo Installation or startup failed. Review the message above.
pause
exit /b 1
