@echo off
chcp 65001 >nul
setlocal
set ESPTOOL=D:\开发资料\_work\esptool.exe
set PORT=%1
if "%PORT%"=="" set PORT=COM6

echo ============================================
echo  回滚到原厂固件
echo  备份: D:\开发资料\_work\backup\tf-x1-full-8mb.bin
echo  端口: %PORT%
echo ============================================
echo.
echo 注意：请先关闭占用串口的程序，否则会提示"访问被拒绝"。
echo.
pause
"%ESPTOOL%" --chip esp32s3 --port %PORT% write_flash 0x0 "D:\开发资料\_work\backup\tf-x1-full-8mb.bin"
if errorlevel 1 (
  echo.
  echo [失败] 检查串口占用，或按住触摸键再上电重试
  pause
  exit /b 1
)
echo.
echo [完成] 已恢复原厂固件
pause
