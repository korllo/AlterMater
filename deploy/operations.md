# 代码安装、数据恢复与固件发布

## 更新应用

`sudo bash deploy/install.sh /path/to/release` 将 `backend` 中的 Python 源码和网页静态文件复制到 `/opt/altermater`。部署包中即使混入状态、数据库、缓存或固件，这些文件也不会覆盖运行数据。新增网页资源类型时请同步更新 `install-code.sh`。首次安装需要服务账号 `lenovo`、Python 3 的 venv 和 pip。脚本复用已安装的 pg8000，首次安装可使用预先配置的内部 Python 包源。旧代码文件如需下线，请在对应版本的维护窗口明确处理。

## 备份与恢复

新版本的备份工具需要 Linux、Python 3.9+ 及带提取过滤器的 tarfile 安全更新。PG 模式还需要与服务端兼容的 PostgreSQL 客户端。定时器和下面的手动备份入口均从当前服务的 MainPID 读取运行时数据库参数，因此能识别 systemd drop-in。服务停止时，应在已明确设置实际 `ALTERMATER_DB`、`ALTERMATER_PG_*`、`ALTERMATER_DATA` 和可选 `ALTERMATER_STATE_DIR` 的维护环境中直接运行 Python 入口。资料库和设备状态各自取快照，要求两者在同一业务时刻一致时须暂停写入。

```bash
sudo bash deploy/altermater-backup.sh
# 已停写并配置了对应环境变量时
python3 deploy/altermater_backup.py backup --app /opt/altermater --destination /var/backups/altermater
```

每个新归档的 `backup.json` 记录后端类型。PG 归档内有 `accounts.pgdump`，SQLite 数据使用在线备份接口复制，主状态、逐设备状态、演示状态和 OTA 文件也随归档保存。归档成功发布后保留最近 14 份。venv 在新机重建，域名、隧道、systemd 凭据、PostgreSQL 集群角色及其密码须从服务器配置备份单独恢复。历史版本制作的 tgz 沿用原目录布局，须另取账号库备份。

恢复时提供尚不存在的应用目录。PG 模式应由维护人员预先创建仅供此次恢复的空库，恢复连接所用角色须能在目标库中建表。通过受保护的维护环境提供 `ALTERMATER_PG_HOST/PORT/USER/PASS`。恢复执行单个 PostgreSQL 事务。恢复成功后再切换应用和账号库。

```bash
python3 deploy/altermater_backup.py restore "$archive" \
  --app /srv/altermater-recovered --pg-database altermater_recovery
# SQLite 归档
python3 deploy/altermater_backup.py restore "$archive" --app /srv/altermater-sqlite
```

新目录下的 `data/` 包含 SQLite 快照，`state.json`、`device-states/` 和 `demo-state/` 位于新目录的根。让服务账号拥有恢复的运行文件，按新位置设置 `ALTERMATER_DATA`、`ALTERMATER_STATE_DIR`、PG 库名、工作目录和 venv 路径。使用隔离实例检查实际设备归属、会话、工单和序列，再切换。标准 systemd 单元使用固定部署路径 `/opt/altermater`。

## SQLite 迁移

停写源库，并为目标设置正式服务相同的 PostgreSQL 环境变量。使用发行包中的工具和应用 venv。

```bash
ALTERMATER_SQLITE=/path/to/snapshot/app.db ALTERMATER_APP=/opt/altermater \
  /opt/altermater/venv/bin/python /path/to/release/tools/migrate_to_pg.py
```

工具先初始化应用表结构，随后锁定目标表，在一个事务内复制数据、逐行比对冲突项、核对数量并推进序列。重复运行时 `identical` 为已存在的相同行数，`inserted` 为本次实际写入数。出现数据冲突、缺表或多余目标行时以非零状态退出，回滚本次行与序列变更。初次创建的表结构可保留供重试。正式系统有新写入后，应在独立副本上做比对。

## 行情数据源

