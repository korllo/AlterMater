# -*- coding: utf-8 -*-
"""天气：中国天气网官方实时源（dataSK + cityDZ），itboy 作兜底。

dataSK：当前温度、天气现象、湿度、AQI、观测时间
cityDZ：今天白天最高 / 夜间最低、天气描述
"""

import json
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
    """999 / -999 是中国天气网的"无数据"哨兵值，不能直接显示。"""
    return isinstance(v, int) and -60 <= v <= 60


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


def refresh(city_code=None):
    loc = store.STATE["location"]
    w = store.STATE["weather"]

    code = city_code or loc.get("city_code")
    if not code:
        code, official = geo.resolve_cn_city(loc.get("city"))
        if code:
            loc["city_code"] = code
            loc["city"] = official or loc.get("city")

    if not code:
        raise RuntimeError("无法确定天气城市")

    try:
        data = _official(code)
    except Exception as e:
        print("[weather] 官方源失败，改用 itboy:", e)
        data = _itboy(code)

    w["city_code"] = code
    w["city"] = loc.get("city") or w.get("city")
    w.update(data)
    w["updated"] = int(time.time())
    store.bump("weather")
    return w
