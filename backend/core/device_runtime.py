"""Isolated device runtime; not wired to the production server or app_db.

Account IDs must come from a trusted, authenticated control-plane context.
Provisioning must follow verified device ownership, never a MAC-only request.
"""
import datetime as _dt
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path

from . import i18n

MAX_STATE_BYTES = 3072
MAX_MARKET_BYTES = 3072
MAX_SYNC_BASE_BYTES = 3584
MAX_RESPONSE_BYTES = 4096  # Wire limit, not proof of ArduinoJson heap capacity.
MAX_JSON_DEPTH = 8

DEFAULT_STATE = {
    "locale": "zh-CN",
    "time_format": "24h",
    "face": "flip",
    "location": {
        "source": "manual", "city": "", "region": "", "country": "", "cc": "",
        "tz_id": "Asia/Shanghai", "tz_abbr": "CST", "utc_offset": 28800,
        "lat": 0.0, "lon": 0.0, "city_code": "", "ip": "", "provider": "", "updated": 0,
    },
    "agent": {"state": "idle", "title": "", "detail": "", "slot": "", "elapsed_sec": 0},
    "pages": {"current": "clock", "rotation": ["agent", "clock", "calendar", "weather", "todo"],
              "auto_rotate": False, "interval_sec": 20},
    "settings": {"brightness": 60, "volume": 50, "night_mode": False,
                 "idle_timeout_sec": 120, "color_scheme": "us"},
    "weather": {"city": "", "city_code": "", "temp": 0, "text": "", "high": 0, "low": 0,
                "humidity": 0, "aqi": 0, "unit": "C", "obs_time": "", "source": "", "updated": 0},
    "todos": [],
    "timers": [],
    "alarms": [],
    "alarm": None,
    "alert": None,
    "chime": {"enabled": False, "volume": 60},
    "market_range": "1D",
}
DEFAULT_MARKET = {"range": "1D", "updated": 0, "ok": 0, "failed": 0, "symbols": []}
STATE_FIELDS = frozenset(DEFAULT_STATE)
MARKET_FIELDS = frozenset(DEFAULT_MARKET)
PAGE_IDS = frozenset({"agent", "clock", "calendar", "weather", "market", "todo", "timer"})
FACE_IDS = frozenset({"flip", "analog", "rings", "minimal", "modular", "pixel"})
RANGE_IDS = frozenset({"1D", "5D", "1M", "6M", "1Y"})
SYMBOL_FIELDS = frozenset({
    "id", "ticker", "name", "kind", "exchange", "currency", "tz", "tz_offset",
    "price", "prev", "chg", "pct", "high", "low", "volume", "quote_ts", "state",
    "range", "series", "stale", "source", "updated",
})


def _deep_merge(base, patch):
    out = json.loads(json.dumps(base, ensure_ascii=False, allow_nan=False))
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


class AccessDenied(PermissionError):
    """Unknown device, wrong owner, or invalid/revoked device credential."""


class PayloadTooLarge(ValueError):
    """A bounded response cannot be encoded; pending commands are retained."""


class WaitCancelled(RuntimeError):
    """The isolated HTTP server is stopping."""


