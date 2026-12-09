# -*- coding: utf-8 -*-
"""天气：中国天气网官方实时源（dataSK + cityDZ），itboy 作兜底。

dataSK：当前温度、天气现象、湿度、AQI、观测时间
cityDZ：今天白天最高 / 夜间最低、天气描述
"""

import json
import math
import os
import re
import time
import urllib.request

from . import geo, store

UA = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _fetch(url, referer, timeout=8):
    hdr = dict(UA)
    if referer:
        hdr["Referer"] = referer
    req = urllib.request.Request(url, headers=hdr)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _first_int(s):
    if isinstance(s, str):
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        s = float(m.group()) if m else None
    return _provider_number(s)


def _provider_number(value):
    return int(round(value)) if type(value) in (int, float) and math.isfinite(value) else None


def _observation(data):
    # Frozen firmware renders all three temperatures as integers. Publish them as
    # one observation, or let the existing, timestamped observation stand.
    lower, upper = (-130, 140) if data.get("unit") == "F" else (-90, 60)
    for field in ("temp", "high", "low"):
        value = data.get(field)
        if type(value) is not int or not lower <= value <= upper:
            raise RuntimeError("The weather provider returned no valid temperature or forecast range.")
    humidity = data.get("humidity")
    if type(humidity) is not int or not 0 <= humidity <= 100 or data["high"] < data["low"]:
        raise RuntimeError("The weather provider returned no valid humidity or forecast range.")
    return data


def _official(code):
    ts = int(time.time() * 1000)
    url = "http://d1.weather.com.cn/weather_index/%s.html?_=%d" % (code, ts)
    text = _fetch(url, "http://www.weather.com.cn/weather1d/%s.shtml" % code)

    m_sk = re.search(r"var dataSK\s*=\s*(\{.*?\});", text)
    m_dz = re.search(r"var cityDZ\s*=\s*(\{.*?\});", text)
    if not m_sk:
        raise RuntimeError("The weather provider returned an invalid dataSK response.")
    sk = json.loads(m_sk.group(1))
    dz = json.loads(m_dz.group(1)).get("weatherinfo", {}) if m_dz else {}

    return _observation({
        "temp": _first_int(sk.get("temp")),
        "text": sk.get("weather") or dz.get("weather") or "",
        "humidity": _first_int(sk.get("SD")),
        "aqi": _first_int(sk.get("aqi")),
        "high": _first_int(dz.get("temp")),
        "low": _first_int(dz.get("tempn")),
        "obs_time": sk.get("time") or "",
        "source": "weather.com.cn",
    })


def _itboy(code):
    url = "http://t.weather.itboy.net/api/weather/city/%s" % code
    data = json.loads(_fetch(url, None))
    d = data.get("data", {})
    today = (d.get("forecast") or [{}])[0]
    return _observation({
        "temp": _first_int(d.get("wendu")),
        "text": today.get("type", ""),
        "humidity": _first_int(d.get("shidu")),
        "aqi": None,
        "high": _first_int(today.get("high")),
        "low": _first_int(today.get("low")),
        "obs_time": "",
        "source": "itboy",
    })


# ---------------- 中国以外：Open-Meteo（免 key，全球覆盖） ----------------
OPEN_METEO = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
              "&current=temperature_2m,relative_humidity_2m,weather_code"
              "&daily=temperature_2m_max,temperature_2m_min"
              "&temperature_unit=%s&timezone=auto&forecast_days=1")

# WMO 4677 天气现象码 → 英文短描述（设备上只放得下一行）
WMO = {
    0: "Clear", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Rain showers", 81: "Rain showers", 82: "Violent showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Storm with hail", 99: "Storm with hail",
}


def _proxy_list():
    out = []
    for k in ("TFX1_PROXY", "MARKET_PROXY", "HTTPS_PROXY", "https_proxy"):
        v = (os.environ.get(k) or "").strip()
        if v:
            out.append(v if "://" in v else "http://" + v)
    out.append("http://127.0.0.1:18081")
    return list(dict.fromkeys(out))


def _intl_get(url, timeout=12):
    """先直连；国内出口打不开时逐个走代理。"""
    err = None
    for proxy in [None] + _proxy_list():
        try:
            if proxy:
                op = urllib.request.build_opener(
                    urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
            else:
                op = urllib.request.build_opener()
            req = urllib.request.Request(url, headers={"User-Agent": "AlterMater/1.0"})
            with op.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "ignore"))
        except Exception as e:
            err = e
    raise RuntimeError("Could not retrieve Open-Meteo data: %s" % err)


def _intl(loc):
    lat, lon = loc.get("lat"), loc.get("lon")
    if (type(lat) not in (int, float) or not -90 <= lat <= 90 or
            type(lon) not in (int, float) or not -180 <= lon <= 180):
        raise RuntimeError("The location has no coordinates.")
    # 美国用华氏，其余用摄氏
    unit = "fahrenheit" if (loc.get("cc") or "").upper() == "US" else "celsius"
    d = _intl_get(OPEN_METEO % (lat, lon, unit))
    cur = d.get("current") or {}
    day = d.get("daily") or {}
    t = (cur.get("temperature_2m"))
    hi = ((day.get("temperature_2m_max") or [None])[0])
    lo = ((day.get("temperature_2m_min") or [None])[0])
    code = cur.get("weather_code")
    return _observation({
        "temp": _provider_number(t),
        "text": WMO.get(code, "") if type(code) is int else "",
        "humidity": _provider_number(cur.get("relative_humidity_2m")),
        "aqi": None,
        "high": _provider_number(hi),
        "low": _provider_number(lo),
        "obs_time": (cur.get("time") or "").replace("T", " "),
        "unit": "F" if unit == "fahrenheit" else "C",
        "source": "open-meteo",
    })


def refresh_due(now=None, max_age=1800):
    """Check the selected device without network I/O."""
    now = time.time() if now is None else now
    with store.LOCK:
        state = store.current()
        loc, observation = state["location"], state["weather"]
        if not (loc.get("city") or loc.get("city_code")):
            return False
        updated = observation.get("updated") or 0
        return (not updated or now - updated >= max_age or updated > now or
                observation.get("city") != loc.get("city") or updated < (loc.get("updated") or 0))


def refresh(city_code=None):
    with store.LOCK:
        state = store.current()
        original = dict(state["location"])
    loc = dict(original)

    cc = (loc.get("cc") or "").upper()
    # 中国以外：走 Open-Meteo。中国天气网的 city code 对国外城市无意义
    if cc and cc != "CN":
        data = _intl(loc)
    else:
        code = city_code or loc.get("city_code")
        if not code:
            code, official = geo.resolve_cn_city(loc.get("city"))
            if code:
                loc.update(city_code=code, city=official or loc.get("city"))
        if not code:
            raise RuntimeError("Could not determine the city for weather.")
        try:
            data = _official(code)
        except Exception:
            data = _itboy(code)
        data.update(city_code=code, unit="C")
    with store.LOCK:
        if state["location"] == original:
            state["location"].update(loc)
            w = state["weather"]
            if cc and cc != "CN":
                w.pop("city_code", None)
            w.update(data, city=loc.get("city") or w.get("city"), updated=int(time.time()))
            store.bump("weather")
        return dict(state["weather"])
