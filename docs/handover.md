# TF-X1 交接说明（2026-12-08）

## 当前发布版本 0.4.2

固件来自提交 `03bede2`，正式后台截至 `0d5a827`，含启动同步与弱网投递修复以及设备概览在线状态刷新。默认短轮询镜像为 2,708,224 字节，SHA-256 为 `08693f4913882853952941b1cc5cb3d6f9dff0d475fb7ed0091bb941a0da287f`。已通过公网按 0.4.1 协议读取全部 42 个分块，重组后的摘要与候选镜像相同。买家从「设备概览 → 固件更新」更新自己的设备，商家 owner 从「设备绑定」选择目标。设备安装使用另一个应用分区。发布和公网分块回读步骤见[运维说明](../deploy/operations.md)。

发布前的生产备份位于 `5pines-dev:/home/lenovo/altermater-releases/firmware-042-MAn17EGA/backup/altermater-20261208T054350626238Z-2a23d8af.tgz`，归档 SHA-256 为 `c177d225f6c73d2e449ffeba215be743267eaf4dbf44692d90ac527c135af4bb`。

12 月 8 日只在指定工位屏验收。设备已从买家入口取得公网更新命令和清单，下载期间从偏移 1,545,200 字节（57.1%）发起续传。14:24:57 设备报告 `ota_fail_6`（传输中断或超时），14:28:51 任务结束，14:29:13 小屏仍以 0.4.1 正常上报。实机安装到 0.4.2、美国当地网络验收两项待完成。

## 历史版本 0.4.1

发布提交为 `5d3ce5b`。正式后台与同一台小屏已更新，设备回报 `page_layout=1` 并接管本地提醒。该版本包含 0.4.0 的离线闹钟、免打扰、一键专注和下一项提醒。已有设备迁移后仍保留原七页；本次实机心跳显示时钟页、琥珀表盘（`pixel`），亮度 73、音量 50。新设备初始显示时钟、天气、日历。

买家可在手机或电脑上打开「显示与表盘 → 我的展示页」增删页面和排序。[操作说明](device-setup.md)

| 发布与回退资料 | 位置 |
|---|---|
| 更新前的设备应用分区 | `D:/开发资料/_work/backup/tfx1-before-0.4.1-20261207T1754-app0.bin` |
| 更新前的账号库、状态和 OTA | `5pines-dev:/home/lenovo/altermater-releases/page-layout-041-0WnChTUm/backup/altermater-20261207T095416571661Z-3821f485.tgz` |
| 0.4.1 正式应用镜像 | 2,706,256 字节，SHA-256 `9bac7b21b38dc280fc92cfecac3a4e91138f08140dcccf71a2603e3f41afeedd` |

## 历史版本 0.3.9

六款新表盘及英文天气预警播放画面已在正式后台和本次指定的小屏上启用。发布源提交为 `6c389eb`。同一台设备经 COM6 仅写入 app0，刷写校验通过，正式后台收到 0.3.9 的启动后心跳。已从公网校验 OTA 清单、整份镜像和网页资源。现场实屏观感以用户后续使用为准。

| 回退资料 | 位置 |
|---|---|
| 更新前设备应用分区 | `D:/开发资料/_work/backup/tfx1-before-0.3.9-20261207-1644-app0.bin` |
| 更新前账号库、状态、固件 | `5pines-dev:/home/lenovo/altermater-releases/clock-039-6c389eb-HIehQQl3/backup/altermater-20261207T084405436501Z-583f009b.tgz` |
| 0.3.9 正式应用镜像 | 2,676,464 字节，SHA-256 `dd788cb1810f3c946b54f9b6cff882d79cbc1804f6657c16a384a72f70a9ce35` |

## 历史版本 0.3.8

小屏已刷入 0.3.8，使用手机设置的家庭 Wi-Fi 连接公网 HTTPS 后台，已在生产心跳中确认版本。用户确认手机配网保存后重启，0.3.7 的英文洪水正文能出声但听感偏糊。0.3.8 使用自然美式英语音源和 16 kHz μ-law 传输，保留旧固件的 8 kHz 协议。墙充冷启动和新版实机听感对比已按用户意愿暂停。日常入口见[手机配网与英文播报](device-setup.md)。

