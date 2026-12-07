# -*- coding: utf-8 -*-
"""TF-X1 本机后台 v2

  python server.py                 # 监听 0.0.0.0:8080
  python server.py --port 9000

设备: GET /api/v1/device/sync       控制台: http://127.0.0.1:8080/
"""

import argparse
import collections
import json
import socket
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import app_db
import api_auth
import api_mch
import api_portal
import monitor
from core import alerts, geo, i18n, market, store, weather

PORT = 8080
STARTED = time.time()
_last_touch = 0.0
_last_touch_err = 0.0
_last_min = {}


def _owner_of(mac):
    if not mac:
        return 0
    row = app_db.one("SELECT account_id FROM devices WHERE mac=?", (mac,))
    return (row or {}).get("account_id") or 0


def _meter(mac, minutes=0, switches=0, api_calls=0):
    aid = _owner_of(mac)
    if aid:
        try:
            app_db.meter(aid, minutes, switches, api_calls)
        except Exception:
            pass
SYNC_LOG = collections.deque(maxlen=80)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")

LOCK = store.LOCK


def _lan_ip():
    """本机在局域网里的地址 —— 设备就是连这个。"""
    so = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        so.connect(("8.8.8.8", 53))
        return so.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        so.close()


FW_DIR = os.path.join(WEB_DIR, "firmware")
_fw_cache = {"mtime": 0, "info": {}}


def _firmware_manifest():
    """当前可推送的固件信息。文件放在 web/firmware/tfx1.bin，旁边可放 version.txt。"""
    path = os.path.join(FW_DIR, "tfx1.bin")
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {"ok": False, "error": "no firmware"}
    if _fw_cache["mtime"] != mt:
        import hashlib
        with open(path, "rb") as f:
            data = f.read()
        ver = ""
        vp = os.path.join(FW_DIR, "version.txt")
        if os.path.exists(vp):
            with open(vp, "r", encoding="utf-8") as f:
                ver = f.read().strip()
        _fw_cache.update({"mtime": mt, "info": {
            "ok": True,
            "version": ver or "unknown",
            "size": len(data),
            "md5": hashlib.md5(data).hexdigest(),
            "url": "/firmware/tfx1.bin",
        }})
    return _fw_cache["info"]


def _bootstrap():
    s = store.STATE
    if not s["todos"]:
        s["todos"] = [
            {"id": 1, "text": "确认屏幕与触摸引脚", "done": True},
            {"id": 2, "text": "刷入自写固件", "done": False},
        ]
    if not s["alarms"]:
        s["alarms"] = [
            {"id": 1, "time": "08:30", "days": [0, 1, 2, 3, 4], "enabled": False, "label": "起床"},
        ]
    market.set_range(s.get("market_range", "1D"))
    if s.get("market_symbols"):
        market.set_watchlist(s["market_symbols"])
    store.save()


def _geo_refresh(silent=True, force=False, ip=None):
    loc = store.STATE["location"]
    # 用户手动定过城市，就别被 IP 覆盖
    if not force and loc.get("source") == "manual" and loc.get("lat"):
        return False, "manual override"
    info, err = geo.detect(ip)
    with LOCK:
        if info:
            cur = store.STATE["location"]
            cur.update(info)
            store.bump("geo")
            # 顺带用城市名更新天气城市（仅首次或有变化时）
            store.save()
            print("[geo] %s, %s (%s) %s" % (info.get("city"), info.get("country"),
                                            info.get("tz_id"),
                                            geo.offset_label(info.get("utc_offset", 0))))
            try:
                weather.refresh()
            except Exception as e:
                print("[weather] 自动刷新失败:", e)
            return True, None
        if not silent:
            print("[geo] 识别失败:", err)
        return False, err


