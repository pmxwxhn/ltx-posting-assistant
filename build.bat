@echo off
REM Build PostingAssistantLTX.exe (single file, windowed)
REM Requirements: Python 3.12+, pip install -r requirements.txt
set PY=python
cd /d "%~dp0"
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name PostingAssistantLTX --icon "assets\icon.ico" --collect-all customtkinter --hidden-import closeup main.py
if errorlevel 1 (
  echo BUILD_FAILED
  exit /b 1
)
echo BUILD_OK
