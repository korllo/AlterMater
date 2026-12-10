# -*- coding: utf-8 -*-
"""状态存储、版本号、计时器与闹钟。

所有写操作都要 bump()，rev 变了设备才会重绘——
这是「不刷屏」的关键。
"""

import hashlib
import json
import os
import re
import uuid
import math
from pathlib import Path
from contextvars import ContextVar
from . import firmware_update, market, market_view, page_layout, reminders
import tempfile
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


def _sync_pending(now):
    state = current()
    pending = state.get("cmd", [])[:1]
    if not pending:
        return False
    item = pending[0]
    return (not item["command"].startswith("OTA:") or not firmware_update.deliverable(state, item, now)
            or firmware_update.ready(state["_firmware_update"], now))


def wait_change(rev, timeout):
    """等 rev 变化，最多 timeout 秒。返回是否真的变了。"""
    end = time.time() + max(0.5, timeout)
    with _COND:
        seq0 = _SEQ[0]
        while time.time() < end:
            if current().get("rev") != rev or _SEQ[0] != seq0 or _sync_pending(now_ts()):
                return True
            _COND.wait(min(0.5, max(0.05, end - time.time())))
        return current().get("rev") != rev


def _notify():
    with _COND:
        _SEQ[0] += 1
        _COND.notify_all()


DEFAULT_STATE = {
    "rev": 1,
    "locale": "en-US",
    "time_format": "24h",
    "face": "flip",
    "location": {
        "source": "manual", "city": "", "region": "", "country": "", "cc": "",
        "tz_id": "Asia/Shanghai", "tz_abbr": "CST", "utc_offset": 28800,
        "lat": 0.0, "lon": 0.0, "city_code": "",
        "ip": "", "provider": "", "updated": 0,
    },
    "agent": {"state": "idle", "title": "", "detail": "", "slot": "", "elapsed_sec": 0},
    "pages": {"current": "clock", "display_order": list(page_layout.DEFAULT),
              "rotation": ["agent", "clock", "calendar", "weather", "todo"],
              "auto_rotate": False, "interval_sec": 20},
    "settings": {"brightness": 60, "volume": 50, "night_mode": False,
                 "idle_timeout_sec": 120, "color_scheme": "us"},
    "weather": {"city": "", "city_code": "", "temp": None, "text": "",
                "high": None, "low": None, "humidity": None, "aqi": None, "unit": "C",
                "obs_time": "", "source": "", "updated": 0},
    "todos": [],
    "timers": [],
    "alarms": [],
    "quiet": reminders.DEFAULT_QUIET.copy(),
    "market_symbols": [
        {"id": "NVDA", "name": "NVIDIA", "kind": "equity"},
        {"id": "BTC-USD", "name": "Bitcoin", "kind": "cryptocurrency"},
    ],
    "market_range": "1D",
    "market_settings": dict(market_view.DEFAULT),
    "market_rev": 0,
    "market": {"symbols": [], "updated": 0, "range": "1D"},
    "alarm_active": None,
    "device": {"mac": "", "fw": "", "last_seen": 0, "rssi": 0, "page_layout": False},
    "alert_announced": [],
    "alert_item": None,
    "alert_region": {"mode": "auto"},
    "alert_status": {"state": "pending", "checked": 0},
    "alert": None,          # 当前最严重的灾害预警（NWS）
    "chime": {"enabled": False, "volume": 60, "preset": "westminster", "mode": "voice"},   # 整点报时，默认关闭
    "cmd": [],
}


def _merge(base, data):
    out = json.loads(json.dumps(base))
    for k, v in data.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    saved_location = data.get("location", {})
    if (saved_location.get("source") == "manual" and "utc_offset" in saved_location and
            "tz_id" not in saved_location):
        out["location"]["tz_id"] = ""
    if not isinstance(out["pages"], dict):
        out["pages"] = dict(base["pages"])
    page_layout.restore(out["pages"], data.get("pages"))
    for rows in (out["alarms"], out["timers"]):
        reminders.repair_ids(rows)
    try:
        out["location"]["utc_offset"] = reminders.utc_offset(out["location"]["utc_offset"])
    except ValueError:
        out["location"]["utc_offset"] = 0
    return out


class StateFileError(RuntimeError):
    pass


def _reject_constant(value):
    raise ValueError(f"invalid JSON number: {value}")


