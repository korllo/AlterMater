@echo off
chcp 65001 >nul
cd /d "%~dp0backend"
echo 正在启动【正式模式】：需要登录，演示数据不会载入
python -u server.py --port 8080
pause