0.3.8 镜像 2,635,840 字节，SHA-256 为 `f55d5b07c144c3efad016e934a69c0ec7f06f33d24d97e5587b3981f0290be89`。更新前服务器备份在 `5pines-dev:/home/lenovo/altermater-releases/voice-wifi-20261207-C0I1eT/backup/`；本机 0.3.6 与成功配网后的 0.3.7 应用分区备份均在 `D:/开发资料/_work/backup/`。

## 历史版本 0.3.6

COM6 实机已从 0.3.5 更新到 0.3.6，只写入位于 `0x10000` 的应用分区。刷写工具校验通过。重启后设备按原配置连回正式后台，公开状态返回 `device_online=true` 和 `fw=v0.3.6`。正式后台 39 份应用和网页文件与本地发布源逐一比对一致。

OTA 清单、通过公网 HTTPS 下载的镜像与串口刷入的文件一致。固件共 2,281,408 字节，SHA-256 为 `a985220218bf56845a6664397cd349545110ece889d96e5f1ebc59e62f5a9188`。自然整点补报已做模拟时钟回归，用户在新版买家后台点击「报时与提醒 → 试听」，确认原有 29% 音量下可以听清。后台记录到该设备的试听，随后按回执清空了待执行队列。

| 回退所需资料 | 位置 |
|---|---|
| 原 0.3.5 完整应用分区 | `D:/开发资料/_work/backup/tfx1-0.3.5-20261207-144220-app0.bin` |
| 更新前的后台代码 | `5pines-dev:/home/lenovo/altermater-releases/repair-20261207-8rhVTm/pre-update-app.tgz` |
| 更新前的状态及 PostgreSQL 备份 | `5pines-dev:/home/lenovo/altermater-releases/repair-20261207-8rhVTm/backup/altermater-20261207T063812309658Z-ad38fe70.tgz` |
| 更新后的系统备份任务首次实跑归档 | `5pines-dev:/var/backups/altermater/altermater-20261207T064608706815Z-1c2e829a.tgz` |

系统级备份服务已执行成功，每日定时器已启用。恢复步骤见[部署与恢复操作说明](../deploy/operations.md)。审查发现及验证范围见[接管审查](review-2026-12-07.md)。下面保留历次交接记录。

## 2026-12-07 实机复验 · 报时音频已恢复

COM6 上的 TF-X1 已更新到 0.3.5。现场先确认能听到板载测试音，随后在原有的 29% 音量下确认买家后台「报时与提醒 → 试听」能清楚听到西敏寺钟声。整点开关已开启，本次实测使用试听入口。

旧版在 29% 时向 ES8311 的音量寄存器 0x32 写入 0x49，实测对应 −59 dB。新版按相对幅度换算分贝，实机读回 0xA9（−11 dB）。0% 静音，100% 对应 0 dB。板载自检结束时也会恢复正常播放所需的模拟供电。

刷机前的应用分区备份位于 `D:\开发资料\_work\backup\tfx1-before-audio-20261207-app0.bin`，起始地址为 `0x10000`。以下是本次修复前的交接记录。

## 一句话现状

固件、后台、买家/商家两端界面都能跑；**唯一没解决的是音频——喇叭完全没声音**，卡在 codec 之后的模拟段，需要实物确认。

## 环境与路径

| 项目 | 位置 |
|---|---|
| 固件工程 | `D:\开发资料\tfx1\firmware\tfx1`（Arduino，编译工具在 `tfx1\tools\arduino-cli`） |
| 后台 | `5pines-dev:/opt/altermater`（systemd 服务 `altermater`，监听 `0.0.0.0:18910`） |
| 买家后台 | `http://192.168.3.61:18910/portal/` |
| 商家后台 | `http://192.168.3.61:18910/admin/`（账号 `admin@altermater.dev`，密码见运维记录） |
| 设备后台地址 | `http://192.168.3.61:18910/api/v1`（局域网直连，不再走 Cloudflare 隧道） |
| 串口 | `COM6` @115200 |

## 编译与烧录

