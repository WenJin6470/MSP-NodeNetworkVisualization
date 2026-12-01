# ============================================================
#  服务器 hub 启动器（便携/开发模式）
#
#  用法：
#      pwsh -File deploy\windows\start-hub.ps1
#
#  服务器通常常开，正式部署建议用计划任务（SYSTEM，开机启动）或 NSSM
#  包装成服务，保证重启后自动起来。
# ============================================================
param(
    [string]$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
    [string]$Config = 'config\hub.json',
    [string]$Python = 'python'
)

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

if (-not (Test-Path (Join-Path $Root 'server.py'))) {
    throw "找不到 server.py：$Root"
}
if (-not (Test-Path (Join-Path $Root $Config))) {
    throw "找不到配置：$Config（参考 config\hub.example.json）"
}

Set-Location -LiteralPath $Root
Write-Host "启动 hub：$Root  config=$Config" -ForegroundColor Cyan
& $Python 'server.py' --role hub --config $Config
exit $LASTEXITCODE