在后台服务的环境中配置 `ALTERMATER_MASSIVE_API_KEY` 以接入美股报价、历史和交易时段，配置 `ALTERMATER_TWELVE_DATA_API_KEY` 以接入外汇、现货黄金和加密币。密钥由后台读取。对应的 `ALTERMATER_MASSIVE_QUOTE_QUALITY` 和 `ALTERMATER_TWELVE_DATA_QUOTE_QUALITY` 接受 `realtime`、`delayed` 或 `eod`，按实际套餐能力设置，留空显示 `Unknown`。明确的延迟响应会覆盖实时配置。公开报价使用现有 Yahoo Finance 和 Coinbase 路径。XAU/USD 的免密钥补充源 Gold API 仅显示现货报价及其更新时间，历史图和涨跌幅仍需数据源返回 OHLC 和昨收。[Massive 美股文档](https://massive.com/docs/rest/stocks/overview) · [Twelve Data 现货黄金](https://twelvedata.com/markets/300755/commodity/xau-usd) · [Gold API 文档](https://gold-api.com/docs)

对客户启用行情前，核对各市场、时段以及网页和设备展示对应的数据授权。在测试设备的 Markets 中选美股、`EURUSD=X`、`XAU/USD` 和 `BTC-USD`，逐项核对来源、时间戳、交易状态与 `30D` 图。打开 `Clock When Primary Market Closes` 后，只有主标的具有新鲜、已确认的休市状态，小屏才会显示所选表盘。现有固件仍可使用旧行情接口，新布局和图形需要 0.4.9 或更新版本。[Massive 数据条款](https://massive.com/terms/market_data_terms.pdf) · [Twelve Data 分发说明](https://support.twelvedata.com/en/articles/12682324-end-of-day-eod-pricing-market-data)

## OTA 发布

先从当前源码编译 `firmware/build/tfx1.ino.bin`，在本地空目录生成候选发布件。版本来自固件内的 `TFX1_RELEASE=` 标记。工具校验 ESP32-S3 应用镜像格式、分区容量、段校验和、尾部 SHA-256 与唯一的版本标记。

```bash
python3 deploy/prepare_ota.py firmware/build/tfx1.ino.bin \
  --version tfx1-0.4.2 --output /path/to/local-candidate
```

核对候选清单中的大小、版本和 SHA-256。获得生产发布授权后，将同一镜像交给服务器上的同一个命令，令 `--output` 指向 `/opt/altermater/web/firmware`。该目录应由受信的发布人员写入。命令先落盘以 SHA-256 命名的镜像，再原子替换 `manifest.json`。重复发布相同字节可安全重试，降版或同版异包会中止。保留历史哈希文件供已经开始的下载完成。工具仅更新发布目录，设备更新由后台的授权控制流程单独发起。

通过后台清单核对版本、大小和哈希后，在受控设备上验证新系统启动报告。设备通过预置信任根检查发布源 HTTPS 连接并核验目标 SHA-256。镜像尾部校验及清单哈希属于完整性校验，独立签名密钥与 Secure Boot 需另外配置。

对外发布后，在能直连正式域名的主机执行以下检查。它使用 0.4.1 的请求头，逐个读取 64 KiB 分块，核对 HTTP 状态、长度、范围以及全包摘要。第二个参数使用本地候选清单。

```bash
python3 deploy/verify_ota_delivery.py https://altermater.spotairpod.com /path/to/local-candidate/manifest.json
```

在商家后台以 owner 身份打开「设备绑定」，从目标设备行进入「固件更新」。买家也可在已绑定小屏的「设备概览」中发起升级。发布新镜像与向某台设备下发升级是两个步骤。验收时核对目标设备的当前版本、安装结果和重启后的心跳。旧设备缺少所需的命令确认协议时，页面会显示不支持。

0.4.1 开机后先接收完整配置。后台收到设备报回当前配置修订号，再投递升级。弱网下同一任务最多投递五次，成功或失败以设备回报为准。已耗尽投递次数、仍以旧版正常同步的小屏会出现手动重试入口。安装期间保持供电，服务端最多等待 35 分钟确认新版本，迟到的启动回报仍可用于核对结果。

## 英文天气预警语音

TF-X1 0.3.7 使用 8 kHz 无符号 8 位 PCM，新固件可用 16 kHz 单声道 G.711 μ-law。两种格式分别计算 SHA-256，沿用原有分块下载方式。后台通过 `prepare_alert(item, preview=False, wideband=True)` 请求宽带音频，默认返回旧格式。两档均可使用本地 Piper 美式英语女声。合成时会展开地区中的州缩写，留出句间停顿，过滤低频及超出目标采样带宽的成分，并根据有效语音响度和峰值调节增益。试听的首句为 “Alert preview”。

### 安装 Piper 与 LJSpeech

模型作者 Bryce Beattie 将 LJSpeech medium 权重标为 public domain。训练用 LJ Speech 录音和文本由资料发布方标为 public domain。Piper 推理程序使用 GPL-3.0。保存下载版本的模型卡、依赖清单与许可证，重新分发推理程序时按该程序许可证处理。[模型作者与许可](https://brycebeattie.com/files/tts/) · [LJ Speech 数据集](https://keithito.com/LJ-Speech-Dataset/) · [固定版本模型卡](https://huggingface.co/rhasspy/piper-voices/blob/b9110752e0ab85cfcf6fc4606b9a08df4c5c1c25/en/en_US/ljspeech/medium/MODEL_CARD) · [Piper 引擎及许可](https://github.com/OHF-Voice/piper1-gpl)

以下版本组合已在 Ubuntu 26.04、x86-64、Python 3.14 上验证。将 `piper_dir` 设置为长期保存并可由 systemd 服务账号读取的绝对路径。安装新副本可重新创建 venv，复制已核验的权重和对应 JSON。

```bash
set -eu
piper_dir=/path/to/persistent/piper
mkdir -p "$piper_dir"
cd "$piper_dir"
python3 -m venv venv
venv/bin/python -m pip install --index-url https://pypi.org/simple --only-binary=:all: \
  piper-tts==1.4.2 onnxruntime==1.32.0 numpy==2.5.5 flatbuffers==25.12.19 \
  packaging==26.4 pathvalidate==3.3.1 protobuf==7.36.2
venv/bin/pip freeze >requirements.lock
base=https://huggingface.co/rhasspy/piper-voices/resolve/b9110752e0ab85cfcf6fc4606b9a08df4c5c1c25/en/en_US/ljspeech/medium
for file in en_US-ljspeech-medium.onnx en_US-ljspeech-medium.onnx.json MODEL_CARD; do
  curl -fLsS --retry 3 -C - "$base/$file" -o "$file.part"
  mv "$file.part" "$file"
done
cat >SHA256SUMS <<'EOF'
6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22  en_US-ljspeech-medium.onnx
141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860  en_US-ljspeech-medium.onnx.json
EOF
sha256sum --check SHA256SUMS
ALTERMATER_PIPER_DIR="$piper_dir" python3 /path/to/release/tools/test_voice.py
```

现场验证过的模型、venv 和许可记录位于 `/home/lenovo/altermater-releases/voice-wifi-20261207-C0I1eT/piper`。通过 `sudo systemctl edit altermater.service` 配置这个独立路径。

```ini
[Service]
Environment=ALTERMATER_PIPER_DIR=/home/lenovo/altermater-releases/voice-wifi-20261207-C0I1eT/piper
```

在发布窗口执行 `systemctl daemon-reload` 和 `systemctl restart altermater.service` 以使用新配置。服务每次遇到新语句时会启动短期推理进程，使用两个 CPU 推理线程。推理和缓存读取均离线运行。省略 `ALTERMATER_PIPER_DIR` 时使用系统 eSpeak NG 1.52+ 的 en-us 声音，Debian/Ubuntu 的依赖为 `libespeak-ng1` 和 `espeak-ng-data`。安装预检会试合成一句 eSpeak 英文。已配置的 Piper 出错时，调用方收到合成失败，可保留屏幕告警并稍后重试。

### 缓存与热备

音频位于状态目录的 `voice-cache/alerts.sqlite3`，最多保留 128 条，每条最长 60 秒。8 kHz 和 16 kHz 两档上限分别为 480,000 字节、960,000 字节。每次准备完成的音频至少保留 15 分钟，覆盖 10 分钟预警命令和 90 秒试听命令的有效期。更新前已下发的哈希仍可读取已有音频。备份分别对正式、演示两个缓存做 SQLite 在线快照，恢复到相同的状态目录结构。缺少语音缓存的早期同格式归档也可以正常恢复。
