@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if exist "%VENV_PY%" (
    set "PY="%VENV_PY%""
) else (
    where py >nul 2>nul
    if not errorlevel 1 (
        set "PY=py -3"
    ) else (
        set "PY=python"
    )
)

%PY% -c "import PyQt6.QtWebEngineWidgets" >nul 2>nul
if errorlevel 1 (
    echo [MSP] 还没有安装 PyQt6 / QtWebEngine。
    echo       请先运行： %PY% -m pip install -r requirements.txt
    pause
    exit /b 1
)

%PY% main.py %*
if errorlevel 1 pause
