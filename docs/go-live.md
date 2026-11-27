# 上线清单（实战模式）

## 一、两种启动方式

| 脚本 | 模式 | 数据库 | 登录 |
|---|---|---|---|
| `tfx1\启动-演示.bat` | 演示 | `data/demo.db` | 免登录，自动灌 12 个账号 |
| `tfx1\启动-正式.bat` | 正式 | `data/app.db` | 必须登录，空库开始 |

两个库完全隔离，演示数据不会污染正式库。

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

运维查当前设备的绑定码：

```bash
curl -s http://127.0.0.1:8080/api/v1/device/bindcode
```

## 四、权限模型（已生效）

| 范围 | 规则 |
|---|---|
| `/api/v1/mch/*` | 需 `role ∈ owner/support/viewer` 的会话，否则 401 |
| `/api/v1/portal/*` | 需登录，且只返回本人数据 |
| 设备控制（page/face/patch/todos/timer/alarm/command） | 需登录 **且** 该账号持有这台设备，否则 403 |
| 密码 | PBKDF2-SHA256，20 万次迭代，加盐；不存明文 |
| 会话 | 32 字节随机 token，HttpOnly Cookie，30 天；可在「安全与登录」单独吊销 |

## 五、用量是怎么来的（真实，不是种子）

- **活跃分钟**：设备每 150ms 同步一次，服务端按「分钟」去重累加 → 每分钟 +1
- **操作次数 / 接口调用**：客户每次切页、换表盘、改设置都 +1
- **设备在线**：90 秒无心跳自动标离线（商家侧与买家侧同步）

## 六、上线前必须补的（当前是本地可用，不是公网可用）

| 项 | 现状 | 上线要求 |
|---|---|---|
| HTTPS | 无 | Nginx/Caddy 反代 + 证书；Cookie 加 `Secure` |
| `/dev/` 暴露 | 无鉴权 | 只允许内网/本机，或加 IP 白名单，**绝不能对公网开放** |
| 设备接口 | 无鉴权（靠局域网） | 设备 token：固件加 `X-Device-Token`，服务端校验 |
| 邮件 | 未接 | 注册验证、工单回复通知（SMTP 或 Resend/Postmark） |
| 找回密码 | 无 | 依赖邮件；至少提供人工重置 |
| 支付 | 无 | Stripe Checkout + webhook 改 `plan/quota` |
| 限流 | 无 | 登录/注册按 IP 限流，防撞库 |
| 备份 | 无 | 每日备份 `data/app.db` + `state.json`（sqlite `.backup`） |
| 日志 | 控制台 | 落文件 + 按天切分，保留 30 天 |
| 管理员改密 | 无 UI | 先手工：`python -c "import app_db,auth; ..."`，后续补页面 |

## 七、当前测试账号（请立即修改）

| 角色 | 账号 | 密码 |
|---|---|---|
| 商家管理员 | `admin@tfx1.local` | `Tfx1-admin-2026` |
| 客户 | `michael@northwindlabs.com` | `customer-2026` |
| 客户 | `sarah@studionine.co` | `customer-2026`（未绑定设备） |

## 八、备份与回滚

```bash
# 热备份（不锁库）
python -c "import sqlite3;s=sqlite3.connect(r'D:\开发资料\tfx1\data\app.db');d=sqlite3.connect(r'D:\开发资料\tfx1\data\app.db.bak');s.backup(d);d.close()"

# 回滚：停服 → 用 .bak 覆盖 app.db → 启动
```
