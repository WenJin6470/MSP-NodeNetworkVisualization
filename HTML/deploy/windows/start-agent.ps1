# ============================================================
#  一体机 agent 启动器（便携/开发模式）
#
#  用法：
#      pwsh -File deploy\windows\start-agent.ps1
#      pwsh -File deploy\windows\start-agent.ps1 -Config config\agent.json
#
#  正式部署建议：
#      1) 用 PyInstaller 把 server.py + mspgraph 打成一个 exe，放到 D:\MSPGraph
#      2) 由计划任务（一次授权）或桌面应用拉起；不要依赖 C 盘启动项，
#         冰点还原会把它回滚掉
# ============================================================
param(
    [string]$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
    [string]$Config = 'config\agent.json',
    [string]$Python = 'python'
)

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

if (-not (Test-Path (Join-Path $Root 'server.py'))) {
    throw "找不到 server.py：$Root"
}
if (-not (Test-Path (Join-Path $Root $Config))) {
    throw "找不到配置：$Config（参考 config\agent.example.json）"
}

Set-Location -LiteralPath $Root
Write-Host "启动 agent：$Root  config=$Config" -ForegroundColor Cyan
& $Python 'server.py' --role agent --config $Config
exit $LASTEXITCODE
