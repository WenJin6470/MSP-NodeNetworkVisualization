@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "VENV=.venv"

if not exist "%VENV%\Scripts\python.exe" (
    echo [MSP] 正在创建虚拟环境： %VENV%
    python -m venv --prompt MSP-Graph-Qt "%VENV%"
    if errorlevel 1 (
        echo.
        echo [MSP] 创建失败：请确认 Python 3.10+ 已安装且在 PATH 上。
        pause
        exit /b 1
    )
)

echo [MSP] 安装 PyQt6 / QtWebEngine（首次约 200 MB）...
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo.
    echo [MSP] 依赖安装失败，请检查网络或 pip 镜像设置。
    pause
    exit /b 1
)

echo.
echo [MSP] 完成。双击 run.bat，或运行：
echo       %VENV%\Scripts\python.exe main.py
pause
