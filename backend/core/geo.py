# -*- coding: utf-8 -*-
"""IP 定位、城市码解析、时区。

链路（都经过实测，国内可达）：
  1. ip-api.com?lang=zh-CN   → 中文城市名 + 经纬度 + 时区（免 key，45 次/分）
  2. ipwho.is                → 备用（英文城市名 + 时区）
  3. toy1.weather.com.cn     → 中文城市名 → 天气城市码（如 101020100）
"""

import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "Mozilla/5.0 tfx1-backend/1.0"}

IP_API = ("http://ip-api.com/json/?fields=status,message,country,countryCode,regionName,"
          "city,lat,lon,timezone&lang=zh-CN")


def _get_json(url, timeout=6, raw=False):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read().decode("utf-8", "ignore")
    if raw:
        return text
    return json.loads(text)


_US_TZ = {
    "America/New_York": -5, "America/Detroit": -5, "America/Toronto": -5,
    "America/Indiana/Indianapolis": -5, "America/Chicago": -6, "America/Winnipeg": -6,
    "America/Mexico_City": -6, "America/Denver": -7, "America/Edmonton": -7,
    "America/Phoenix": -7, "America/Los_Angeles": -8, "America/Vancouver": -8,
    "America/Anchorage": -9, "Pacific/Honolulu": -10,
}
_EU_TZ = {
    "Europe/London": 0, "Europe/Dublin": 0, "Europe/Lisbon": 0,
    "Europe/Paris": 1, "Europe/Berlin": 1, "Europe/Madrid": 1, "Europe/Rome": 1,
    "Europe/Amsterdam": 1, "Europe/Brussels": 1, "Europe/Vienna": 1, "Europe/Zurich": 1,
    "Europe/Stockholm": 1, "Europe/Oslo": 1, "Europe/Copenhagen": 1, "Europe/Warsaw": 1,
    "Europe/Prague": 1,
}
_FIXED_TZ = {
    "Asia/Shanghai": 8, "Asia/Hong_Kong": 8, "Asia/Singapore": 8, "Asia/Taipei": 8,
    "Asia/Macau": 8, "Asia/Tokyo": 9, "Asia/Seoul": 9, "Asia/Bangkok": 7,
    "Asia/Jakarta": 7, "Asia/Kolkata": 5.5, "Asia/Dubai": 4, "Asia/Karachi": 5,
    "Australia/Perth": 8, "Africa/Johannesburg": 2, "Africa/Cairo": 2,
    "America/Sao_Paulo": -3, "America/Argentina/Buenos_Aires": -3,
}


def _nth_sunday(year, month, n):
    from datetime import date
    first = 1 + (6 - date(year, month, 1).weekday()) % 7
    return first + 7 * (n - 1)


def _last_sunday(year, month):
    from datetime import date, timedelta
    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    last = nxt - timedelta(days=1)
    return last.day - ((last.weekday() + 1) % 7)


def _static_offset(tz_id, now=None, default=0):
    """无 tzdata 时的兜底：主要时区 + 夏令时规则。"""
    now = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc)
    y = now.year
    if tz_id in _US_TZ:
        std = _US_TZ[tz_id]
        if tz_id in ("America/Phoenix", "Pacific/Honolulu", "America/Mexico_City"):
            return std * 3600
        start = datetime(y, 3, _nth_sunday(y, 3, 2), 2, tzinfo=timezone.utc) - timedelta(hours=std)
        if tz_id == "America/Vancouver" and now >= datetime(2026, 3, 8, 10, tzinfo=timezone.utc):
            return -7 * 3600
        # Clocks fall back at 02:00 daylight time, before returning to standard time.
        end = datetime(y, 11, _nth_sunday(y, 11, 1), 2, tzinfo=timezone.utc) - timedelta(hours=std + 1)
        return (std + 1) * 3600 if start <= now < end else std * 3600
    if tz_id in _EU_TZ:
        std = _EU_TZ[tz_id]
        start = datetime(y, 3, _last_sunday(y, 3), 1, tzinfo=timezone.utc)
        end = datetime(y, 10, _last_sunday(y, 10), 1, tzinfo=timezone.utc)
        return (std + 1) * 3600 if start <= now < end else std * 3600
    if tz_id in _FIXED_TZ:
        return int(_FIXED_TZ[tz_id] * 3600)
    if tz_id in ("Australia/Sydney", "Australia/Melbourne", "Australia/Hobart"):
        std = 10
        start = datetime(y, 10, _nth_sunday(y, 10, 1), 2, tzinfo=timezone.utc) - timedelta(hours=std)
        end = datetime(y, 4, _nth_sunday(y, 4, 1), 3, tzinfo=timezone.utc) - timedelta(hours=std + 1)
        return (std + 1) * 3600 if (now >= start or now < end) else std * 3600
    return default


