@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul

set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"

if not exist "%~dp0runtime\python.exe" goto :no_runtime
if not exist "%~dp0installer\install.py" goto :no_runtime
if not exist "%~dp0translations\uk\dialogue.json" goto :no_runtime

"%~dp0runtime\python.exe" "%~dp0installer\install.py" %*
set "RC=%errorlevel%"
echo.
pause
exit /b %RC%

:no_runtime
echo.
echo   The installer archive is incomplete.
echo   Make sure you unpacked the whole ZIP, not just this file.
echo.
pause
exit /b 2