def _read_state(path):
    try:
        raw = Path(path).read_bytes()
        data = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        for k, v in data.items():
            expected = DEFAULT_STATE.get(k)
            if isinstance(expected, (dict, list)) and not isinstance(v, type(expected)):
                raise ValueError(f"invalid field {k}")
        return _merge(DEFAULT_STATE, data), hashlib.sha256(raw).digest()
    except FileNotFoundError:
        return json.loads(json.dumps(DEFAULT_STATE)), None
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        raise StateFileError(f"无法读取状态文件 {path}，请恢复有效文件后重试") from exc


def load(path=None):
    return _read_state(path or STATE_FILE)[0]


_disk_versions = {}


# A request holds its selected device across slow network calls without holding LOCK.
_selected = ContextVar("device_mac", default="")
_states = {}
_primary = ""
STATE = None


def normalize_mac(mac):
    mac = str(mac or "").strip().upper().replace("-", ":")
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", mac):
        raise ValueError("无效的设备 MAC")
    return mac


def _path(mac):
    if not mac or mac == _primary:
        return Path(STATE_FILE)
    return Path(STATE_FILE).parent / "device-states" / (mac.replace(":", "") + ".json")


def configure(directory=None):
    global STATE_FILE, EVENT_LOG, STATE, _primary
    with LOCK:
        root = Path(directory or BASE_DIR)
        root.mkdir(parents=True, exist_ok=True)
        main_path = root / "state.json"
        state, stamp = _read_state(main_path)
        versions = {main_path.absolute(): stamp}
        raw = state["device"].get("mac")
        primary = normalize_mac(raw) if raw else ""
        states = {primary: state} if primary else {}
        for p in (root / "device-states").glob("*.json"):
            if re.fullmatch(r"[0-9A-F]{12}", p.stem):
                mac = ":".join(p.stem[i:i+2] for i in range(0, 12, 2))
                if mac != primary:
                    states[mac], versions[p.absolute()] = _read_state(p)
        # Change the live configuration only after every file has validated.
        STATE_FILE, EVENT_LOG = str(main_path), str(root / "events.log")
        STATE, _primary = state, primary
        _states.clear()
        _states.update(states)
        _disk_versions.clear()
        _disk_versions.update(versions)
        _selected.set("")
        # Legacy string commands could already have run; keep a record instead
        # of reissuing an unconfirmed reboot or update after migration.
        for mac, state in [("", STATE), *[(k,v) for k,v in _states.items() if v is not STATE]]:
            old = [c for c in state.get("cmd", []) if isinstance(c, str)]
            if old:
                state.setdefault("legacy_unconfirmed", []).extend(old)
                state["cmd"] = [c for c in state["cmd"] if isinstance(c, dict)]
                _selected.set(mac)
                save()
        _selected.set("")


def select_device(mac=None):
    global _primary
    if not mac:
        _selected.set("")
        return
    mac = normalize_mac(mac)
    with LOCK:
        if mac not in _states:
            primary_before = _primary
            if not _primary:
                _primary = mac
                state = STATE
            else:
                state = json.loads(json.dumps(DEFAULT_STATE))
            previous_mac = state["device"]["mac"]
            state["device"]["mac"] = mac
            _states[mac] = state
            token = _selected.set(mac)
            try:
                save()
            except Exception:
                _selected.reset(token)
                del _states[mac]
                state["device"]["mac"] = previous_mac
                _primary = primary_before
                raise
        _selected.set(mac)


def current():
    return _states.get(_selected.get(), STATE)


def for_device(mac):
    return _states[mac]


def device_ids():
    with LOCK:
        return list(_states)


def online_device_ids(max_age=120, now=None):
    now = time.time() if now is None else now
    with LOCK:
        return [mac for mac, state in _states.items()
                if state["device"].get("last_seen") and
                0 <= now - state["device"]["last_seen"] <= max_age]


def _ensure_unmodified(path):
    try:
        stamp = hashlib.sha256(path.read_bytes()).digest()
    except FileNotFoundError:
        stamp = None
    if stamp != _disk_versions.get(path):
        raise StateFileError(f"状态文件 {path} 已在服务外更改，停止写入直到重新加载")


def save():
    with LOCK:
        path = _path(_selected.get()).absolute()
        path.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(current(), ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent,
                                             prefix=path.name + ".", suffix=".tmp", delete=False) as f:
                tmp = Path(f.name)
                f.write(encoded)
                f.flush()
                os.fsync(f.fileno())
            _ensure_unmodified(path)
            os.replace(tmp, path)
            _disk_versions[path] = hashlib.sha256(encoded).digest()
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


