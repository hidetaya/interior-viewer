@echo off
rem interior-viewer: double-click to build. Drag a project folder onto this file to build only that one.
cd /d "%~dp0"
set "PY=py -3"
%PY% --version >nul 2>nul
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>nul
if errorlevel 1 goto nopython
if exist ".venv\Scripts\python.exe" goto deps
echo First-time setup (about 1 minute). Please wait...
%PY% -m venv .venv
if errorlevel 1 goto failed
:deps
rem Install the libraries again when requirements.txt has changed (or when the last setup did not finish).
fc /b requirements.txt ".venv\requirements.done" >nul 2>nul
if not errorlevel 1 goto run
echo Installing the required libraries. Please wait...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt ".venv\requirements.done" >nul
:run
".venv\Scripts\python.exe" build.py --click %*
echo.
pause
exit /b
:nopython
echo Python was not found.
echo Install it from https://www.python.org/downloads/
echo On the first screen of the installer, check "Add python.exe to PATH".
echo Then double-click this file again.
echo.
pause
exit /b 1
:failed
echo Setup failed. Check the internet connection and double-click this file again.
if exist .venv rmdir /s /q .venv
echo.
pause
exit /b 1
