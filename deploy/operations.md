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

## OTA 发布

先从当前源码编译 `firmware/build/tfx1.ino.bin`，在本地空目录生成候选发布件。版本来自固件内的 `TFX1_RELEASE=` 标记。工具校验 ESP32-S3 应用镜像格式、分区容量、段校验和、尾部 SHA-256 与唯一的版本标记。

```bash
python3 deploy/prepare_ota.py firmware/build/tfx1.ino.bin \
  --version tfx1-0.3.6 --output /path/to/local-candidate
```

核对候选清单中的大小、版本和 SHA-256。获得生产发布授权后，将同一镜像交给服务器上的同一个命令，令 `--output` 指向 `/opt/altermater/web/firmware`。该目录应由受信的发布人员写入。命令先落盘以 SHA-256 命名的镜像，再原子替换 `manifest.json`。重复发布相同字节可安全重试，降版或同版异包会中止。保留历史哈希文件供已经开始的下载完成。工具仅更新发布目录，设备更新由后台的授权控制流程单独发起。

通过后台清单核对版本、大小和哈希后，在受控设备上验证新系统启动报告。设备通过预置信任根检查发布源 HTTPS 连接并核验目标 SHA-256。镜像尾部校验及清单哈希属于完整性校验，独立签名密钥与 Secure Boot 需另外配置。
