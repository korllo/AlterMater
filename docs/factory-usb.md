# TF-X1 从 USB 安装或恢复固件

Windows x64 用户将整包解压到 D 盘或其他非 C 盘的可写文件夹后，接 USB 数据线，双击 `Flash-TF-X1.bat`。
确认 COM 口和 MAC，输入 `FLASH`（大小写均可）。安装器检测芯片和闪存规格，先完成完整的 8 MB 备份，再写入并校验。串口传输中断时会尝试降速重试。正常运行时窗口显示阶段和进度。传输 30 秒无进展或更新失败时，窗口显示最近的诊断信息。完整 `.log` 在解压后的工具根目录，原闪存 `.bin` 保存在旁边的 `Backups` 文件夹。排查故障时可提供 `.log`。
安装器会在重启后通过 USB 核对同一台设备的 MAC、实际运行版本和配对状态。已刷过的设备可直接双击 `Verify-TF-X1.bat`，这一检查不写闪存。
使用厂商驱动能枚举出 COM 口的同款 TF-X1 硬件。原固件可正常启动、已损坏或 Flash 为空时，均使用芯片 ROM 下载流程。
若旧固件未开放 USB 串口，按对应版型的 BOOT/EN 指引进入 ROM 下载模式。日常切页的电容触摸区与 BOOT 下载脚分开。

整包包含启动器、分区表、OTA 启动选择记录和 app0，新装的 app1 留空供下次 OTA 使用。
同布局的旧 TF-X1 可保留 NVS 内的 Wi-Fi 设置和单机凭证，旧其他固件和空白板从空设置启动。备份可找回覆盖前的 Flash 内容，留在本机。
开启 Secure Boot、Flash Encryption 或锁定 ROM 下载的板子需要原厂支持的刷机方案。
[Espressif 启动模式](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/advanced-topics/boot-mode-selection.html)

### 生成 Windows 刷机包

先用 [TF-X1 固件编译设置](build.md) 编译，选择经过回退测试的 ESP32-S3 启动器。
准备 Arduino ESP32 核心 2.0.12 的 `tools/partitions/boot_app0.bin`，以及 [Espressif esptool 5.2.0](https://github.com/espressif/esptool/releases/tag/v5.2.0)
中的 Windows amd64 ZIP 和同标签的 `Source code (tar.gz)`。

```text
python tools/build_factory_usb.py --build firmware/build --boot-seed path/to/boot_app0.bin --esptool-archive esptool-v5.2.0-windows-amd64.zip --esptool-source esptool-5.2.0.tar.gz --output TFX1-USB-Factory-Windows.zip
```

生成器验证固件版本、分区布局及 SHA-256，并生成 8 MB 的 `TFX1-Factory.bin`。
完整镜像包含空的设置分区，包里没有单机密钥。App-only OTA 继续经后台下发。
如要支持商家批量生产，刷入后按 [TF-X1 出厂登记](deploy-online.md#tf-x1-出厂登记和远程更新) 写入单机凭证并在后台登记。完成出厂登记的小屏在 Wi-Fi setup 页底部显示四位大写字母配对码，离线也可查看。0.4.13–0.4.15 的六位配对码仍可使用。首次绑定前先让小屏联网，重新配网不会改变已有的账号归属。
此前已经登记的设备如果丢失凭证，使用原私有密钥文件恢复该机凭证。

### macOS / Linux 或手动刷入

使用 [Espressif esptool](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/esptool/basic-commands.html)。
确认板型和串口，检查安全信息后先备份 8 MB 原 Flash，再把 ZIP 中的整包文件写到 `0x0`。这组手动命令会清空设置和凭证。

```sh
esptool --chip esp32s3 --port DEVICE_PORT --no-stub get-security-info
esptool --chip esp32s3 --port DEVICE_PORT read-flash 0 0x800000 original-flash.bin
esptool --chip esp32s3 --port DEVICE_PORT write-flash 0x0 TFX1-Factory.bin
```

Windows 中 `DEVICE_PORT` 可能是 `COM6`，macOS 或 Linux 上使用系统实际枚举的串口路径。
无法自动连接时，先进入 ROM 下载模式，并按需加上 `--before no-reset`。刷写完成后释放 BOOT，再重新上电。
