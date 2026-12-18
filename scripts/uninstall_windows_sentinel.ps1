# 一键卸载 Windows 盘中盯盘哨兵定时任务
$TaskName = "AShareQuantIntradaySentinel"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "[OK] 已卸载 Windows 定时任务: $TaskName" -ForegroundColor Green
} else {
    Write-Host "未找到定时任务: $TaskName" -ForegroundColor Yellow
}
