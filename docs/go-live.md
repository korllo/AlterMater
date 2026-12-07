# 上线清单（实战模式）

## 一、两种启动方式

| 脚本 | 模式 | 数据库 | 登录 |
|---|---|---|---|
| `tfx1\启动-演示.bat` | 演示 | `data/demo.db` | 免登录，自动灌 12 个账号 |
| `tfx1\启动-正式.bat` | 正式 | `data/app.db` | 必须登录，空库开始 |

演示模式始终打开 data/demo.db，正式模式可按配置连接 PostgreSQL 或 data/app.db。

## 二、第一次启动（正式模式）

1. 双击 `启动-正式.bat`，浏览器打开 `http://127.0.0.1:8080/admin/`
2. 会自动跳到 `/admin/login.html`，显示「初始化商家后台」→ 设置管理员密码（≥8 位）
3. 进入后台，此时账号数 0、设备 1 台（**未绑定**，等待客户认领）

## 三、客户接入的真实流程

```
设备上电 → 后台登记（account_id=0）+ 生成 6 位绑定码
        ↓  运维把绑定码告诉客户（或印在包装/屏幕上）
客户注册 /portal/login.html
        ↓
输入绑定码 → 设备归属该账号（bind_code 一次性作废）
        ↓
/portal/ 才能看到预览与控制；其他账号一律 403
```

管理员登录商家后台，在「设备绑定」按设备标签上的 MAC 查找未绑定设备，点「查看绑定码」后将该码交给买家。买家登录后可在设备概览绑定，也可用「绑定另一台」增加设备。多台设备使用页面顶部选择器切换。

## 四、权限模型（已生效）

| 范围 | 规则 |
|---|---|
| `/api/v1/mch/*` | owner 可管理，support 可读账号及设备并处理工单，viewer 可读账号、设备、用量和工单。审计和系统设置仅 owner 可见 |
| `/api/v1/portal/*` | 需登录，且只返回本人数据 |
| 设备控制（page/face/patch/todos/timer/alarm/command） | 买家只能控制已绑定的目标设备，owner 可选择已登记设备，support 和 viewer 只读 |
| 密码 | PBKDF2-SHA256，20 万次迭代，加盐；不存明文 |
| 会话 | 32 字节随机 token，HttpOnly Cookie，30 天；可在「安全与登录」单独吊销 |

## 五、用量是怎么来的（真实，不是种子）

- **活跃分钟**：设备每 150ms 同步一次，服务端按「分钟」去重累加 → 每分钟 +1
- **操作次数 / 接口调用**：客户每次切页、换表盘、改设置都 +1
- **设备在线**：90 秒无心跳自动标离线（商家侧与买家侧同步）

## 六、上线状态（2026-11-30）

| 项 | 状态 | 说明 |
|---|---|---|
| HTTPS / 域名 | ✅ | Cloudflare 隧道 + Let's Encrypt，`altermater.spotairpod.com` |
| 控制面鉴权 | ✅ | `/api/v1/admin/*` 匿名 401；`/dev/` 匿名 302 到登录 |
| 门户数据 | ✅ | 只暴露 `/api/v1/public/status`（在线、固件、表盘数），不再泄露日历/待办/位置 |
| 限流 | ✅ | 登录 12 次/IP、8 次/邮箱；注册 5 次/IP/时；改密 6 次/10 分 → 429 |
| 管理员改密 | ✅ | 商家后台「系统设置」、买家后台「安全与登录」均有表单，改完踢掉其它会话 |
| 法务页 | ✅ | `/legal/privacy.html`、`/legal/terms.html`（CCPA/GDPR 口径），门户与两端侧栏已挂 |
| 404 | ✅ | 浏览器给页面，接口给 JSON |
| 备份 | ✅ | 每天 03:20，`/var/backups/altermater`，留 14 份 |
| 日志 | ✅ | journald，`journalctl -u altermater` |
| 设备接口鉴权 | ⚠️ | 仍靠 MAC + 6 位绑定码，无设备 token（下一步） |
| 邮件 | ❌ | 未接 SMTP / Resend：注册验证、找回密码、工单通知都缺 |
| 找回密码 | ❌ | 只能登录后改；未登录走人工 |
| 支付 | ❌ | 未接 Stripe Checkout / webhook |
| 中英双语 UI | ⚠️ | 设备下发文案已双语；Web 三端仍是中文硬编码 |

## 七、账号与密钥

生产账号与密码**不写入仓库**。当前管理员在服务器上初始化：

```bash
curl -X POST https://<域名>/api/v1/auth/setup-admin \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"<自己设一个>"}'
```

`setup-admin` 仅在 `accounts` 表无管理员时可用。建完立刻在后台「系统设置 → 管理员密码」改成自己的密码。
演示数据（`--demo`）用的是另一套库 `demo.db`，与生产完全隔离。

## 八、备份与回滚

```bash
# 热备份（不锁库）
python -c "import sqlite3;s=sqlite3.connect(r'D:\开发资料\tfx1\data\app.db');d=sqlite3.connect(r'D:\开发资料\tfx1\data\app.db.bak');s.backup(d);d.close()"

# 回滚：停服 → 用 .bak 覆盖 app.db → 启动
```
