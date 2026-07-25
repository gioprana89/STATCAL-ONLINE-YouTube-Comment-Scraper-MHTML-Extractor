@echo off
setlocal
cd /d "%~dp0"
title STATCAL ONLINE - YouTube Comment Scraper and MHTML Extractor

if not exist ".venv\Scripts\streamlit.exe" (
    echo The local environment has not been installed yet.
    echo Opening the first-time installer...
    call "Install and Run.bat"
    exit /b %errorlevel%
)

call ".venv\Scripts\activate.bat"
streamlit run main.py
if errorlevel 1 pause