class DeviceRuntime:
    STATE_FIELDS = STATE_FIELDS
    MARKET_FIELDS = MARKET_FIELDS

    def __init__(self, path):
        # The candidate uses a dedicated POSIX directory; never silently repair
        # existing unsafe files or resolve through a symlink.
        self.path = os.path.abspath(os.fspath(path))
        self._prepare_storage()
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise PermissionError("SQLite WAL mode is required")
            conn.execute("PRAGMA synchronous=FULL")
            conn.commit()
        finally:
            conn.close()
        self._check_secure_files()
        with self._tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS device_runtime (
                device_id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL,
                token_digest TEXT, rev INTEGER NOT NULL DEFAULT 1,
                market_rev INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL DEFAULT '{}', market TEXT NOT NULL DEFAULT '{}',
                commands TEXT NOT NULL DEFAULT '[]', telemetry TEXT NOT NULL DEFAULT '{}'
            )""")
            # Keep the original string-list queue readable by older candidates.
            # A stale owner action must never select a later hold by a reused ID.
            db.execute("""CREATE TABLE IF NOT EXISTS held_commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER NOT NULL REFERENCES device_runtime(device_id) ON DELETE CASCADE,
                command TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS held_by_device ON held_commands(device_id)")
            # Upgrade earlier isolated candidate rows by adding only validated
            # defaults. Invalid persisted content fails closed for manual recovery.
            rows = db.execute("SELECT device_id,state,market FROM device_runtime").fetchall()
            for row in rows:
                old_state = json.loads(row["state"])
                old_market = json.loads(row["market"])
                state = _deep_merge(DEFAULT_STATE, old_state)
                market = self._normalize_market(_deep_merge(DEFAULT_MARKET, old_market))
                self._validate_state(state)
                self._validate_market(market)
                state_changed = self._json(state) != self._json(old_state)
                market_changed = self._json(market) != self._json(old_market)
                if state_changed:
                    self._check_sync_reserve(state)
                if state_changed or market_changed:
                    db.execute(
                        "UPDATE device_runtime SET state=?,rev=rev+?,market=?,market_rev=market_rev+? WHERE device_id=?",
                        (self._json(state), int(state_changed), self._json(market),
                         int(market_changed), row["device_id"]),
                    )

    @staticmethod
    def _check_no_symlink_components(path):
        absolute = Path(os.path.abspath(os.fspath(path)))
        current = Path(absolute.anchor)
        for part in absolute.parts[1:]:
            current = current / part
            try:
                st = os.lstat(current)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(st.st_mode):
                raise PermissionError("symlink path component is not allowed: %s" % current)

    @staticmethod
    def _check_private_directory(path):
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise PermissionError("runtime parent must be a real directory")
        if st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
            raise PermissionError("runtime directory must be owned by this user with mode 0700")

    @staticmethod
    def _check_private_file(path, *, allow_missing=False):
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            if allow_missing:
                return False
            raise PermissionError("required runtime file is missing: %s" % path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise PermissionError("runtime file must be a regular non-symlink file: %s" % path)
        if st.st_uid != os.geteuid():
            raise PermissionError("runtime file has the wrong owner: %s" % path)
        if stat.S_IMODE(st.st_mode) != 0o600:
            raise PermissionError("runtime file must have mode 0600: %s" % path)
        if st.st_nlink != 1:
            raise PermissionError("hard-linked runtime files are not allowed: %s" % path)
        return True

    def _prepare_storage(self):
        if os.name != "posix" or not hasattr(os, "geteuid") or not hasattr(os, "O_NOFOLLOW"):
            raise PermissionError("secure candidate storage requires POSIX ownership and O_NOFOLLOW")
        parent = Path(self.path).parent
        self._check_no_symlink_components(parent)
        self._check_private_directory(parent)
        self._check_secure_files(allow_missing_db=True)
        if not self._check_private_file(self.path, allow_missing=True):
            flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW
            fd = os.open(self.path, flags, 0o600)
            try:
                os.fchmod(fd, 0o600)
            finally:
                os.close(fd)
        self._check_secure_files()

    def _check_secure_files(self, *, allow_missing_db=False):
        self._check_no_symlink_components(Path(self.path).parent)
        self._check_private_directory(Path(self.path).parent)
        self._check_private_file(self.path, allow_missing=allow_missing_db)
        for suffix in ("-wal", "-shm", "-journal"):
            self._check_private_file(self.path + suffix, allow_missing=True)

    @contextmanager
    def _tx(self):
        self._check_secure_files()
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            self._check_secure_files()
            yield db
            db.commit()
            self._check_secure_files()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _id(value):
        if type(value) is not int or not 0 < value <= 2**63 - 1:
            raise AccessDenied("invalid identity")
        return value

    @staticmethod
    def _digest(token):
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _json(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)

    @classmethod
    def _guard_json(cls, value, depth=0):
        if depth > MAX_JSON_DEPTH:
            raise ValueError("JSON nesting is too deep")
        if value is None or type(value) is bool:
            return
        if type(value) is int:
            if abs(value) > 2**63 - 1:
                raise ValueError("integer is outside signed 64-bit range")
            return
        if type(value) is float:
            if not math.isfinite(value):
                raise ValueError("non-finite JSON number")
            return
        if isinstance(value, str):
            if len(value) > 512:
                raise ValueError("JSON string is too long")
            return
        if isinstance(value, list):
            if len(value) > 64:
                raise ValueError("JSON array is too long")
            for item in value:
                cls._guard_json(item, depth + 1)
            return
        if isinstance(value, dict):
            if len(value) > 64:
                raise ValueError("JSON object has too many fields")
            for key, item in value.items():
                if not isinstance(key, str) or not key or len(key) > 64:
                    raise ValueError("invalid JSON object key")
                cls._guard_json(item, depth + 1)
            return
        raise ValueError("unsupported JSON value type")

    @staticmethod
    def _object(value, allowed, required, label):
        if not isinstance(value, dict) or not set(value) <= set(allowed) or not set(required) <= set(value):
            raise ValueError("invalid %s object" % label)

    @staticmethod
    def _text(value, limit, label, *, empty=True):
        if not isinstance(value, str) or len(value) > limit or (not empty and not value):
            raise ValueError("invalid %s" % label)

    @staticmethod
    def _enum(value, choices, label):
        # A JSON array/object is valid JSON but cannot be looked up in a set.
        # Validate the scalar type before membership to keep schema failures
        # within the documented ValueError boundary.
        if not isinstance(value, str) or value not in choices:
            raise ValueError("invalid %s" % label)

    @staticmethod
    def _integer(value, low, high, label):
        if type(value) is not int or not low <= value <= high:
            raise ValueError("invalid %s" % label)

    @staticmethod
    def _number(value, low, high, label):
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError("invalid %s" % label)

    @classmethod
    def _validate_state(cls, state):
        cls._guard_json(state)
        cls._object(state, STATE_FIELDS, STATE_FIELDS, "device state")
        cls._enum(state["locale"], i18n.LOCALES, "locale")
        cls._enum(state["time_format"], ("12h", "24h"), "time format")
        cls._enum(state["face"], FACE_IDS, "face")
        cls._enum(state["market_range"], RANGE_IDS, "market range")

        loc = state["location"]
        loc_keys = {"source", "city", "region", "country", "cc", "tz_id", "tz_abbr",
                    "utc_offset", "lat", "lon", "city_code", "ip", "provider", "updated"}
        cls._object(loc, loc_keys, loc_keys, "location")
        cls._enum(loc["source"], ("manual", "ip"), "location source")
        for key, limit in (("city", 64), ("region", 64), ("country", 64), ("cc", 4),
                           ("tz_id", 64), ("tz_abbr", 12), ("city_code", 16),
                           ("ip", 64), ("provider", 32)):
            cls._text(loc[key], limit, "location."+key)
        cls._integer(loc["utc_offset"], -43200, 50400, "UTC offset")
        cls._number(loc["lat"], -90, 90, "latitude")
        cls._number(loc["lon"], -180, 180, "longitude")
        cls._integer(loc["updated"], 0, 2**63 - 1, "location updated")

        agent = state["agent"]
        cls._object(agent, {"state", "title", "detail", "slot", "elapsed_sec"},
                    {"state", "title", "detail", "slot", "elapsed_sec"}, "agent")
        cls._enum(agent["state"], {"idle", "thinking", "writing", "running", "done", "error", "confirm", "off"},
                  "agent state")
        for key, limit in (("title", 120), ("detail", 240), ("slot", 64)):
            cls._text(agent[key], limit, "agent."+key)
        cls._integer(agent["elapsed_sec"], 0, 86400, "agent elapsed_sec")

        pages = state["pages"]
        cls._object(pages, {"current", "rotation", "auto_rotate", "interval_sec"},
                    {"current", "rotation", "auto_rotate", "interval_sec"}, "pages")
        cls._enum(pages["current"], PAGE_IDS, "current page")
        if type(pages["auto_rotate"]) is not bool:
            raise ValueError("invalid page selection")
        if not isinstance(pages["rotation"], list) or len(pages["rotation"]) > 7:
            raise ValueError("invalid page rotation")
        for page in pages["rotation"]:
            cls._enum(page, PAGE_IDS, "rotation page")
        cls._integer(pages["interval_sec"], 5, 3600, "page rotation interval")

        settings = state["settings"]
        cls._object(settings, {"brightness", "volume", "night_mode", "idle_timeout_sec", "color_scheme"},
                    {"brightness", "volume", "night_mode", "idle_timeout_sec", "color_scheme"}, "settings")
        cls._integer(settings["brightness"], 0, 100, "brightness")
        cls._integer(settings["volume"], 0, 100, "volume")
        if type(settings["night_mode"]) is not bool:
            raise ValueError("invalid settings flags")
        cls._enum(settings["color_scheme"], ("us", "cn"), "color scheme")
        cls._integer(settings["idle_timeout_sec"], 0, 86400, "idle timeout")

        weather = state["weather"]
        weather_keys = {"city", "city_code", "temp", "text", "high", "low", "humidity", "aqi",
                        "unit", "obs_time", "source", "updated"}
        cls._object(weather, weather_keys, weather_keys, "weather")
        for key, limit in (("city", 64), ("city_code", 16), ("text", 64),
                           ("obs_time", 24), ("source", 32)):
            cls._text(weather[key], limit, "weather."+key)
        for key in ("temp", "high", "low"):
            cls._integer(weather[key], -90, 130, "weather."+key)
        cls._integer(weather["humidity"], 0, 100, "humidity")
        cls._integer(weather["aqi"], 0, 1000, "AQI")
        cls._enum(weather["unit"], ("C", "F"), "weather unit")
        cls._integer(weather["updated"], 0, 2**63 - 1, "weather updated")

        todos = state["todos"]
        if not isinstance(todos, list) or len(todos) > 4:
            raise ValueError("at most four todo items are supported by the firmware")
        for item in todos:
            cls._object(item, {"id", "text", "done"}, {"text", "done"}, "todo")
            if "id" in item:
                cls._integer(item["id"], 1, 2**31 - 1, "todo id")
            cls._text(item["text"], 80, "todo text", empty=False)
            if type(item["done"]) is not bool:
                raise ValueError("invalid todo done flag")

        timers = state["timers"]
        if not isinstance(timers, list) or len(timers) > 4:
            raise ValueError("at most four timers are supported")
        for item in timers:
            cls._object(item, {"id", "label", "total_sec", "remain_sec", "running", "started_at", "live_remain"},
                        {"id", "label", "total_sec", "remain_sec", "running"}, "timer")
            cls._integer(item["id"], 1, 2**31 - 1, "timer id")
            cls._text(item["label"], 32, "timer label")
            cls._integer(item["total_sec"], 1, 86400, "timer total")
            cls._integer(item["remain_sec"], 0, 86400, "timer remaining")
            if type(item["running"]) is not bool:
                raise ValueError("invalid timer running flag")
            if "started_at" in item:
                cls._number(item["started_at"], 0, 2**63 - 1, "timer started_at")
            if "live_remain" in item:
                cls._integer(item["live_remain"], 0, 86400, "timer live remaining")

        alarms = state["alarms"]
        if not isinstance(alarms, list) or len(alarms) > 16:
            raise ValueError("at most sixteen alarms are supported")
        for item in alarms:
            cls._object(item, {"id", "time", "days", "enabled", "label", "last_fire"},
                        {"id", "time", "days", "enabled", "label"}, "alarm schedule")
            cls._integer(item["id"], 1, 2**31 - 1, "alarm id")
            if not isinstance(item["time"], str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", item["time"]):
                raise ValueError("invalid alarm time")
            if not isinstance(item["days"], list) or len(item["days"]) > 7:
                raise ValueError("invalid alarm days")
            for day in item["days"]:
                cls._integer(day, 0, 6, "alarm weekday")
            if len(set(item["days"])) != len(item["days"]) or type(item["enabled"]) is not bool:
                raise ValueError("invalid alarm schedule flags")
            cls._text(item["label"], 48, "alarm label")
            if "last_fire" in item:
                cls._text(item["last_fire"], 10, "alarm last_fire")

        alarm = state["alarm"]
        if alarm is not None:
            cls._object(alarm, {"label", "time", "ts"}, {"label", "time", "ts"}, "active alarm")
            cls._text(alarm["label"], 48, "active alarm label")
            if not isinstance(alarm["time"], str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", alarm["time"]):
                raise ValueError("invalid active alarm time")
            cls._integer(alarm["ts"], 0, 2**63 - 1, "active alarm timestamp")

        alert = state["alert"]
        if alert is not None:
            cls._object(alert, {"event", "severity", "headline", "ends", "count"},
                        {"event", "severity", "headline", "ends", "count"}, "alert")
            cls._text(alert["event"], 28, "alert event")
            cls._enum(alert["severity"], ("Extreme", "Severe", "Moderate", "Minor", "Unknown"),
                      "alert severity")
            cls._text(alert["headline"], 90, "alert headline")
            cls._text(alert["ends"], 19, "alert end")
            cls._integer(alert["count"], 0, 12, "alert count")

        chime = state["chime"]
        cls._object(chime, {"enabled", "volume"}, {"enabled", "volume"}, "chime")
        if type(chime["enabled"]) is not bool:
            raise ValueError("invalid chime enabled flag")
        cls._integer(chime["volume"], 0, 100, "chime volume")

        encoded = cls._json(state).encode("utf-8")
        if len(encoded) > MAX_STATE_BYTES:
            raise ValueError("device state exceeds serialized byte limit")

    @classmethod
    def _check_sync_reserve(cls, state):
        # Time fields and the calendar vary in size. Apply the reserve only
        # to writes. Sync checks the actual response against its wire limit.
        probe = cls._legacy_payload(state, 1, 0, [], int(time.time()), True)
        if len(cls._json(probe).encode("utf-8")) > MAX_SYNC_BASE_BYTES:
            raise ValueError("device state leaves insufficient room for legacy sync payload")

    @classmethod
    def _normalize_market(cls, market):
        cls._object(market, MARKET_FIELDS, MARKET_FIELDS, "market")
        out = _deep_merge(DEFAULT_MARKET, market)
        if not isinstance(out["symbols"], list) or len(out["symbols"]) > 3:
            raise ValueError("at most three market symbols are supported by the firmware")
        normalized = []
        for item in out["symbols"]:
            cls._object(item, SYMBOL_FIELDS, {"id"}, "market symbol")
            sid = item["id"]
            cls._text(sid, 64, "market symbol id", empty=False)
            symbol = {
                "id": sid, "ticker": sid, "name": sid, "kind": "equity",
                "exchange": "", "currency": "USD", "tz": "", "tz_offset": 0,
                "price": 0.0, "prev": 0.0, "chg": 0.0, "pct": 0.0, "high": 0.0,
                "low": 0.0, "volume": 0.0, "quote_ts": 0, "state": "CLOSED",
                "range": out["range"], "series": [], "stale": False,
                "source": "unknown", "updated": out["updated"],
            }
            symbol.update(item)
            normalized.append(symbol)
        out["symbols"] = normalized
        return out

    @classmethod
    def _validate_market(cls, market):
        cls._guard_json(market)
        cls._object(market, MARKET_FIELDS, MARKET_FIELDS, "market")
        cls._enum(market["range"], RANGE_IDS, "market range")
        cls._integer(market["updated"], 0, 2**63 - 1, "market updated")
        cls._integer(market["ok"], 0, 5, "market ok count")
        cls._integer(market["failed"], 0, 5, "market failed count")
        if not isinstance(market["symbols"], list) or len(market["symbols"]) > 3:
            raise ValueError("too many market symbols")
        for item in market["symbols"]:
            cls._object(item, SYMBOL_FIELDS, SYMBOL_FIELDS, "market symbol")
            for key, limit in (("id", 64), ("ticker", 32), ("name", 64), ("kind", 24),
                               ("exchange", 48), ("currency", 8), ("tz", 64), ("state", 12),
                               ("source", 24), ("range", 4)):
                cls._text(item[key], limit, "market symbol."+key, empty=(key not in ("id", "name")))
            cls._enum(item["kind"], ("equity", "etf", "index", "cryptocurrency", "currency", "mutualfund"),
                      "market symbol kind")
            cls._enum(item["state"], ("PRE", "REGULAR", "POST", "CLOSED", "24H"), "market session")
            cls._enum(item["range"], RANGE_IDS, "market symbol range")
            cls._integer(item["tz_offset"], -50400, 50400, "market timezone offset")
            for key in ("price", "prev", "chg", "pct", "high", "low", "volume"):
                cls._number(item[key], -1e15, 1e15, "market "+key)
            for key in ("quote_ts", "updated"):
                cls._integer(item[key], 0, 2**63 - 1, "market "+key)
            if type(item["stale"]) is not bool:
                raise ValueError("invalid market stale flag")
            if not isinstance(item["series"], list) or len(item["series"]) > 60:
                raise ValueError("market series is limited to sixty points")
            for point in item["series"]:
                cls._number(point, -1e12, 1e12, "market series point")
        if len(cls._json(market).encode("utf-8")) > MAX_MARKET_BYTES:
            raise ValueError("market payload exceeds serialized byte limit")

    @staticmethod
    def _calendar_grid(year, month, today):
        first = _dt.date(year, month, 1)
        if month == 12:
            following = _dt.date(year + 1, 1, 1)
        else:
            following = _dt.date(year, month + 1, 1)
        count = (following - first).days
        cells = [0] * first.weekday() + list(range(1, count + 1))
        while len(cells) % 7:
            cells.append(0)
        return {"year": year, "month": month, "today": today,
                "rows": [cells[index:index + 7] for index in range(0, len(cells), 7)]}

    @classmethod
    def _legacy_payload(cls, state, rev, market_rev, pending, server_time, changed):
        payload = {"rev": rev, "changed": changed, "server_time": server_time,
                   "face": state["face"], "time_format": state["time_format"]}
        if not changed:
            return payload
        offset = state["location"]["utc_offset"]
        local_tm = time.gmtime(server_time + offset)
        local = {
            "year": local_tm.tm_year, "month": local_tm.tm_mon, "day": local_tm.tm_mday,
            "hour": local_tm.tm_hour, "minute": local_tm.tm_min, "second": local_tm.tm_sec,
            "weekday": local_tm.tm_wday, "utc_offset": offset,
            "date": "%04d-%02d-%02d" % (local_tm.tm_year, local_tm.tm_mon, local_tm.tm_mday),
        }
        payload.update({
            "local": local,
            "locale": state["locale"],
            "location": state["location"],
            "agent": state["agent"],
            "pages": state["pages"],
            "settings": state["settings"],
            "weather": state["weather"],
            "todos": state["todos"],
            "timers": state["timers"],
            "market_rev": market_rev,
            "market_range": state["market_range"],
            "alarm": state["alarm"],
            "alert": state["alert"],
            "chime": state["chime"],
            "cmd": list(pending),
            "i18n": i18n.device_payload(state["locale"]),
            "calendar": cls._calendar_grid(local_tm.tm_year, local_tm.tm_mon, local_tm.tm_mday),
        })
        return payload

    @classmethod
    def _row(cls, db, device_id):
        row = db.execute("SELECT * FROM device_runtime WHERE device_id=?",
                         (cls._id(device_id),)).fetchone()
        if row is None:
            raise AccessDenied("device access denied")
        return row

    @classmethod
    def _owner(cls, db, owner_id, device_id):
        row = cls._row(db, device_id)
        if row["owner_id"] != cls._id(owner_id):
            raise AccessDenied("device access denied")
        return row

    @classmethod
    def _device(cls, db, device_id, token):
        row = cls._row(db, device_id)
        if (not isinstance(token, str) or not token.isascii() or len(token) != 43
                or not row["token_digest"] or not hmac.compare_digest(
                    row["token_digest"], cls._digest(token))):
            raise AccessDenied("device access denied")
        return row

    def provision(self, owner_id, device_id, *, locale="zh-CN", location=None):
        """Trusted enrollment only; creates complete isolated legacy defaults."""
        owner_id, device_id = self._id(owner_id), self._id(device_id)
        state = _deep_merge(DEFAULT_STATE, {})
        state["locale"] = locale
        if location is not None:
            if not isinstance(location, dict):
                raise ValueError("location must be an object")
            state["location"] = _deep_merge(state["location"], location)
        self._validate_state(state)
        self._check_sync_reserve(state)
        market = _deep_merge(DEFAULT_MARKET, {})
        self._validate_market(market)
        token = secrets.token_urlsafe(32)
        with self._tx() as db:
            if db.execute("SELECT 1 FROM device_runtime WHERE device_id=?",
                          (device_id,)).fetchone():
                raise AccessDenied("device already enrolled")
            db.execute("INSERT INTO device_runtime(device_id,owner_id,token_digest,state,market) VALUES(?,?,?,?,?)",
                       (device_id, owner_id, self._digest(token), self._json(state), self._json(market)))
        return token

    def rotate(self, owner_id, device_id):
        token = secrets.token_urlsafe(32)
        with self._tx() as db:
            self._owner(db, owner_id, device_id)
            db.execute("UPDATE device_runtime SET token_digest=? WHERE device_id=?",
                       (self._digest(token), device_id))
        return token

    def authenticate(self, device_id, token):
        """Admission check only; each actual operation must authenticate again."""
        with self._tx() as db:
            self._device(db, device_id, token)

    def revoke(self, owner_id, device_id):
        with self._tx() as db:
            self._owner(db, owner_id, device_id)
            db.execute("DELETE FROM held_commands WHERE device_id=?", (device_id,))
            db.execute("UPDATE device_runtime SET token_digest=NULL, commands='[]', rev=rev+1 WHERE device_id=?",
                       (device_id,))

    def update_state(self, owner_id, device_id, patch):
        if not isinstance(patch, dict) or not set(patch) <= self.STATE_FIELDS:
            raise ValueError("unsupported runtime fields")
        with self._tx() as db:
            row = self._owner(db, owner_id, device_id)
            value = _deep_merge(json.loads(row["state"]), patch)
            self._validate_state(value)
            encoded = self._json(value)
            if encoded != row["state"]:
                self._check_sync_reserve(value)
                db.execute("UPDATE device_runtime SET state=?,rev=rev+1 WHERE device_id=?",
                           (encoded, device_id))
                return row["rev"] + 1
            return row["rev"]

    def update_market(self, owner_id, device_id, patch):
        if not isinstance(patch, dict) or not set(patch) <= self.MARKET_FIELDS:
            raise ValueError("unsupported market fields")
        with self._tx() as db:
            row = self._owner(db, owner_id, device_id)
            value = self._normalize_market(_deep_merge(json.loads(row["market"]), patch))
            self._validate_market(value)
            encoded = self._json(value)
            if encoded != row["market"]:
                db.execute("UPDATE device_runtime SET market=?,market_rev=market_rev+1 WHERE device_id=?",
                           (encoded, device_id))
                return row["market_rev"] + 1
            return row["market_rev"]

    def read_owner(self, owner_id, device_id):
        with self._tx() as db:
            row = self._owner(db, owner_id, device_id)
            held = db.execute("SELECT id, command FROM held_commands WHERE device_id=? ORDER BY id",
                              (device_id,))
            return {"rev": row["rev"], "market_rev": row["market_rev"],
                    "held_commands": [dict(item) for item in held],
                    **{key: json.loads(row[key]) for key in
                       ("state", "market", "commands", "telemetry")}}

    def take_held_command(self, owner_id, device_id, hold_id):
        """Return and remove one owner-reviewed command without reissuing it."""
        with self._tx() as db:
            self._owner(db, owner_id, device_id)
            target = (device_id, self._id(hold_id))
            item = db.execute("SELECT command FROM held_commands WHERE device_id=? AND id=?",
                              target).fetchone()
            if item is None:
                raise AccessDenied("device access denied")
            db.execute("DELETE FROM held_commands WHERE device_id=? AND id=?", target)
            return item["command"]

    def enqueue(self, owner_id, device_id, command):
        if not isinstance(command, str) or not 0 < len(command) <= 1024:
            raise ValueError("invalid command")
        with self._tx() as db:
            row = self._owner(db, owner_id, device_id)
            if not row["token_digest"]:
                raise AccessDenied("device access denied")
            pending = json.loads(row["commands"])
            held_count = db.execute("SELECT count(*) FROM held_commands WHERE device_id=?",
                                    (device_id,)).fetchone()[0]
            if len(pending) + held_count >= 64:
                raise ValueError("command queue full")
            # Each batch includes a full sync snapshot. Check the command by
            # itself so the aggregate queue can still span multiple batches.
            snapshot = self._legacy_payload(
                json.loads(row["state"]), row["rev"] + 1, row["market_rev"],
                [command], int(time.time()), True,
            )
            self._bounded(snapshot, MAX_RESPONSE_BYTES)
            pending.append(command)
            db.execute("UPDATE device_runtime SET commands=?, rev=rev+1 WHERE device_id=?",
                       (self._json(pending), device_id))

    @classmethod
    def _bounded(cls, result, max_bytes):
        # Encode before committing a dequeue: serialization/size errors roll back.
        encoded = cls._json(result).encode("utf-8")
        if max_bytes is not None and len(encoded) > max_bytes:
            raise PayloadTooLarge("response exceeds candidate limit")
        return result

    @classmethod
    def _fit_commands(cls, result, pending, max_bytes):
        """Return the oversized heads to retain, leaving one FIFO batch in result."""
        try:
            cls._bounded(result, max_bytes)
            return []
        except PayloadTooLarge:
            if not pending:
                raise
        result["cmd"] = []
        cls._bounded(result, max_bytes)
        held = []
        for command in pending:
            result["cmd"].append(command)
            try:
                cls._bounded(result, max_bytes)
            except PayloadTooLarge:
                result["cmd"].pop()
                if result["cmd"]:
                    # A full batch says nothing about the next command alone.
                    break
                if max_bytes != MAX_RESPONSE_BYTES:
                    # A caller-specific budget cannot move commands out of FIFO.
                    raise
                held.append(command)
        return held

    def sync(self, device_id, token, rev=None, *, max_bytes=None, cancel=None):
        with self._tx() as db:
            # A wait can be cancelled while BEGIN IMMEDIATE is blocked elsewhere.
            if cancel is not None and cancel.is_set():
                raise WaitCancelled("server stopping")
            row = self._device(db, device_id, token)
            pending = json.loads(row["commands"])
            state = json.loads(row["state"])
            self._validate_state(state)
            changed = rev is None or str(rev) != str(row["rev"]) or bool(pending)
            result = self._legacy_payload(state, row["rev"], row["market_rev"],
                                          pending if changed else [], int(time.time()), changed)
            held = self._fit_commands(result, pending, max_bytes)
            if cancel is not None and cancel.is_set():
                raise WaitCancelled("server stopping")
            if pending:
                if held:
                    db.executemany("INSERT INTO held_commands(device_id, command) VALUES(?, ?)",
                                   [(device_id, command) for command in held])
                # Legacy at-most-once dequeue, not proof of delivery/execution.
                consumed = len(held) + len(result["cmd"])
                db.execute("UPDATE device_runtime SET commands=? WHERE device_id=?",
                           (self._json(pending[consumed:]), device_id))
            return result

    def wait(self, device_id, token, rev=None, *, timeout=25, poll_interval=0.05,
             cancel=None, max_bytes=None):
        """Wait without retaining a DB connection, lock, or credential decision.

        Polling intentionally works across independent runtime instances/processes.
        Every snapshot, including the timeout result, authenticates and dequeues in
        one transaction. Revocation committed first therefore wins. A response whose
        transaction committed first cannot be recalled by a later revocation.
        """
        if (type(timeout) not in (int, float) or not math.isfinite(timeout)
                or not 0 <= timeout <= 28 or type(poll_interval) not in (int, float)
                or not math.isfinite(poll_interval) or not 0 < poll_interval <= 1):
            raise ValueError("invalid wait duration")
        deadline = time.monotonic() + timeout
        while True:
            if cancel is not None and cancel.is_set():
                raise WaitCancelled("server stopping")
            result = self.sync(device_id, token, rev, max_bytes=max_bytes, cancel=cancel)
            remaining = deadline - time.monotonic()
            if result["changed"] or remaining <= 0:
                return result
            delay = min(poll_interval, remaining)
            if cancel is None:
                time.sleep(delay)
            else:
                cancel.wait(delay)

    def market(self, device_id, token, rev=None, *, max_bytes=None):
        with self._tx() as db:
            row = self._device(db, device_id, token)
            market = self._normalize_market(json.loads(row["market"]))
            self._validate_market(market)
            changed = rev is None or str(rev) != str(row["market_rev"])
            result = {"rev": row["market_rev"], "changed": changed}
            if changed:
                result.update(market)
            return self._bounded(result, max_bytes)

    def heartbeat(self, device_id, token, rssi):
        if type(rssi) is not int or not -127 <= rssi <= 0:
            raise ValueError("invalid RSSI")
        with self._tx() as db:
            self._device(db, device_id, token)
            db.execute("UPDATE device_runtime SET telemetry=? WHERE device_id=?",
                       (self._json({"rssi": rssi, "last_seen": int(time.time())}), device_id))

    def page_event(self, device_id, token, page):
        if not isinstance(page, str) or page not in PAGE_IDS:
            raise ValueError("invalid page")
        with self._tx() as db:
            row = self._device(db, device_id, token)
            state = json.loads(row["state"])
            self._validate_state(state)
            pages = state["pages"].copy()
            if pages.get("current") != page:
                pages["current"] = page
                state["pages"] = pages
                self._validate_state(state)
                self._check_sync_reserve(state)
                db.execute("UPDATE device_runtime SET state=?, rev=rev+1 WHERE device_id=?",
                           (self._json(state), device_id))
