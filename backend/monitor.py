# -*- coding: utf-8 -*-
"""轻量监控与告警：设备掉线、行情断流、磁盘不足。

每 60 秒巡检一次，异常发邮件（同一类 30 分钟内只发一次），
结果同时写 events.log 并在商家后台展示。
"""

import os
import shutil
import threading
import time

import app_db as D
import mailer
from core import store

INTERVAL = 60
DEVICE_OFFLINE_SEC = 300     # 5 分钟没心跳
MARKET_STALE_SEC = 900       # 15 分钟行情不更新
DISK_MIN_FREE = 0.08         # 剩余小于 8%
ALERT_COOLDOWN = 1800        # 同类告警 30 分钟内不重复

_LOCK = threading.Lock()
_ITEMS = []                  # 当前异常
_LAST = {}                   # kind -> ts


def items():
    with _LOCK:
        return list(_ITEMS)


def _emit(kind, title, detail):
    """记录 + 按冷却发信。"""
    now = time.time()
    with _LOCK:
        if now - _LAST.get(kind, 0) < ALERT_COOLDOWN:
            return False
        _LAST[kind] = now
    try:
        store.log_event({"type": "alert", "kind": kind, "title": title, "detail": detail})
    except Exception:
        pass
    if mailer.configured():
        subj, text, html = mailer.alert_mail(title, detail if isinstance(detail, list) else [detail])
        mailer.send_async(mailer.ALERT_TO, subj, text, html)
    return True


def check_once():
    """返回当前异常列表。"""
    now = time.time()
    found = []

    for row in D.q("SELECT mac,name,fw,last_seen FROM devices WHERE last_seen>0"):
        gap = now - (row["last_seen"] or 0)
        if gap > DEVICE_OFFLINE_SEC:
            found.append({
                "kind": "device:" + row["mac"], "level": "error", "title": "Device offline",
                "detail": "Last heartbeat %d min ago (%s / %s)" % (gap // 60, row["mac"], row["fw"] or "-"),
            })

    with store.LOCK:
        markets = [(mac, store.for_device(mac)["market"].get("updated")) for mac in store.device_ids()]
    for mac, updated in markets:
        if updated and now - updated > MARKET_STALE_SEC:
            found.append({"kind": "market:" + mac, "level": "warn", "title": "Market data stalled",
                          "detail": "No new quotes for %s in %d min" % (mac, (now - updated) // 60)})

    try:
        du = shutil.disk_usage("/opt")
        free = du.free / float(du.total)
        if free < DISK_MIN_FREE:
            found.append({
                "kind": "disk", "level": "error", "title": "Low disk space",
                "detail": "%.1f%% free (%d GB available)" % (free * 100, du.free // (1024 ** 3)),
            })
    except Exception:
        pass

    with _LOCK:
        _ITEMS[:] = found

    for it in found:
        _emit(it["kind"], it["title"], it["detail"])
    return found


def start():
    def loop():
        time.sleep(20)
        while True:
            try:
                check_once()
            except Exception as e:
                print("[monitor] 巡检异常:", e)
            time.sleep(INTERVAL)

    threading.Thread(target=loop, daemon=True).start()
