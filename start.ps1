# A股短线量化交易与模拟盘一键启动脚本
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  A股短线量化交易与模拟盘终端 - 启动中..." -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

# 1. 启动 FastAPI 后端 (端口 8000)
$BackendDir = Join-Path $Root "backend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Host "[错误] 未找到后端虚拟环境，请先安装 backend\requirements.txt" -ForegroundColor Red
    exit 1
}

Start-Process -FilePath $PythonExe `
    -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload" `
    -WorkingDirectory $BackendDir

Write-Host "[OK] 后端 API 已启动: http://127.0.0.1:8000 (文档: http://127.0.0.1:8000/docs)" -ForegroundColor Green

# 2. 启动 Vite 前端 (端口 5173)
$FrontendDir = Join-Path $Root "frontend"
Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run dev" `
    -WorkingDirectory $FrontendDir

Write-Host "[OK] 前端模拟盘 App 已启动: http://localhost:5173" -ForegroundColor Green
Start-Sleep -Seconds 2
Start-Process "http://localhost:5173"