```bash
# 编译
./tools/arduino-cli/arduino-cli.exe compile \
  --fqbn "esp32:esp32:esp32s3:FlashSize=8M,PartitionScheme=default_8MB,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc" \
  --build-path firmware/build firmware/tfx1

# 烧录（4 段偏移）
python -m esptool --chip esp32s3 -p COM6 -b 460800 write-flash --flash-mode dio \
  --flash-freq 40m --flash-size 8MB \
  0x0 build/tfx1.ino.bootloader.bin 0x8000 build/tfx1.ino.partitions.bin \
  0xe000 <Arduino15>/.../boot_app0.bin 0x10000 build/tfx1.ino.bin
```

## 已经能用的

- 6 个页面渲染、触摸翻页、亮度、长按配网
- **局域网直连**：单次同步 10ms（隧道模式是 2000ms），切页往返 ~300ms
- 在线判定 120s、心跳/诊断上报、`net_stall` 事件、60s 无成功同步自动重启
- 后台命令队列**已修**：之前只进不出，导致"试听"无限重播并把设备拖死
- 买家后台「报时与提醒」：开关 / 5 种英文音色 / 音量 / 试听 + 美国 NWS 预警卡

## 未解决：音频（唯一阻塞项）

**现象**：任何音色、任何音量、任何功放极性都**完全无声**（不是小声）。

**已排除**：

| 项 | 结果 |
|---|---|
| I2C 连接 | codec 在 `0x18` 应答正常 |
| 寄存器 | 逐项核对 8 个关键值全对（`00/01/02/04/08/09/0A/31`） |
| DAC 静音位 | `reg31=0x9F`，bit5/6 已清零 |
| I2S 引脚 | 与电路图一致：MCK38 / BCK16 / WS7 / DOUT4 / DIN15 / PA8 |
| 模拟上电 `REG0D` | 扫描 8 个取值，只有 `0x01`、`0x03` 能让 ADC 出数据，其余全 0 |
| 功放使能极性 | 高、低都试过，都没声 |

**关键证据**：麦克风 ADC 能读到真实波形（rms 300–500），说明 **MCLK/BCK/WS、模拟偏置、codec 内部是活的**；但 DAC 侧始终没声音。

**下一步（按优先级）**：

1. 串口 `HOLD:300` 放 5 分钟 700Hz，用万用表量 **CN1 两脚交流电压**
   - 有几伏 → 功放好，问题在喇叭
   - 0V → 功放没工作（芯片没贴/坏了/使能没到）
2. 拍**功放区照片**：`NS4150B` 是否贴片、`R30/R31` 是否真是 100K、喇叭是否插在 `CN1`
3. 若 `CN1` 有电压而喇叭不响 → 换喇叭

参考电路图：`D:\开发资料\时钟\S3版本\S3天气预报电路图.pdf`
（ES8311 在 p1，NS4150B `U9` + `CN1` 喇叭座在 x≈600-1050/y≈220-300 区域）

## 串口命令速查

```
AUDTEST        分层自检，依次响 1/2/3/4/5 声对应不同 REG0D 与功放极性
ADSCAN         扫描 REG0D，用 ADC 是否有数据判断模拟通路是否活着
AUDDBG         打印 audioReady 与 0x00-0x40 寄存器
TONE           2 秒 700Hz
HOLD:300       持续 700Hz 300 秒（量电压/拍照用），STOP 停止
CHIME:westminster   试听指定音色（westminster/bigben/school/digital/marimba）
PA:1 / PA:0    手动开关功放使能
REGW:0D,01     直接写寄存器
I2CSCAN        扫描 I2C
CFG:BACKEND=http://x.x.x.x:18910/api/v1   改后台地址（重启生效）
```

## 两个坑

1. **原厂上位机 `AgentCore-Light-v3` 会自启动并抢占 COM6**（`service --background` 两个进程），表现为烧录报"端口被占用"。烧录前先 `Get-Process AgentCore* | Stop-Process`。
2. **`git push` 一直超时**（`fetch` 正常），最近若干提交只在本地，需要时可换网络或走 SSH 推。

## 当前设备状态（14:04）

设备**已离线约 3 小时**（推测在拆机拍照），命令队列里积了 4 条 `CHIME:westminster` 没被取走；设备重新上线后会一次性播一遍然后清空。