def enqueue(command, *, expires=0, alert_id=None, preview=False, reminder=None):
    item = {"id": str(uuid.uuid4()), "command": command}
    if reminder:
        item["reminder"] = reminder
    if expires:
        item["expires"] = expires
    if alert_id:
        item["alert_id"] = alert_id
        alert = current().get("alert_item")
        if alert and alert.get("id") == alert_id:
            item["cmd_alert"] = {key: alert.get(key, "") for key in ("event", "severity", "area", "ends")}
            item["cmd_alert"]["preview"] = preview
    current()["cmd"].append(item)
    return item["id"]


def set_pages(patch):
    state = current()
    before = state["pages"]
    after = page_layout.updated(before, patch)
    explicit = "current" in patch
    if before == after and not explicit:
        return False
    state["pages"] = after
    if explicit or before["current"] != after["current"]:
        # A newer navigation request supersedes any pending one, including one
        # that has been offered but still awaits its acknowledgement.
        state["cmd"][:] = [q for q in state["cmd"] if not q["command"].startswith("PAGE:")]
        enqueue("PAGE:" + after["current"])
    if explicit or before["display_order"] != after["display_order"]:
        state["_page_revision"] = state["rev"] + 1
    return True


def negotiate_page_layout(capable):
    device = current()["device"]
    if bool(device.get("page_layout")) == capable:
        return False
    device["page_layout"] = capable
    bump("pages:capability")
    return True


def cancel_reminders(kind, ident=None):
    def keep(item):
        reminder = item.get("reminder", {})
        return reminder.get("kind") != kind or (ident is not None and reminder.get("id") != ident)
    current()["cmd"][:] = [item for item in current()["cmd"] if keep(item)]


def set_device_name(name):
    if current()["device"].get("name") != name:
        current()["device"]["name"] = name
        bump("device:name")


def bump(reason=""):
    current()["rev"] += 1
    save()
    _notify()
    if reason:
        log_event({"type": "admin", "reason": reason})


def log_event(evt):
    evt = dict(evt)
    evt.setdefault("ts", int(time.time()))
    if _selected.get():
        evt.setdefault("mac", _selected.get())
    try:
        with open(EVENT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(evt, ensure_ascii=False) + "\n")
    except Exception:
        pass


def now_ts():
    return int(time.time())


def local_struct(ts=None):
    ts = time.time() if ts is None else ts
    return time.gmtime(ts + current()["location"].get("utc_offset", 0))


def local_stamp(ts=None):
    """本地时间字符串，用于闹钟按天去重。"""
    t = local_struct(ts)
    return "%04d-%02d-%02d" % (t.tm_year, t.tm_mon, t.tm_mday)


def tick_timers():
    now = time.time()
    dirty = False
    for t in current()["timers"]:
        if t.get("running") and t.get("started_at") is not None:
            deadline = reminders.deadline(t)
            left = deadline - now
            if left <= 0:
                t["remain_sec"] = t["live_remain"] = 0
                t["running"] = False
                t.pop("started_at", None)
                if current()["device"].get("local_reminders"):
                    t["completed_deadline"] = deadline
                elif (current()["device"].get("speech") and now - deadline < reminders.GRACE_SECONDS
                      and not reminders.muted(current(), deadline)):
                    enqueue("TIMER:done", expires=deadline + reminders.GRACE_SECONDS,
                            reminder={"kind": "timer", "id": t.get("id"), "due": deadline})
                dirty = True
                log_event({"type": "timer_done", "id": t.get("id"), "label": t.get("label")})
            else:
                t["live_remain"] = math.ceil(left)
        else:
            t["live_remain"] = t.get("remain_sec", 0)
    if dirty:
        current()["rev"] += 1
        save()
    return dirty


def check_alarms():
    """Settle each daily occurrence once within the shared 120-second grace period."""
    now = now_ts()
    fired = False
    # Include the preceding minute(s), even across midnight or a weekday change.
    offset = current()["location"]["utc_offset"]
    minute = now - (now + offset) % 60
    for due in reversed(range(minute, now - reminders.GRACE_SECONDS, -60)):
        t = local_struct(due)
        hhmm = "%02d:%02d" % (t.tm_hour, t.tm_min)
        date = local_stamp(due)
        for a in current()["alarms"]:
            if not a.get("enabled") or a.get("time") != hhmm or a.get("last_fire") == date:
                continue
            if a.get("days") and t.tm_wday not in a["days"]:
                continue
            a["last_fire"] = date
            if not current()["device"].get("local_reminders"):
                a["legacy_fired_date"] = date
                current()["alarm_active"] = {"label": a.get("label") or "", "time": hhmm, "ts": due}
                if not reminders.muted(current(), due):
                    enqueue("BEEP:once", expires=due + reminders.GRACE_SECONDS,
                            reminder={"kind": "alarm", "id": a.get("id"), "date": date})
            log_event({"type": "alarm", "time": hhmm, "label": a.get("label")})
            fired = True
    if fired:
        current()["rev"] += 1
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


