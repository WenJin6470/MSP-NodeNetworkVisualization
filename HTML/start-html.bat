@echo off
chcp 936 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title MSP 节点网 - HTML 服务

if /i "%~1"=="legacy" goto :legacy
if /i "%~1"=="static" goto :legacy
if /i "%~1"=="msp" goto :msp
if /i "%~1"=="1000" goto :msp

rem ================= 默认：3 节点本机演示（8091） =================
call :findpy
if errorlevel 1 exit /b 1

call :port_open 8091
if not errorlevel 1 (
  echo [提示] 8091 已经在监听，直接打开页面。
  start "" "http://127.0.0.1:8091/"
  exit /b 0
)

echo [1/3] 启动 3 个 TCP 测试节点，最小化窗口 ...
start "MSP 3 测试节点" /min %PY% test-nodes\local_nodes_3.py
ping -n 3 127.0.0.1 >nul

echo [2/3] 启动 agent 服务 127.0.0.1:8091 ...
start "MSP 节点网 8091" %PY% server.py --role agent --config config\agent.local.json
ping -n 3 127.0.0.1 >nul

echo [3/3] 打开浏览器 http://127.0.0.1:8091/
start "" "http://127.0.0.1:8091/"
echo.
echo 已启动：
echo   窗口 "MSP 节点网 8091" 是网页服务，关闭该窗口即停止服务
echo   窗口 "MSP 3 测试节点"   是 3 个测试 TCP 节点，最小化运行
echo.
echo 其它模式： start-html.bat msp       1000 节点 + .msp 声明，8091
echo            start-html.bat legacy    静态拓扑 8090
ping -n 6 127.0.0.1 >nul
exit /b 0

rem ================= 1000 节点 + MSP 声明（8091） =================
:msp
set "MSP_URL=http://127.0.0.1:8091/?connect=grid&physics=0"
call :findpy
if errorlevel 1 exit /b 1

call :port_open 8091
if not errorlevel 1 (
  echo [提示] 8091 已经在监听，直接打开页面。
  start "" "%MSP_URL%"
  exit /b 0
)

echo [1/3] 启动 1000 个 TCP 测试节点，MSP 声明写入 HTML\.msp\nodes ...
start "MSP 1000 测试节点" /min %PY% test-nodes\msp_nodes.py --count 1000
ping -n 3 127.0.0.1 >nul

echo [2/3] 启动 agent 服务 127.0.0.1:8091，配置 config\agent.msp.json ...
start "MSP 节点网 8091 - 1000 节点" %PY% server.py --role agent --config config\agent.msp.json
ping -n 3 127.0.0.1 >nul

echo [3/3] 打开浏览器 http://127.0.0.1:8091/
start "" "%MSP_URL%"
echo.
echo 已启动：
echo   窗口 "MSP 节点网 8091 - 1000 节点" 是网页服务，关闭即停
echo   窗口 "MSP 1000 测试节点" 是 1000 个测试 TCP 节点，最小化运行
echo   节点声明在 HTML\.msp\nodes\，每 5 秒续租
echo   页面用 网格 + 力学关（1000 节点力导向太慢，需要时手动打开）
ping -n 6 127.0.0.1 >nul
exit /b 0

rem ================= 静态拓扑（8090） =================
:legacy
call :findpy
if errorlevel 1 exit /b 1

call :port_open 8090
if not errorlevel 1 (
  echo [提示] 8090 已经在监听，直接打开页面。
  start "" "http://127.0.0.1:8090/"
  exit /b 0
)

echo [1/2] 启动静态拓扑服务 127.0.0.1:8090 ...
start "MSP 节点网 8090" %PY% server.py --host 127.0.0.1 --port 8090
ping -n 3 127.0.0.1 >nul

echo [2/2] 打开浏览器 http://127.0.0.1:8090/
start "" "http://127.0.0.1:8090/"
echo.
echo 静态模式不需要测试节点，节点状态可能显示离线。
ping -n 6 127.0.0.1 >nul
exit /b 0

rem ================= 子过程 =================
:findpy
set "PY="
python -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY exit /b 0
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY exit /b 0
echo [错误] 没有找到可用的 Python 3，请先安装并加入 PATH。
pause
exit /b 1

:port_open
netstat -ano | findstr /r /c:":%~1 .*LISTENING" >nul
if errorlevel 1 exit /b 1
exit /b 0