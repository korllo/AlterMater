# 文档索引

| 文档 | 内容 | 什么时候看 |
|---|---|---|
| [用户手册 · 中文](user-guide-zh.md) | 开箱、配网、绑定、功能、OTA 与 DIY | 首次安装和日常使用 |
| [User Guide · English](user-guide-en.md) | Setup, pairing, daily controls, OTA, and DIY | First-time setup and everyday use |
| `architecture-v4.md` | 三端边界、菜单树、权限、数据模型、必备模块清单 | 动架构/加功能前 |
| `console.md` | 单端控制台的布局与交互规范（v3 时期，仍适用于 dev） | 改 UI 细节 |
| `protocol-v2.md` | 设备 ↔ 后台协议：同步、行情、表盘、位置 | 改固件或接口 |
| `build.md` | 编译、烧录、回滚、交互说明 | 刷机 |
| `troubleshooting.md` | 延迟/不更新/报错/串口占用等排障 | 出问题时先看 |
| `go-live.md` | 演示/正式两种启动、客户接入流程、上线前必补项 | 上线与交付前 |
| `deploy-online.md` | 服务器部署、systemd、nginx、备份、运维命令 | 上服务器/日常运维 |
| `cloudflare-prompt.md` | Cloudflare 隧道接入提示词与回执格式 | 配域名/HTTPS |

## 代码地图

```
backend/
  server.py        路由（设备 / 商家 / 买家 / 静态）
  app_db.py        账号域 SQLite：账号、设备、会话、用量、工单、审计
  api_mch.py       商家接口 /api/v1/mch/*
  api_portal.py    买家接口 /api/v1/portal/*
  core/            设备运行时：store / i18n / geo / weather / market
  web/
    portal/        买家后台，网站根路径使用 portal/index.html
    assets/        共享设计系统（ui.css）、common.js、preview.js
    admin/         商家后台
    dev/           本地开发控制台（固件调试）
```

## 认证

- `auth.py`：PBKDF2 密码、随机会话令牌、Cookie
- `api_auth.py`：注册 / 登录 / 退出 / 初始化管理员 / 设备绑定
- 正式模式（默认）下，商家接口需管理员会话，买家接口需登录，设备控制还需持有该设备；
  演示模式（`--demo`）关闭鉴权并载入种子数据，两者数据库分离。
