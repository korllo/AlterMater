@echo off
chcp 65001 >nul
cd /d "%~dp0backend"
echo 正在启动【演示模式】：自动灌种子数据、免登录
python -u server.py --port 8080 --demo
pause
