@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo TF-X1 后台启动中...
python server.py --port 8080
pause
