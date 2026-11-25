@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 知机 RoboScientist · 快速演示

rem 快速演示预算：每 run 600 步、2 个种子，几分钟跑完
set "ROBO_DEMO_TIMESTEPS=600"
set "ROBO_DEMO_SEEDS=0,1"

call "%~dp0一键启动.bat"
