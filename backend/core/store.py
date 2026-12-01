# -*- coding: utf-8 -*-
"""状态存储、版本号、计时器与闹钟。

所有写操作都要 bump()，rev 变了设备才会重绘——
这是「不刷屏」的关键。
"""

import json
import os
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(BASE_DIR, "state.json")
EVENT_LOG = os.path.join(BASE_DIR, "events.log")

LOCK = threading.RLock()

# 长轮询唤醒：设备挂着 /device/wait 时，任何 bump 都会立刻把它叫醒。
# 用独立的 Condition，避免和 LOCK 的持有顺序打架。
_COND = threading.Condition()
_SEQ = [0]


def wait_change(rev, timeout):
    """等 rev 变化，最多 timeout 秒。返回是否真的变了。"""
    end = time.time() + max(0.5, timeout)
    with _COND:
        seq0 = _SEQ[0]
        if STATE.get("rev") != rev:
            return True
        while time.time() < end:
            if STATE.get("rev") != rev or _SEQ[0] != seq0:
                return True
            _COND.wait(min(0.5, max(0.05, end - time.time())))
        return STATE.get("rev") != rev


def _notify():
    with _COND:
        _SEQ[0] += 1
        _COND.notify_all()


DEFAULT_STATE = {
    "rev": 1,
    "locale": "zh-CN",
    "time_format": "24h",
    "face": "flip",
    "location": {
        "source": "manual", "city": "", "region": "", "country": "", "cc": "",
        "tz_id": "Asia/Shanghai", "tz_abbr": "CST", "utc_offset": 28800,
        "lat": 0.0, "lon": 0.0, "city_code": "",
        "ip": "", "provider": "", "updated": 0,
    },
    "agent": {"state": "idle", "title": "", "detail": "", "slot": "", "elapsed_sec": 0},
    "pages": {"current": "clock",
              "rotation": ["agent", "clock", "calendar", "weather", "todo"],
              "auto_rotate": False, "interval_sec": 20},
    "settings": {"brightness": 60, "volume": 50, "night_mode": False,
                 "idle_timeout_sec": 120, "color_scheme": "us"},
    "weather": {"city": "", "city_code": "", "temp": 0, "text": "",
                "high": 0, "low": 0, "humidity": 0, "aqi": 0, "unit": "C",
                "obs_time": "", "source": "", "updated": 0},
    "todos": [],
    "timers": [],
    "alarms": [],
    "market_symbols": [
        {"id": "NVDA", "name": "NVIDIA", "kind": "equity"},
        {"id": "BTC-USD", "name": "Bitcoin", "kind": "cryptocurrency"},
    ],
    "market_range": "1D",
    "market_rev": 0,
    "market": {"symbols": [], "updated": 0, "range": "1D"},
    "alarm_active": None,
    "device": {"mac": "", "fw": "", "last_seen": 0, "rssi": 0},
    "alert": None,          # 当前最严重的灾害预警（NWS）
    "chime": {"enabled": False, "volume": 60, "preset": "westminster"},   # 整点报时，默认关闭
    "cmd": [],
}


def _merge(base, data):
    out = json.loads(json.dumps(base))
    for k, v in data.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def load():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return _merge(DEFAULT_STATE, json.load(f))
        except Exception as e:
            print("[warn] state.json 读取失败，用默认值:", e)
    return json.loads(json.dumps(DEFAULT_STATE))


STATE = load()


def save():
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(STATE, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_FILE)


def bump(reason=""):
    STATE["rev"] += 1
    save()
    _notify()
    if reason:
        log_event({"type": "admin", "reason": reason})


def log_event(evt):
    evt = dict(evt)
    evt.setdefault("ts", int(time.time()))
    try:
        with open(EVENT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(evt, ensure_ascii=False) + "\n")
    except Exception:
        pass


def now_ts():
    return int(time.time())


def local_struct(ts=None):
    ts = time.time() if ts is None else ts
    return time.gmtime(ts + STATE["location"].get("utc_offset", 0))


def local_stamp(ts=None):
    """本地时间字符串，用于闹钟按天去重。"""
    t = local_struct(ts)
    return "%04d-%02d-%02d" % (t.tm_year, t.tm_mon, t.tm_mday)


def tick_timers():
    now = time.time()
    dirty = False
    for t in STATE["timers"]:
        if t.get("running") and t.get("started_at"):
            left = t.get("remain_sec", 0) - (now - t["started_at"])
            if left <= 0:
                t["remain_sec"] = 0
                t["running"] = False
                t.pop("started_at", None)
                dirty = True
                log_event({"type": "timer_done", "id": t.get("id"), "label": t.get("label")})
            else:
                t["live_remain"] = int(left)
        else:
            t["live_remain"] = t.get("remain_sec", 0)
    if dirty:
        STATE["rev"] += 1
        save()
    return dirty


