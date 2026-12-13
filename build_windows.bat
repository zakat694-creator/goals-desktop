@echo off
rem Build the portable Windows version of the app.
rem Creates .venv, installs dependencies and runs PyInstaller (build.spec).
rem Result: dist\Goals\Goals.exe

setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install Python 3.14 from python.org and run this file again.
  pause
  exit /b 1
)

if not exist .venv (
  py -3 -m venv .venv
  if errorlevel 1 goto :fail
)

call .venv\Scripts\activate.bat
if errorlevel 1 goto :fail

python -m pip install --upgrade pip
if errorlevel 1 goto :fail

pip install -r requirements-dev.txt
if errorlevel 1 goto :fail

pyinstaller --noconfirm --clean build.spec
if errorlevel 1 goto :fail

echo.
echo Done: dist\Goals\Goals.exe
pause
exit /b 0

:fail
echo.
echo Build failed. See the messages above.
pause
exit /b 1