def market_preferences():
    state = current()
    settings = state["market_settings"]
    watchlist = market.normalize_watchlist(state["market_symbols"])
    quotes = market_view.snapshot(state, watchlist)
    return {"ok": True, "settings": settings, "watchlist": watchlist,
            "range": state["market_range"], "market": quotes,
            "clock_active": market_view.clock_active(settings, watchlist, quotes, now_ts())}


def market_payload(rev=None, *, v2=False):
    """行情单独下发：只在设备停在行情页时拉，不拖慢页面切换。"""
    mrev = current().get("market_rev", 0)
    prefs = market_preferences()
    settings = prefs["settings"]
    display = ({"chart": settings["chart"], "layout": settings["layout"],
                "clock_active": prefs["clock_active"]} if v2 else {})
    if rev is not None and str(rev) == str(mrev):
        return {"rev": mrev, "changed": False, **display}

    mk = prefs["market"]
    syms = []
    for x in mk.get("symbols", []):
        if x.get("price") is None and not v2:
            continue
        d = {k: x.get(k) for k in MK_KEYS if k in x}
        d["series"] = _thin(x.get("series") or [], 60)
        if v2:
            d["quality"] = x.get("quality") or "unknown"
            if settings["chart"] == "candles" and not syms:
                d["candles"] = market_view.screen_candles(x.get("candles"))
        syms.append(d)
        if v2 and (settings["layout"] == "detail" or len(syms) >= 3):
            break
    return {"rev": mrev, "changed": True, "range": prefs["range"],
            "updated": mk.get("updated", 0), "symbols": syms, **display}


def bump_market():
    """只推进市场版本号：不写盘、不触发整屏重绘。"""
    current()["market_rev"] = current().get("market_rev", 0) + 1
    _notify()


def negotiate_reminders(capable):
    state = current()
    device = state["device"]
    local = capable and reminders.fits_device(state)
    if bool(device.get("local_reminders")) == local and bool(device.get("reminders")) == capable:
        return False
    if device.get("local_reminders") and not local:
        # The old owner could already have fired while disconnected.
        tick_timers()
        check_alarms()
        for timer in state["timers"]:
            timer.pop("completed_deadline", None)
    if local:
        state["alarm_active"] = None
        for alarm in state["alarms"]:
            if alarm.get("last_fire") and "legacy_fired_date" not in alarm and not device.get("reminders"):
                alarm["legacy_fired_date"] = alarm["last_fire"]
        # A scheduled command never offered to the old firmware is still due.
        # Once offered, an absent acknowledgement cannot prove it did not play.
        for queued in state["cmd"]:
            receipt = queued.get("reminder")
            if not receipt or queued.get("offered") or queued.get("expires", 0) <= now_ts():
                continue
            if receipt["kind"] == "alarm":
                for alarm in state["alarms"]:
                    if alarm.get("id") == receipt["id"] and alarm.get("legacy_fired_date") == receipt["date"]:
                        alarm.pop("legacy_fired_date", None)
            elif receipt["kind"] == "timer":
                for timer in state["timers"]:
                    if timer.get("id") == receipt["id"] and not timer.get("running") and timer.get("remain_sec") == 0:
                        timer["completed_deadline"] = receipt["due"]
    device.update(reminders=capable, local_reminders=local)
    bump("reminders:local" if local else "reminders:server")
    return True


def deliverable(item, now):
    state = current()
    device = state["device"]
    cmd = item["command"]
    if item.get("expires") and item["expires"] <= now:
        return False
    if not device.get("speech") and cmd.startswith(("VOICE:", "VOICE16:", "ALERT:", "TIMER:")):
        return False
    if not device.get("voice16") and cmd.startswith("VOICE16:"):
        return False
    if cmd.startswith("OTA:"):
        return firmware_update.deliverable(state, item, now)
    if cmd.startswith("PAGE:"):
        return cmd[5:] == state["pages"]["current"] and cmd[5:] in state["pages"]["display_order"]
    if cmd in ("BEEP:once", "TIMER:done"):
        return not device.get("local_reminders") and not reminders.muted(state, now)
    if item.get("alert_id"):
        metadata = item.get("cmd_alert") or {}
        return not reminders.muted(state, now, metadata.get("severity", ""),
                                   bool(metadata.get("preview", item.get("preview", False))))
    return True


