@echo off
rem Запуск приложения из исходников.
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  where python >nul 2>nul
  if errorlevel 1 (
    echo Python not found. Install Python 3.14 from python.org and run this file again.
    pause
    exit /b 1
  )
  python main.py
) else (
  py -3 main.py
)

if errorlevel 1 pause
