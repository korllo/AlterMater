@echo off
chcp 65001 >nul
setlocal
set CLI=D:\开发资料\tfx1\tools\arduino-cli\arduino-cli.exe
set FQBN=esp32:esp32:esp32s3:FlashSize=8M,PartitionScheme=default_8MB,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc
echo ============================================
echo  TF-X1 固件编译
echo  板卡: ESP32-S3 / 8MB Flash / OPI PSRAM
echo ============================================
echo.
"%CLI%" compile --fqbn "%FQBN%" --build-path "%~dp0build" "%~dp0tfx1"
if errorlevel 1 (
  echo.
  echo [失败] 编译出错，看上面的报错
  pause
  exit /b 1
)
echo.
echo [成功] 固件在 %~dp0build\tfx1.ino.bin
pause