def _offset_of(tz_id, now=None, default=0):
    if not tz_id:
        return default
    try:
        from zoneinfo import ZoneInfo
        instant = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc)
        return int(instant.astimezone(ZoneInfo(tz_id)).utcoffset().total_seconds())
    except (ImportError, KeyError, ValueError):
        return _static_offset(tz_id, now, default)


def refresh_offset(location, now=None):
    """Recalculate an IANA-zone offset in place. Empty zone IDs denote fixed offsets."""
    old = location.get("utc_offset")
    current = _offset_of(location.get("tz_id"), now, default=old)
    if current == old:
        return False
    location["utc_offset"] = current
    location["tz_abbr"] = ""  # A cached provider abbreviation can now refer to the other season.
    return True


def _public_ip(ip):
    """只对公网地址做归属查询；内网/回环地址返回空串。"""
    if not ip:
        return ""
    try:
        import ipaddress
        a = ipaddress.ip_address(str(ip).strip())
        return str(a) if a.is_global else ""
    except Exception:
        return ""


def _parse_ipapi(d):
    if d.get("status") != "success":
        return None
    return {
        "ip": d.get("query", ""),
        "city": d.get("city") or "",
        "region": d.get("regionName") or "",
        "country": d.get("country") or "",
        "cc": d.get("countryCode") or "",
        "city_code": "",
        "lat": d.get("lat"),
        "lon": d.get("lon"),
        "tz_id": d.get("timezone") or "",
        "tz_abbr": "",
        "utc_offset": _offset_of(d.get("timezone")),
        "provider": "ip-api.com",
    }


def _parse_ipwho(d):
    if not d.get("success", False):
        return None
    tz = d.get("timezone") or {}
    return {
        "ip": d.get("ip", ""),
        "city": d.get("city") or "",
        "region": d.get("region") or "",
        "country": d.get("country") or "",
        "cc": d.get("country_code") or "",
        "city_code": "",
        "lat": d.get("latitude"),
        "lon": d.get("longitude"),
        "tz_id": tz.get("id") or "",
        "tz_abbr": tz.get("abbr") or "",
        "utc_offset": int(tz.get("offset") or 0),
        "provider": "ipwho.is",
    }


_CACHE = None
_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cities.json")


def _cache():
    global _CACHE
    if _CACHE is None:
        try:
            with open(_CACHE_PATH, "r", encoding="utf-8") as f:
                _CACHE = json.load(f)
        except Exception:
            _CACHE = {}
    return _CACHE