def snapshot(rev=None, locale_payload=None, *, acknowledged=False, ack="", reported_firmware=None, force_full=False):
    """设备同步载荷。rev 未变时只回 changed=false，省流量也省重绘。"""
    tick_timers()
    # 有排队命令就必须发整包：否则 rev 相同会被 early-return 掉，命令永远送不出去
    queue = current()["cmd"]
    now = now_ts()
    quiet = reminders.quiet_now(current(), now)
    if current().get("_quiet_active", False) != quiet:
        current()["_quiet_active"] = quiet
        bump("quiet:transition")
    if acknowledged and ack and firmware_update.acknowledge(current(), ack, now):
        save()
    new_queue = [q for q in queue if deliverable(q, now)]
    if acknowledged and new_queue and ack == new_queue[0]["id"]:
        new_queue.pop(0)
    if len(new_queue) != len(queue):
        queue[:] = new_queue
        save()
    # Legacy clients cannot acknowledge delivery. Send one command per poll.
    pending = queue[:1]
    applied_revision = rev is not None and str(rev) == str(current()["rev"])
    compact_ota = False
    if pending and pending[0]["command"].startswith("OTA:"):
        attempt = current()["_firmware_update"]
        wrong_source = (reported_firmware is not None and
                        firmware_update.version(reported_firmware) != firmware_update.version(attempt["source"]))
        legacy = firmware_update.version(reported_firmware) == (0, 4, 1)
        # 0.4.1 must apply its full startup/config snapshot before accepting OTA.
        # Absent revisions are retained for older callers that never negotiated one.
        if wrong_source or not acknowledged or not firmware_update.ready(attempt, now) or (
                legacy and rev is not None and not applied_revision):
            pending = []
        else:
            # An applied revision already includes the dictionary on every supported firmware.
            compact_ota = applied_revision and not force_full
    if applied_revision and not force_full and not pending:
        return {"rev": current()["rev"], "changed": False, "server_time": now_ts()}

    state = current()
    local_reminders = bool(state["device"].get("local_reminders"))
    chime = dict(state["chime"])
    if quiet and not state["device"].get("reminders"):
        chime["enabled"] = False
    next_reminder = reminders.next_item(state, now)
    if next_reminder:
        next_reminder["label"] = reminders.screen_label(next_reminder["label"])
    t = local_struct()
    payload = {
        "rev": current()["rev"],
        "changed": True,
        "server_time": now_ts(),
        "local": {
            "year": t.tm_year, "month": t.tm_mon, "day": t.tm_mday,
            "hour": t.tm_hour, "minute": t.tm_min, "second": t.tm_sec,
            "weekday": t.tm_wday,
            "utc_offset": current()["location"].get("utc_offset", 0),
            "date": "%04d-%02d-%02d" % (t.tm_year, t.tm_mon, t.tm_mday),
        },
        "locale": current()["locale"],
        "time_format": current().get("time_format", "24h"),
        "device_name": state["device"].get("name", ""),
        "face": current().get("face", "flip"),
        "location": current()["location"],
        "agent": current()["agent"],
        "pages": current()["pages"],
        "settings": current()["settings"],
        "weather": current()["weather"],
        "todos": current()["todos"],
        "timers": reminders.timer_rows(state, now),
        "local_reminders": local_reminders,
        "alarms": reminders.alarm_rows(state),
        "quiet": state["quiet"],
        "next_reminder": next_reminder,
        "market_rev": current().get("market_rev", 0),
        "market_range": current().get("market_range", "1D"),
        "alarm": None if local_reminders else current().get("alarm_active"),
        "alert": current().get("alert"),
        "chime": chime,
        "cmd": [item["command"] for item in pending],
    }
    if pending and pending[0].get("cmd_alert"):
        payload["cmd_alert"] = dict(pending[0]["cmd_alert"])
    if locale_payload is not None and not compact_ota:
        payload["i18n"] = locale_payload

    # 第一天有变化时才带月份网格，减少带宽
    payload["calendar"] = calendar_grid(t)

    # 指令已随本次载荷下发，清空队列（不删 key，避免别处 append 抛 KeyError）
    if pending:
        if acknowledged:
            payload["cmd_id"] = pending[0]["id"]
            if pending[0]["command"].startswith("OTA:"):
                firmware_update.offer(state, now)
                save()
            if pending[0].get("reminder") and not pending[0].get("offered"):
                pending[0]["offered"] = True
                save()
        else:
            queue.pop(0)
            save()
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


# Startup selects the runtime directory before requests or workers can write.
STATE, _disk_versions[Path(STATE_FILE).absolute()] = _read_state(STATE_FILE)
