@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 知机 RoboScientist · 一键停止

echo 正在查找 RoboScientist 服务进程...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -like '*robo_scientist.api.server*' }; if (-not $p) { Write-Host 'No running server found.' } else { $p | ForEach-Object { Write-Host ('Stopping PID ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force }; Write-Host 'Server stopped.' }"
echo.
ping -n 4 127.0.0.1 >nul
