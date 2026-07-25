@echo off
setlocal
cd /d "%~dp0"
set "APPDIR=%~dp0"
set "TARGET=%~dp0Run App.bat"
set "ICON=%~dp0app_icon.ico"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$desktop=[Environment]::GetFolderPath('Desktop');" ^
  "$shell=New-Object -ComObject WScript.Shell;" ^
  "$shortcut=$shell.CreateShortcut((Join-Path $desktop 'STATCAL ONLINE - YouTube Comment Extractor.lnk'));" ^
  "$shortcut.TargetPath='%TARGET%';" ^
  "$shortcut.WorkingDirectory='%APPDIR%';" ^
  "$shortcut.IconLocation='%ICON%';" ^
  "$shortcut.Description='STATCAL ONLINE - YouTube Comment Scraper and MHTML Extractor';" ^
  "$shortcut.Save();"

if errorlevel 1 (
  echo Failed to create the desktop shortcut.
) else (
  echo Desktop shortcut created successfully.
)
pause
