# -*- coding: utf-8 -*-
"""天气：中国天气网官方实时源（dataSK + cityDZ），itboy 作兜底。

dataSK：当前温度、天气现象、湿度、AQI、观测时间
cityDZ：今天白天最高 / 夜间最低、天气描述
"""

import json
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


def _first_int(s, default=0):
    if isinstance(s, (int, float)):
        return int(s)
    m = re.search(r"-?\d+", str(s or ""))
    return int(m.group()) if m else default


def _plausible(v):
    """999 / -999 是中国天气网的"无数据"哨兵值，不能直接显示。

    区间要容得下华氏（美国夏天 100°F+、阿拉斯加 -40°F），
    原来的 -60..60 会把 95°F 判成异常。
    """
    return isinstance(v, int) and -90 <= v <= 130


def _fix_range(d):
    hi, lo, tp = d.get("high"), d.get("low"), d.get("temp")
    if not _plausible(tp):
        d["temp"] = lo if _plausible(lo) else 0
        tp = d["temp"]
    if not _plausible(lo):
        d["low"] = 0
        lo = 0
    if not _plausible(hi):
        d["high"] = max(tp, lo)
    if d["high"] < d["low"]:
        d["high"] = d["low"]
    return d


def _official(code):
    ts = int(time.time() * 1000)
    url = "http://d1.weather.com.cn/weather_index/%s.html?_=%d" % (code, ts)
    text = _fetch(url, "http://www.weather.com.cn/weather1d/%s.shtml" % code)

    m_sk = re.search(r"var dataSK\s*=\s*(\{.*?\});", text)
    m_dz = re.search(r"var cityDZ\s*=\s*(\{.*?\});", text)
    if not m_sk:
        raise RuntimeError("dataSK 解析失败")
    sk = json.loads(m_sk.group(1))
    dz = json.loads(m_dz.group(1)).get("weatherinfo", {}) if m_dz else {}

    return _fix_range({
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
    return _fix_range({
        "temp": _first_int(d.get("wendu")),
        "text": today.get("type", ""),
        "humidity": _first_int(d.get("shidu")),
        "aqi": 0,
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
    raise RuntimeError("open-meteo 取数失败: %s" % err)


def _intl(loc):
    lat, lon = loc.get("lat"), loc.get("lon")
    if lat is None or lon is None:
        raise RuntimeError("没有经纬度")
    # 美国用华氏，其余用摄氏
    unit = "fahrenheit" if (loc.get("cc") or "").upper() == "US" else "celsius"
    d = _intl_get(OPEN_METEO % (lat, lon, unit))
    cur = d.get("current") or {}
    day = d.get("daily") or {}
    t = (cur.get("temperature_2m"))
    hi = ((day.get("temperature_2m_max") or [None])[0])
    lo = ((day.get("temperature_2m_min") or [None])[0])
    code = int(cur.get("weather_code") or 0)
    return _fix_range({
        "temp": int(round(t)) if t is not None else 0,
        "text": WMO.get(code, "—"),
        "humidity": int(cur.get("relative_humidity_2m") or 0),
        "aqi": 0,
        "high": int(round(hi)) if hi is not None else 0,
        "low": int(round(lo)) if lo is not None else 0,
        "obs_time": (cur.get("time") or "").replace("T", " "),
        "unit": "F" if unit == "fahrenheit" else "C",
        "source": "open-meteo",
    })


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
            raise RuntimeError("无法确定天气城市")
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