class Handler(BaseHTTPRequestHandler):
    server_version = "TFX1Backend/2.0"
    # 必须 HTTP/1.1 才能 keep-alive：设备长轮询要复用同一条 TLS 连接
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/device/sync" in (self.path or ""):
            return
        print("[%s] %s" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---------- 工具 ----------
    def _client_ip(self):
        """线上真实访客 IP：Cloudflare → nginx 透传；仅本机回环才信任代理头。"""
        peer = (self.client_address or ("",))[0]
        if peer not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return peer
        h = self.headers
        for k in ("CF-Connecting-IP", "X-Real-IP", "X-Forwarded-For"):
            v = (h.get(k) or "").split(",")[0].strip()
            if v:
                return v
        return peer

    def _json(self, obj, code=200, cookies=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        for c in (cookies or []):
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            try:
                return {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode("utf-8")).items()}
            except Exception:
                return {}

    def _not_found(self, path=""):
        """浏览器给页面，接口给 JSON。"""
        accept = self.headers.get("Accept") or ""
        page = os.path.join(WEB_DIR, "404.html")
        if "text/html" in accept and os.path.isfile(page):
            with open(page, "rb") as f:
                body = f.read()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
        else:
            self._json({"error": "not found", "path": path}, 404)

    def _static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        if rel.endswith("/"):
            rel += "index.html"
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if os.path.isdir(full):
            full = os.path.join(full, "index.html")
        if not full.startswith(WEB_DIR) or not os.path.isfile(full):
            self._not_found(path)
            return
        ext = os.path.splitext(full)[1].lower()
        ctype = {".html": "text/html; charset=utf-8",
                 ".css": "text/css; charset=utf-8",
                 ".js": "application/javascript; charset=utf-8",
                 ".json": "application/json; charset=utf-8",
                 ".svg": "image/svg+xml", ".png": "image/png",
                 ".ico": "image/x-icon"}.get(ext, "application/octet-stream")
        with open(full, "rb") as f:
            body = f.read()

        # Range 支持：固件 OTA 分块下载，断了能续传
        status, start, end = 200, 0, len(body) - 1
        rng = self.headers.get("Range") or ""
        # 兼容 ?r=start-end：ESP32 的 HTTPClient 加请求头不稳，URL 参数更可靠
        if not rng and "r=" in (self.path or ""):
            try:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                v = (q.get("r") or [""])[0]
                if v:
                    rng = "bytes=" + v
            except Exception:
                pass
        if rng.startswith("bytes=") and len(body) > 0:
            spec = rng[6:].split(",")[0].strip()
            a, _, b = spec.partition("-")
            try:
                if a == "" and b:
                    start = max(0, len(body) - int(b))
                elif a:
                    start = int(a)
                    if b:
                        end = min(int(b), len(body) - 1)
                if 0 <= start <= end < len(body):
                    status = 206
                else:
                    start, end, status = 0, len(body) - 1, 200
            except ValueError:
                start, end, status = 0, len(body) - 1, 200

        chunk = body[start:end + 1]
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(chunk)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, len(body)))
        self.end_headers()
        self.wfile.write(chunk)

    # ---------- 设备同步（拆成两步，长轮询要复用） ----------
    def _device_touch(self, qs):
        """登记心跳台账：谁在线、IP、信号、用量。调用方需持有 LOCK。"""
        mac = (qs.get("mac") or [""])[0]
        fw = (qs.get("fw") or [""])[0]
        if not mac:
            return mac, fw
        store.STATE["device"].update({"mac": mac, "fw": fw, "last_seen": store.now_ts()})
        global _last_touch
        if time.time() - _last_touch > 20:
            _last_touch = time.time()
            try:
                _rssi = (qs.get("rssi") or [""])[0]
                app_db.touch_device(
                    mac, fw, True, ip=self._client_ip(),
                    rssi=int(_rssi) if _rssi.lstrip("-").isdigit() else 0)
            except Exception as e:
                # 以前这里是 pass。写库悄悄失败会让后台一直显示"离线"，
                # 而设备其实每 2 秒都在同步 —— 至少让它出声，30 秒一条。
                global _last_touch_err
                if time.time() - _last_touch_err > 30:
                    _last_touch_err = time.time()
                    print("[device] 心跳写库失败:", type(e).__name__, e)
        key = time.strftime("%Y-%m-%d %H:%M")
        if _last_min.get(mac) != key:
            _last_min[mac] = key
            _meter(mac, minutes=1)
        return mac, fw

    def _device_snapshot(self, qs):
        """组装一次同步载荷。调用方需持有 LOCK。"""
        mac = (qs.get("mac") or [""])[0]
        rev = (qs.get("rev") or [None])[0]
        dev_page = (qs.get("page") or [""])[0]
        g = lambda k: (qs.get(k) or [""])[0]
        diag = {k: g(k) for k in ("rc", "rp", "rd", "sd", "ra", "rssi", "heap") if g(k)}
        store.check_alarms()
        payload = store.snapshot(rev, i18n.device_payload(store.STATE["locale"]))
        # 命令是一次性的：交出去必须清空。
        # 之前只塞不清，设备每次同步都会收到同一条，"试听"变成无限重播；
        # 而且 payload 里永远有 cmd，changed 永远是 True，整包一直重发。
        if payload.get("cmd"):
            store.log_event({"type": "cmd_sent", "cmd": payload["cmd"][:4]})
            store.STATE["cmd"] = []
        if dev_page:
            store.STATE["device"]["page"] = dev_page
        if diag:
            store.STATE["device"]["diag"] = diag
        if diag.get("rssi"):
            store.STATE["device"]["rssi"] = int(diag["rssi"])
        SYNC_LOG.append({
            "t": time.time(), "mac": mac, "ip": self._client_ip(),
            "ua": (self.headers.get("User-Agent") or "")[:60],
            "rev_in": rev, "rev_srv": payload.get("rev"),
            "changed": bool(payload.get("changed")), "page": dev_page,
            "server_page": store.STATE["pages"]["current"], "diag": diag,
        })
        return payload

    def _device_sync(self, qs):
        """一次完整同步。调用方需持有 LOCK。"""
        self._device_touch(qs)
        return self._device_snapshot(qs)

    # ---------- GET ----------
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        try:
            self._do_get()
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
            except Exception:
                pass

    def _do_get(self):
        parsed = urllib.parse.urlparse(self.path)
        path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)

        if path.startswith("/api/v1/auth/"):
            obj, code = api_auth.handle_get(path, qs, self.headers)
            self._json(obj, code)
            return

        if path == "/api/v1/device/bindcode":
            mac = (qs.get("mac") or [""])[0] or store.STATE["device"].get("mac", "")
            self._json({"ok": True, "mac": mac, "bind": app_db.ensure_bind_code(mac)})
            return

        if path.startswith("/api/v1/mch/"):
            if not app_db.DEMO and not api_auth.is_admin(self.headers):
                self._json({"ok": False, "error": "请先登录管理后台"}, 401)
                return
            obj, code = api_mch.handle_get(path, qs)
            self._json(obj, code)
            return

        if path == "/api/v1/portal/accounts":
            if not app_db.DEMO:
                self._json({"ok": False, "error": "演示接口已关闭"}, 403)
                return

        if path == "/api/v1/portal/bind":
            r = api_auth.handle_post(path, body, self.headers)
            self._json(r[0], r[1], r[2] if len(r) > 2 else None)
            return

        if path.startswith("/api/v1/portal/"):
            acct = None
            if not app_db.DEMO:
                acct = api_auth.current(self.headers)
                if not acct:
                    self._json({"ok": False, "error": "请先登录"}, 401)
                    return
            obj, code = api_portal.handle_get(path, qs, acct)
            self._json(obj, code)
            return

        if path == "/api/v1/health":
            self._json({"ok": True, "service": "altermater", "version": "2.0",
                        "mode": "demo" if app_db.DEMO else "prod",
                        "uptime": int(time.time() - STARTED),
                        "locale": store.STATE["locale"],
                        "device_last_seen": store.STATE["device"].get("last_seen")})
            return

        if path == "/api/v1/i18n":
            loc = (qs.get("locale") or [store.STATE["locale"]])[0]
            self._json({
                "locale": loc,
                "locales": [{"id": k, "name": i18n.T[k]["name"]} for k in i18n.LOCALES],
                "web": i18n.get(loc, "web"),
                "device": i18n.device_payload(loc),
                "zones": i18n.COMMON_ZONES,
                "faces": i18n.faces_payload(loc),
            })
            return

        # 控制面：登录后才允许读；设备侧 /device/* 不走这里
        if path.startswith("/api/v1/admin/"):
            if not app_db.DEMO and not api_auth.current(self.headers):
                self._json({"ok": False, "error": "请先登录"}, 401)
                return

        # 长轮询：请求挂住最多 28 秒，rev 一变立刻回；期间连接不空闲，Cloudflare 不会断
        if path == "/api/v1/device/wait":
            try:
                rev0 = int((qs.get("rev") or ["0"])[0])
            except Exception:
                rev0 = 0
            try:
                tmo = float((qs.get("t") or ["25"])[0])
            except Exception:
                tmo = 25.0
            tmo = max(1.0, min(28.0, tmo))
            with LOCK:
                self._device_touch(qs)          # 先登记心跳
            store.wait_change(rev0, tmo)        # 放开锁等变化
            with LOCK:
                payload = self._device_sync(qs)  # 醒来取最新状态
            self._json(payload)
            return

        with LOCK:
            if path == "/api/v1/device/sync":
                self._json(self._device_sync(qs))
                return

            if path == "/api/v1/device/market":
                mrev = (qs.get("rev") or [None])[0]
                self._json(store.market_payload(mrev))
                return

            if path == "/api/v1/admin/debug/sync":
                self._json({"ok": True, "log": list(SYNC_LOG)[-40:]})
                return

            if path == "/api/v1/admin/state":
                store.tick_timers()
                store.check_alarms()
                s = json.loads(json.dumps(store.STATE))
                t = store.local_struct()
                s["local"] = {"year": t.tm_year, "month": t.tm_mon, "day": t.tm_mday,
                              "hour": t.tm_hour, "minute": t.tm_min, "second": t.tm_sec,
                              "weekday": t.tm_wday}
                s["calendar"] = store.calendar_grid(t)
                s["server_time"] = store.now_ts()
                # 设备实际 2.5 秒一次同步；跨洋链路偶有 15-30 秒空档，
                # 阈值放到 45 秒（约 18 次漏报）再判离线，避免抖动被误报
                # 跨洋隧道偶有 30-60 秒抖动，45 秒判离线会让后台红一下又绿。
                # 120 秒与门户口径一致；真坏了由 monitor.py 在 5 分钟后发邮件。
                s["device_online"] = (time.time() - (s["device"].get("last_seen") or 0)) < 120
                s["locales"] = [{"id": k, "name": i18n.T[k]["name"]} for k in i18n.LOCALES]
                s["zones"] = i18n.COMMON_ZONES
                s["offset_label"] = geo.offset_label(s["location"].get("utc_offset", 0))
                s["face"] = s.get("face", "flip")
                s["faces"] = i18n.faces_payload(s["locale"])
                s["backend_url"] = "http://%s:%d/api/v1" % (_lan_ip(), PORT)
                self._json(s)
                return

            if path == "/api/v1/admin/market/probe":
                self._json({"ok": True, "probe": market.probe()})
                return

            if path == "/api/v1/admin/market/search":
                q = (qs.get("q") or [""])[0]
                self._json({"ok": True, "items": market.search_stock(q) if q else []})
                return

            if path == "/api/v1/admin/events":
                lines = []
                if os.path.exists(store.EVENT_LOG):
                    with open(store.EVENT_LOG, "r", encoding="utf-8") as f:
                        lines = f.readlines()[-80:]
                self._json([json.loads(x) for x in lines if x.strip()][::-1])
                return

        if path == "/api/v1/device/fw":
            self._json(_firmware_manifest())
            return

        if path == "/api/v1/public/status":
            s = store.STATE
            d = s.get("device") or {}
            # 内存里的 last_seen 重启即丢，门户用库里的，免得一重启就显示离线
            row = app_db.one("SELECT fw, last_seen FROM devices ORDER BY last_seen DESC LIMIT 1") or {}
            seen = max(d.get("last_seen") or 0, row.get("last_seen") or 0)
            self._json({
                "ok": True,
                "device_online": bool(seen) and (time.time() - seen < 120),
                "last_seen": int(seen or 0),
                # 库里更权威（服务重启后内存是空的）
                "fw": (row.get("fw") or d.get("fw") or "").replace("tfx1-", "v"),
                "faces": len(i18n.faces_payload(s["locale"]) or []),
                "uptime": int(time.time() - STARTED),
            })
            return

        # 开发台同样要登录，避免公网裸奔
        if path.startswith("/dev"):
            if not app_db.DEMO and not api_auth.current(self.headers):
                self.send_response(302)
                self.send_header("Location", "/admin/login.html?next=/dev/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        self._static(path)

    # ---------- POST ----------
    def do_POST(self):
        try:
            self._do_post()
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
            except Exception:
                pass

    def _do_post(self):
        path = urllib.parse.urlparse(self.path).path
        body = self._body()

        if path.startswith("/api/v1/auth/"):
            r = api_auth.handle_post(path, body, self.headers)
            obj, code = r[0], r[1]
            self._json(obj, code, r[2] if len(r) > 2 else None)
            return

        if path == "/api/v1/device/bindcode":
            mac = (qs.get("mac") or [""])[0] or store.STATE["device"].get("mac", "")
            self._json({"ok": True, "mac": mac, "bind": app_db.ensure_bind_code(mac)})
            return

        if path.startswith("/api/v1/mch/"):
            if not app_db.DEMO and not api_auth.is_admin(self.headers):
                self._json({"ok": False, "error": "请先登录管理后台"}, 401)
                return
            obj, code = api_mch.handle_post(path, body)
            self._json(obj, code)
            return

        if path == "/api/v1/portal/bind":
            r = api_auth.handle_post(path, body, self.headers)
            self._json(r[0], r[1], r[2] if len(r) > 2 else None)
            return

        if path.startswith("/api/v1/portal/"):
            acct = None
            if not app_db.DEMO:
                acct = api_auth.current(self.headers)
                if not acct:
                    self._json({"ok": False, "error": "请先登录"}, 401)
                    return
            obj, code = api_portal.handle_post(path, body, acct)
            self._json(obj, code)
            return

        CONTROL = ("/api/v1/admin/page", "/api/v1/admin/face", "/api/v1/admin/patch",
                   "/api/v1/admin/todos", "/api/v1/admin/timer", "/api/v1/admin/alarm",
                   "/api/v1/admin/command", "/api/v1/admin/locale", "/api/v1/admin/location",
                   "/api/v1/admin/weather/refresh", "/api/v1/admin/market/watchlist",
                   "/api/v1/admin/market/range", "/api/v1/admin/chime",
                   "/api/v1/admin/alert/refresh")
        if not app_db.DEMO and path in CONTROL:
            acct = api_auth.current(self.headers)
            mac = store.STATE["device"].get("mac", "")
            is_staff = bool(acct and acct.get("role") in ("owner", "support"))
            owned = is_staff or (acct and app_db.one(
                "SELECT id FROM devices WHERE mac=? AND account_id=?", (mac, acct["id"])))
            if not owned:
                self._json({"ok": False, "error": "没有这台设备的控制权限"}, 403)
                return

        with LOCK:
            s = store.STATE

            if path == "/api/v1/device/event":
                store.log_event(body)
                if body.get("type") == "page_change" and body.get("page"):
                    s["pages"]["current"] = body["page"]
                    store.save()
                # 注意：命令队列只由 /device/sync 与 /device/wait 消费。
                # 这里若也清空，设备随手上报一个事件就会把待执行命令吃掉。
                self._json({"ok": True})
                return

            if path == "/api/v1/device/heartbeat":
                s["device"]["last_seen"] = store.now_ts()
                s["device"]["rssi"] = body.get("rssi", 0)
                self._json({"ok": True})
                return

            if path == "/api/v1/admin/locale":
                loc = body.get("locale")
                if loc in i18n.LOCALES:
                    s["locale"] = loc
                    store.bump("locale:" + loc)
                self._json({"ok": True, "rev": s["rev"], "locale": s["locale"]})
                return

            if path == "/api/v1/admin/face":
                f = body.get("face")
                if f:
                    s["face"] = f
                    store.bump("face:" + f)
                    _meter(store.STATE["device"].get("mac", ""), switches=1, api_calls=1)
                self._json({"ok": True, "rev": s["rev"], "face": s["face"]})
                return

            if path == "/api/v1/admin/agent":
                s["agent"].update({k: body[k] for k in
                                   ("state", "title", "detail", "slot", "elapsed_sec") if k in body})
                store.bump("agent")
                self._json({"ok": True, "rev": s["rev"]})
                return

            if path == "/api/v1/admin/page":
                page = body.get("page")
                if page:
                    s["pages"]["current"] = page
                    if body.get("force"):
                        s.setdefault("cmd", []).append("PAGE:" + page)
                    store.bump("page:" + page)
                    _meter(store.STATE["device"].get("mac", ""), switches=1, api_calls=1)
                self._json({"ok": True, "rev": s["rev"]})
                return

            if path == "/api/v1/admin/patch":
                for key in ("settings", "pages", "clock", "weather", "agent"):
                    if isinstance(body.get(key), dict):
                        s[key].update(body[key])
                if body.get("time_format") in ("12h", "24h"):
                    s["time_format"] = body["time_format"]
                store.bump("patch")
                _meter(store.STATE["device"].get("mac", ""), switches=1, api_calls=1)
                self._json({"ok": True, "rev": s["rev"]})
                return

            if path == "/api/v1/admin/todos":
                s["todos"] = body.get("todos", [])
                store.bump("todos")
                self._json({"ok": True, "rev": s["rev"], "todos": s["todos"]})
                return

            if path == "/api/v1/admin/alarm":
                act = body.get("action", "save")
                if act == "add":
                    s["alarms"].append({
                        "id": int(time.time() * 1000) % 100000,
                        "time": body.get("time", "07:00"),
                        "days": body.get("days", []),
                        "enabled": body.get("enabled", True),
                        "label": body.get("label", ""),
                    })
                elif act == "delete":
                    s["alarms"] = [a for a in s["alarms"] if a.get("id") != body.get("id")]
                elif act == "toggle":
                    for a in s["alarms"]:
                        if a.get("id") == body.get("id"):
                            a["enabled"] = bool(body.get("enabled"))
                elif act == "stop":
                    s["alarm_active"] = None
                store.bump("alarm:" + act)
                self._json({"ok": True, "rev": s["rev"], "alarms": s["alarms"],
                            "alarm": s.get("alarm_active")})
                return

            if path == "/api/v1/admin/timer":
                action = body.get("action", "start")
                total = int(body.get("total_sec", 1500))
                timers = s["timers"]
                if action == "start":
                    timers.append({"id": int(time.time() * 1000) % 100000,
                                   "label": body.get("label", "Focus"), "total_sec": total,
                                   "remain_sec": total, "running": True,
                                   "started_at": time.time()})
                elif action in ("pause", "resume", "reset") and timers:
                    t = timers[-1]
                    store.tick_timers()
                    if action == "pause":
                        t["remain_sec"] = t.get("live_remain", t["remain_sec"])
                        t["running"] = False
                        t.pop("started_at", None)
                    elif action == "resume":
                        t["started_at"] = time.time()
                        t["running"] = True
                    else:
                        t["remain_sec"] = t["total_sec"]
                        t["running"] = False
                        t.pop("started_at", None)
                elif action == "clear":
                    s["timers"] = []
                store.bump("timer:" + action)
                self._json({"ok": True, "rev": s["rev"], "timers": s["timers"]})
                return

            if path == "/api/v1/admin/timezone":
                off = body.get("utc_offset")
                if off is not None:
                    s["location"]["utc_offset"] = int(off)
                    s["location"]["source"] = "manual"
                    s["location"]["tz_id"] = ""
                    s["location"]["updated"] = store.now_ts()
                    store.bump("tz:manual")
                if body.get("city") is not None:
                    s["location"]["city"] = body["city"]
                self._json({"ok": True, "rev": s["rev"], "location": s["location"],
                            "offset_label": geo.offset_label(s["location"]["utc_offset"])})
                return

            if path in ("/api/v1/admin/geo/detect", "/api/v1/admin/location"):
                pass  # 网络请求放锁外

            if path == "/api/v1/admin/chime":
                ch = dict(s.get("chime") or {"enabled": False, "volume": 60,
                                             "preset": "westminster"})
                if body.get("enabled") is not None:
                    ch["enabled"] = bool(body["enabled"])
                if body.get("volume") is not None:
                    ch["volume"] = max(0, min(100, int(body["volume"])))
                if body.get("preset") in ("westminster", "bigben", "school",
                                          "digital", "marimba"):
                    ch["preset"] = body["preset"]
                s["chime"] = ch
                store.bump("chime")
                if body.get("test"):        # 试听：让设备立刻响一次
                    s.setdefault("cmd", []).append("CHIME:" + ch["preset"])
                    store.bump("chime:test")
                self._json({"ok": True, "chime": ch})
                return

            if path == "/api/v1/admin/alert/refresh":
                loc = s.get("location") or {}
                lat, lon = float(loc.get("lat") or 0), float(loc.get("lon") or 0)
                in_us = (24.0 <= lat <= 71.5 and -170.0 <= lon <= -66.0) or \
                        (18.0 <= lat <= 23.0 and -161.0 <= lon <= -154.0)
                if not in_us:
                    s["alert"] = None
                    store.bump("alert:clear")
                    self._json({"ok": True, "alert": None, "count": 0, "reason": "not_us"})
                    return
                res = alerts.fetch(lat, lon)
                if not res.get("ok"):
                    self._json({"ok": False, "error": "取不到 NWS 数据，稍后再试"}, 502)
                    return
                brief = alerts.summarize(res)
                s["alert"] = brief if (res.get("items") or []) else None
                store.bump("alert:manual")
                self._json({"ok": True, "alert": s["alert"],
                            "count": len(res.get("items") or [])})
                return

            if path == "/api/v1/admin/market/watchlist":
                items = body.get("symbols")
                if isinstance(items, list):
                    s["market_symbols"] = market.set_watchlist(items)
                    s["market"] = market.snapshot()
                    store.bump("market:watchlist")
                self._json({"ok": True, "symbols": s.get("market_symbols", [])})
                return

            if path == "/api/v1/admin/market/range":
                rng = body.get("range")
                if rng:
                    s["market_range"] = market.set_range(rng)
                    s["market"] = market.snapshot()
                    store.bump("market:range:" + rng)
                self._json({"ok": True, "range": s.get("market_range", "1D"),
                            "market": s.get("market")})
                return

            if path == "/api/v1/admin/command":
                cmd = body.get("cmd")
                if cmd:
                    s.setdefault("cmd", []).append(cmd)
                    store.log_event({"type": "cmd", "cmd": cmd})
                    store.bump("cmd:%s" % cmd[:20])
                self._json({"ok": True, "queued": s["cmd"]})
                return

        if path == "/api/v1/admin/location":
            name = (body.get("city") or "").strip()
            if not name:
                self._json({"ok": False, "error": "empty city"}, 400)
                return
            info = geo.geocode(name)
            if not info:
                self._json({"ok": False, "error": "not found"}, 404)
                return
            with LOCK:
                store.STATE["location"].update(info)
                store.bump("location:manual")
            try:
                weather.refresh()
            except Exception as e:
                print("[weather] 刷新失败:", e)
            self._json({"ok": True, "location": store.STATE["location"],
                        "weather": store.STATE["weather"]})
            return

        if path == "/api/v1/admin/geo/detect":
            ok, err = _geo_refresh(silent=False, force=True, ip=self._client_ip())
            self._json({"ok": ok, "error": err, "location": store.STATE["location"]})
            return

        if path == "/api/v1/admin/weather/refresh":
            try:
                w = weather.refresh(body.get("city_code"))
                self._json({"ok": True, "weather": w})
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 502)
            return

        self._json({"error": "unknown endpoint"}, 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--no-geo", action="store_true", help="启动时不自动识别 IP 位置")
    ap.add_argument("--demo", action="store_true", help="演示模式：灌种子数据并关闭登录")
    args = ap.parse_args()
    global PORT
    PORT = args.port
    app_db.set_demo(args.demo)

    _bootstrap()

    def market_loop():
        last_sig = None
        while True:
            try:
                snap = market.refresh()
                if snap.get("symbols"):
                    sig = (snap.get("range"),
                           tuple((x.get("id"), round(x.get("price") or 0, 4),
                                  round(x.get("pct") or 0, 2), x.get("stale"))
                                 for x in snap["symbols"]))
                    with LOCK:
                        store.STATE["market"] = snap
                        if sig != last_sig:
                            last_sig = sig
                            store.bump_market()   # 不写盘、不触发整屏重绘
            except Exception as e:
                print("[market] 刷新异常:", e)
            time.sleep(20)

    threading.Thread(target=market_loop, daemon=True).start()
    monitor.start()

    def alert_loop():
        """按设备经纬度取 NWS 预警。

        循环本身 15 秒转一圈（很轻，只读内存里的坐标）：
          - 位置一变立刻处理，不用等 5 分钟
          - 在美国境内：没变化就 300 秒才真正发一次网络请求
          - 出了美国：立刻清空，屏幕上不会挂着旧的红条
        """
        last_ids = set()
        last_pos = None
        last_fetch = 0.0
        while True:
            try:
                loc = store.STATE.get("location") or {}
                lat, lon = float(loc.get("lat") or 0), float(loc.get("lon") or 0)
                moved = (last_pos is None or abs(lat - last_pos[0]) > 1e-4
                         or abs(lon - last_pos[1]) > 1e-4)
                if moved:
                    last_pos = (lat, lon)
                    last_ids = set()      # 换了地方，旧的已通知记录作废

                # NWS 只覆盖美国（含阿拉斯加/夏威夷）
                in_us = (24.0 <= lat <= 71.5 and -170.0 <= lon <= -66.0) or \
                        (18.0 <= lat <= 23.0 and -161.0 <= lon <= -154.0)
                if not in_us:
                    with LOCK:
                        if store.STATE.get("alert") is not None:
                            store.STATE["alert"] = None
                            store.bump("alert:clear")
                    time.sleep(15)
                    continue

                if moved or time.time() - last_fetch >= 300:
                    last_fetch = time.time()
                    res = alerts.fetch(lat, lon)
                    if res.get("ok"):
                        brief = alerts.summarize(res)
                        ids = {x["id"] for x in res.get("items") or []}
                        with LOCK:
                            old = store.STATE.get("alert")
                            if json.dumps(old, sort_keys=True, ensure_ascii=False) != \
                               json.dumps(brief, sort_keys=True, ensure_ascii=False):
                                store.STATE["alert"] = brief
                                store.bump("alert")
                        severe = [x for x in (res.get("items") or [])
                                  if x["severity"] in ("Extreme", "Severe")
                                  and x["id"] not in last_ids]
                        for x in severe[:3]:
                            subj, text, html = mailer.alert_mail(
                                "美国灾害预警：%s" % x["event"],
                                ["级别：%s" % x["severity"], x["headline"],
                                 "区域：%s" % x["area"], "结束：%s" % x["ends"]])
                            mailer.send_async(mailer.ALERT_TO, subj, text, html)
                        last_ids = ids
                    else:
                        last_fetch = time.time() - 240   # 失败的话 60 秒后再试
            except Exception as e:
                print("[alert] 刷新失败:", e)
            time.sleep(15)

    threading.Thread(target=alert_loop, daemon=True).start()

    if not args.no_geo:
        threading.Thread(target=_geo_refresh, args=(True,), daemon=True).start()

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    s = store.STATE
    print("TF-X1 后台 v2 已启动（%s）" % ("演示模式 · 已灌种子数据、免登录" if args.demo else "正式模式 · 需登录"))
    print("  控制台    http://127.0.0.1:%d/" % args.port)
    print("  设备接口  http://%s:%d/api/v1/device/sync" % (args.host, args.port))
    print("  语言      %s" % s["locale"])
    print("  时区      %s (%s)" % (geo.offset_label(s["location"].get("utc_offset", 0)),
                                   s["location"].get("city") or "未定位"))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        srv.server_close()


if __name__ == "__main__":
    main()