def _cache_put(name, code, official):
    c = _cache()
    c[name] = {"code": code, "official": official}
    try:
        with open(_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def resolve_cn_city(name):
    """中文城市名 → (天气城市码, 官方城市名)。先查本地缓存，再走网络。"""
    if not name:
        return None, name
    key = name.strip()
    short = key[:-1] if key.endswith("市") else key

    for k in (key, short):
        hit = _cache().get(k)
        if hit:
            return hit["code"], hit["official"]

    url = "http://toy1.weather.com.cn/search?cityname=" + urllib.parse.quote(short)
    hdr = {"Referer": "http://www.weather.com.cn/", "Accept": "*/*", "User-Agent": "curl/8.4.0"}
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers=hdr)
            with urllib.request.urlopen(req, timeout=6) as r:
                text = r.read().decode("utf-8", "ignore").strip()
            m = re.search(r'"ref":"([^"]+)"', text)
            if m:
                parts = m.group(1).split("~")
                if len(parts) >= 3:
                    _cache_put(short, parts[0], parts[2])
                    return parts[0], parts[2]
        except Exception:
            pass
        time.sleep(0.8)
    return None, name


def detect(ip=None):
    """返回 (info, error)。

    ip 为访客公网地址（线上经 Cloudflare / nginx 透传）；为空则识别本机出口 IP。
    """
    target = _public_ip(ip)
    errors = []
    api_url = IP_API if not target else IP_API.replace("/json/?", "/json/%s?" % target)
    try:
        info = _parse_ipapi(_get_json(api_url))
        if info and info.get("city"):
            info["source"] = "ip"
            info["updated"] = int(time.time())
            return info, None
        errors.append("ip-api: no usable data")
    except Exception as e:
        errors.append("ip-api: %s" % e)

    who_url = "https://ipwho.is/" if not target else "https://ipwho.is/%s" % target
    try:
        info = _parse_ipwho(_get_json(who_url))
        if info and info.get("city"):
            info["source"] = "ip"
            info["updated"] = int(time.time())
            return info, None
        errors.append("ipwho.is: no usable data")
    except Exception as e:
        errors.append("ipwho.is: %s" % e)

    return None, "; ".join(errors)


def _has_cjk(t):
    return any("\u4e00" <= ch <= "\u9fff" for ch in (t or ""))


def geocode(name):
    """手动指定城市。

    中文名先查中国天气网（拿天气城市码）；拉丁字母名直接走国际地理库——
    否则输入 "Los Angeles" 会被天气网匹配到国内同名地点，回国后时区全错。
    """
    name = (name or "").strip()
    code = None
    official = name
    if _has_cjk(name):
        code, official = resolve_cn_city(name)
    if code:
        return {
            "city": official,
            "region": "",
            "country": "中国",
            "cc": "CN",
            "city_code": code,
            "lat": 0.0, "lon": 0.0,
            "tz_id": "Asia/Shanghai", "tz_abbr": "CST", "utc_offset": 28800,
            "source": "manual", "provider": "weather.com.cn",
            "updated": int(time.time()),
        }
    try:
        q = urllib.parse.quote(name)
        # 国际城市用英文名：language=zh 会把 Los Angeles 返成"洛杉矶"，
        # 卖到美国后屏幕上出现中文城市名很怪
        d = _get_json("https://geocoding-api.open-meteo.com/v1/search?name=%s&count=1&language=en&format=json" % q)
        r = (d.get("results") or [None])[0]
        if r:
            return {
                "city": r.get("name") or name,
                "region": r.get("admin1") or "",
                "country": r.get("country") or "",
                "cc": r.get("country_code") or "",
                "city_code": "",
                "lat": r.get("latitude"),
                "lon": r.get("longitude"),
                "tz_id": r.get("timezone") or "",
                "tz_abbr": "",
                # open-meteo 不返回 utc_offset_seconds，按 tz_id 现算（含夏令时）
                "utc_offset": (int(r.get("utc_offset_seconds"))
                               if r.get("utc_offset_seconds") is not None
                               else _offset_of(r.get("timezone"))),
                "source": "manual", "provider": "open-meteo",
                "updated": int(time.time()),
            }
    except Exception:
        pass
    return None


def local_time(now_utc, utc_offset):
    return time.gmtime(now_utc + utc_offset)


def offset_label(offset):
    sign = "+" if offset >= 0 else "-"
    a = abs(offset)
    return "UTC%s%02d:%02d" % (sign, a // 3600, (a % 3600) // 60)