def check_alarms():
    """每分钟检查一次。命中则置 alarm_active 并下发蜂鸣。"""
    if STATE.get("alarm_active"):
        return False
    t = local_struct()
    hhmm = "%02d:%02d" % (t.tm_hour, t.tm_min)
    weekday = t.tm_wday          # 0 = 周一
    today = local_stamp()
    fired = False
    for a in STATE["alarms"]:
        if not a.get("enabled"):
            continue
        if a.get("time") != hhmm:
            continue
        days = a.get("days") or []
        if days and weekday not in days:
            continue
        if a.get("last_fire") == today:
            continue
        a["last_fire"] = today
        STATE["alarm_active"] = {"label": a.get("label") or "", "time": hhmm, "ts": now_ts()}
        STATE["cmd"].append("BEEP:once")
        log_event({"type": "alarm", "time": hhmm, "label": a.get("label")})
        fired = True
        break
    if fired:
        STATE["rev"] += 1
        save()
    return fired


MK_KEYS = ("id", "ticker", "name", "kind", "exchange", "currency",
           "price", "prev", "chg", "pct", "high", "low",
           "state", "quote_ts", "tz_offset", "stale", "source")


def _thin(arr, limit):
    """按比例抽稀，保留末尾最新点。"""
    if not arr or len(arr) <= limit:
        return arr
    step = len(arr) / float(limit)
    out = [arr[int(i * step)] for i in range(limit)]
    out[-1] = arr[-1]
    return out


def market_payload(rev=None):
    """行情单独下发：只在设备停在行情页时拉，不拖慢页面切换。"""
    mrev = STATE.get("market_rev", 0)
    if rev is not None and str(rev) == str(mrev):
        return {"rev": mrev, "changed": False}

    mk = STATE.get("market") or {}
    syms = []
    for x in mk.get("symbols", []):
        d = {k: x.get(k) for k in MK_KEYS if k in x}
        d["series"] = _thin(x.get("series") or [], 60)
        syms.append(d)
    return {"rev": mrev, "changed": True, "range": STATE.get("market_range", "1D"),
            "updated": mk.get("updated", 0), "symbols": syms}


def bump_market():
    """只推进市场版本号：不写盘、不触发整屏重绘。"""
    STATE["market_rev"] = STATE.get("market_rev", 0) + 1
    _notify()


def snapshot(rev=None, locale_payload=None):
    """设备同步载荷。rev 未变时只回 changed=false，省流量也省重绘。"""
    tick_timers()
    # 有排队命令就必须发整包：否则 rev 相同会被 early-return 掉，命令永远送不出去
    pending = list(STATE.get("cmd") or [])
    if rev is not None and str(rev) == str(STATE["rev"]) and not pending:
        return {"rev": STATE["rev"], "changed": False, "server_time": now_ts()}

    t = local_struct()
    payload = {
        "rev": STATE["rev"],
        "changed": True,
        "server_time": now_ts(),
        "local": {
            "year": t.tm_year, "month": t.tm_mon, "day": t.tm_mday,
            "hour": t.tm_hour, "minute": t.tm_min, "second": t.tm_sec,
            "weekday": t.tm_wday,
            "utc_offset": STATE["location"].get("utc_offset", 0),
            "date": "%04d-%02d-%02d" % (t.tm_year, t.tm_mon, t.tm_mday),
        },
        "locale": STATE["locale"],
        "time_format": STATE.get("time_format", "24h"),
        "face": STATE.get("face", "flip"),
        "location": STATE["location"],
        "agent": STATE["agent"],
        "pages": STATE["pages"],
        "settings": STATE["settings"],
        "weather": STATE["weather"],
        "todos": STATE["todos"],
        "timers": STATE["timers"],
        "market_rev": STATE.get("market_rev", 0),
        "market_range": STATE.get("market_range", "1D"),
        "alarm": STATE.get("alarm_active"),
        "alert": STATE.get("alert"),
        "chime": STATE.get("chime") or {"enabled": False, "volume": 60, "preset": "westminster"},
        "cmd": list(STATE.get("cmd") or []),
    }
    if locale_payload is not None:
        payload["i18n"] = locale_payload

    # 第一天有变化时才带月份网格，减少带宽
    payload["calendar"] = calendar_grid(t)

    # 指令已随本次载荷下发，清空队列（不删 key，避免别处 append 抛 KeyError）
    STATE["cmd"] = []
    return payload


def calendar_grid(t):
    """返回当月网格：先补空位，再填日期，7 列（周一为首）。"""
    import datetime
    first = datetime.date(t.tm_year, t.tm_mon, 1)
    if t.tm_mon == 12:
        nxt = datetime.date(t.tm_year + 1, 1, 1)
    else:
        nxt = datetime.date(t.tm_year, t.tm_mon + 1, 1)
    days = (nxt - first).days
    lead = first.weekday()          # 0 = 周一
    cells = [0] * lead + list(range(1, days + 1))
    while len(cells) % 7:
        cells.append(0)
    rows = [cells[i:i + 7] for i in range(0, len(cells), 7)]
    return {
        "year": t.tm_year, "month": t.tm_mon, "today": t.tm_mday,
        "rows": rows,
    }
