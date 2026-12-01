# -*- coding: utf-8 -*-
"""美国自然灾害预警（NWS / weather.gov，免 key）。

按设备当前经纬度取 active alerts，挑最严重的一条推给小屏。
  GET https://api.weather.gov/alerts/active?point=lat,lon
要求带 User-Agent，且本机出口需在美国（走 TFX1_PROXY 代理）。

严重级别（NWS severity）：Extreme > Severe > Moderate > Minor > Unknown
"""

import json
import os
import time
import urllib.error
import urllib.request

UA = "AlterMater/1.0 (ops@meenova.cn)"
API = "https://api.weather.gov/alerts/active?point=%s,%s"
REFRESH = 600          # 10 分钟
RANK = {"Extreme": 4, "Severe": 3, "Moderate": 2, "Minor": 1, "Unknown": 0}

_PROXY = None


def _proxy_candidates():
    out = []
    for k in ("TFX1_PROXY", "MARKET_PROXY", "HTTPS_PROXY", "https_proxy"):
        v = os.environ.get(k)
        if v and "127.0.0.1:7812" not in v:
            out.append(v if "://" in v else "http://" + v)
    out.append("http://127.0.0.1:18081")
    return out


def _get(url, timeout=12, raw=False):
    global _PROXY
    order = ([_PROXY] if _PROXY else []) + [p for p in _proxy_candidates() if p != _PROXY]
    last = None
    for p in order:
        try:
            h = urllib.request.ProxyHandler({"http": p, "https": p})
            op = urllib.request.build_opener(h)
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept": "application/geo+json"})
            with op.open(req, timeout=timeout) as r:
                body = r.read().decode("utf-8", "ignore")
            _PROXY = p
            return body if raw else json.loads(body)
        except Exception as e:
            last = e
    raise RuntimeError("alerts 取数失败: %s" % last)


def _short(text, n=120):
    t = " ".join((text or "").split())
    return t[:n] + ("…" if len(t) > n else "")


def fetch(lat, lon):
    """返回 {ok, items, top}；items 已按严重度排序。"""
    if not lat or not lon:
        return {"ok": False, "error": "no location", "items": [], "top": None}
    d = _get(API % (round(float(lat), 4), round(float(lon), 4)))
    items = []
    for f in (d.get("features") or [])[:12]:
        p = f.get("properties") or {}
        items.append({
            "id": p.get("id") or f.get("id") or "",
            "event": p.get("event") or "",
            "severity": p.get("severity") or "Unknown",
            "urgency": p.get("urgency") or "",
            "headline": _short(p.get("headline") or p.get("event") or ""),
            "area": _short(p.get("areaDesc") or "", 60),
            "ends": (p.get("ends") or p.get("expires") or "")[:19],
        })
    items.sort(key=lambda x: RANK.get(x["severity"], 0), reverse=True)
    return {"ok": True, "items": items, "top": items[0] if items else None,
            "updated": int(time.time())}


def summarize(res):
    """给小屏用的精简结构（省带宽）。"""
    t = res.get("top")
    if not t:
        return None
    return {
        "event": t["event"][:28],
        "severity": t["severity"],
        "headline": t["headline"][:90],
        "ends": t["ends"],
        "count": len(res.get("items") or []),
    }
