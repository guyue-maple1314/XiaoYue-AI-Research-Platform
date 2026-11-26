@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 晓悦 XiaoYue · 一键启动

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [错误] 未找到虚拟环境：%PY%
    echo.
    echo 请先在项目目录执行：
    echo   python -m venv .venv
    echo   .venv\Scripts\activate
    echo   pip install -e ".[dev,orchestrator,mcp,api,literature,rl]"
    echo.
    pause
    exit /b 1
)

rem 如果 8000 端口已在监听，直接打开浏览器，避免重复启动
netstat -ano | findstr /c:":8000 " | findstr /i "LISTENING" >nul
if not errorlevel 1 (
    echo 服务已在运行，正在打开浏览器...
    start "" "http://127.0.0.1:8000/"
    ping -n 3 127.0.0.1 >nul
    exit /b 0
)

echo ============================================================
echo   晓悦 XiaoYue · 基于书生大模型的 AI 科研系统平台
echo   地址：http://127.0.0.1:8000/
echo   停止：在本窗口按 Ctrl+C，或双击「一键停止.bat」
echo ============================================================
echo.

rem 5 秒后自动打开浏览器（不阻塞服务启动）
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 5; Start-Process 'http://127.0.0.1:8000/'"

set "PYTHONDONTWRITEBYTECODE=1"
"%PY%" -m robo_scientist.api.server

echo.
echo 服务已停止。
pause
