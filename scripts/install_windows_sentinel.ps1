# 一键注册 Windows 盘中 30 秒高频盯盘哨兵任务
# 适配：上班 9 点后开机联网 -> 登录电脑后自动无黑框后台拉起，15:02 收盘自动退出
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$PythonW = Join-Path $Root "backend\.venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonW)) {
    $PythonW = Join-Path $Root "backend\.venv\Scripts\python.exe"
}
$ScriptPath = Join-Path $Root "scripts\intraday_sentinel.py"
$TaskName = "AShareQuantIntradaySentinel"

$Action = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$ScriptPath`" --daemon --interval 30" `
    -WorkingDirectory $Root

# 触发器1：每周一至周五 09:15 自动启动
$TriggerWeekday = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "09:15"
# 触发器2：用户登录时延迟 45 秒自动启动（适配 9:00~14:50 任意时间开机上班，非交易时段脚本会 1 秒自动退出）
$TriggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$TriggerLogon.Delay = "PT45S"

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 7)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger @($TriggerWeekday, $TriggerLogon) `
    -Settings $Settings `
    -Description "A股短线量化30秒盘中高频盯盘哨兵（仅交易时段静默运行，急涨急跌自动止损/止盈并push同步GitHub）" `
    -Force | Out-Null

Write-Host "[OK] 已成功注册 Windows 定时任务: $TaskName" -ForegroundColor Green
Write-Host "  - 触发规则: 周一至周五 09:15 + 开机登录后45秒自动检测" -ForegroundColor Cyan
Write-Host "  - 运行方式: 静默无黑框后台运行，每30秒盯盘，15:02收盘自动退出" -ForegroundColor Cyan
Write-Host "  - 日志位置: $Root\logs\sentinel_YYYY-MM-DD.log" -ForegroundColor Cyan
