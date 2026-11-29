@echo off
title Steven Video Sync
cd /d "%~dp0"

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo [LOI] Chua cai FFmpeg.
  echo Mo PowerShell, chay: winget install Gyan.FFmpeg
  echo Sau do dong cua so nay va bam lai file Chay_App.bat
  pause
  exit /b 1
)

set PY=py
where py >nul 2>nul
if errorlevel 1 set PY=python

if not exist "venv\Scripts\python.exe" (
  echo Lan dau chay: dang tao moi truong Python...
  %PY% -m venv venv
  if errorlevel 1 (
    echo [LOI] Khong tao duoc moi truong. Hay kiem tra da cai Python chua.
    pause
    exit /b 1
  )
)

if not exist "venv\.da_cai" (
  echo Dang cai thu vien, mat vai phut, vui long cho...
  "venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [LOI] Cai thu vien that bai. Chup man hinh loi nay gui lai de duoc sua.
    pause
    exit /b 1
  )
  echo ok> "venv\.da_cai"
)

echo Dang khoi dong app. Trinh duyet se tu mo sau vai giay.
echo De tat app: dong cua so nay hoac bam Ctrl+C.
start "" cmd /c "timeout /t 6 >nul & start http://127.0.0.1:7860"
"venv\Scripts\python.exe" app.py
pause
