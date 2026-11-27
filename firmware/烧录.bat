@echo off
chcp 65001 >nul
setlocal
set CLI=D:\开发资料\tfx1\tools\arduino-cli\arduino-cli.exe
set FQBN=esp32:esp32:esp32s3:FlashSize=8M,PartitionScheme=default_8MB,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc
set PORT=%1
if "%PORT%"=="" set PORT=COM6

echo ============================================
echo  TF-X1 烧录到 %PORT%
echo  提示: 请先关闭占用串口的程序（厂商上位机/串口助手）
echo ============================================
echo.
"%CLI%" upload --fqbn "%FQBN%" -p %PORT% --input-dir "%~dp0build" "%~dp0tfx1"
if errorlevel 1 (
  echo.
  echo [失败] 若提示连接失败：按住触摸键再上电，然后重跑本脚本
  pause
  exit /b 1
)
echo.
echo [完成] 设备已烧录，串口日志可用 arduino-cli monitor -p %PORT% -c baudrate=115200
pause
