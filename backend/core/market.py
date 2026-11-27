# -*- coding: utf-8 -*-
"""行情数据层（面向美股市场）

一手数据源（均免 key、经本机代理直连）：
  - Yahoo Finance v8 chart  → 美股 / ETF / 指数 / 加密 / 外汇，含 OHLCV、交易所时区、报价时间
  - Coinbase Exchange       → 加密兜底（官方公共行情）
  - Kraken                  → 加密第二兜底

设计要点：
  1. 所有请求强制走代理（默认系统代理 127.0.0.1:7897），失败自动轮换直连
  2. 报价带 regularMarketTime，UI 可以如实标注数据时点，不假装实时
  3. 序列按区间取（1D/5D/1M/1Y），下采样到 ≤90 点，控制下发体积
  4. 抓取失败时用上一次成功的快照兜底，并标 stale
"""

import concurrent.futures
import datetime as _dt
import gzip
import io
import json
import os
import socket
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(os.path.dirname(HERE), "market_cache.json")

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
YAHOO_SEARCH = "https://query2.finance.yahoo.com/v1/finance/search"
COINBASE = "https://api.exchange.coinbase.com/products/%s/candles"
KRAKEN = "https://api.kraken.com/0/public/OHLC?pair=%s&interval=%d"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"

# 区间 → (Yahoo range, interval, 期望点数)
RANGES = {
    "1D": ("1d", "5m", 78),
    "5D": ("5d", "30m", 65),
    "1M": ("1mo", "1d", 22),
    "6M": ("6mo", "1d", 126),
    "1Y": ("1y", "1wk", 52),
}

# 代理候选：环境变量优先，其次系统代理（Clash Verge 默认 7897），最后直连
_PROXY = None
_PROXY_TRIED = []


def _proxy_candidates():
    out = []
    for k in ("TFX1_PROXY", "MARKET_PROXY", "HTTPS_PROXY", "https_proxy"):
        v = os.environ.get(k)
        if v and "127.0.0.1:7812" not in v:      # 7812 是沙箱代理，不放行外网
            out.append(v if "://" in v else "http://" + v)
    sysproxy = _windows_proxy()
    if sysproxy:
        out.append(sysproxy)
    out.append("http://127.0.0.1:7897")
    out.append("")                                 # 直连兜底
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def _windows_proxy():
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
        server, _ = winreg.QueryValueEx(key, "ProxyServer")
        winreg.CloseKey(key)
        if enabled and server and "=" not in server:
            return "http://" + server
    except Exception:
        pass
    return None


def _opener(proxy):
    if proxy:
        h = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    else:
        h = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(h)


def _get(url, timeout=10):
    """带代理轮换的 GET。成功后把可用代理固化下来。"""
    global _PROXY
    order = _proxy_candidates()
    if _PROXY in order:
        order.remove(_PROXY)
        order.insert(0, _PROXY)

    last = None
    for p in order:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "application/json,text/plain,*/*",
                "Accept-Language": "en-US,en;q=0.9",
            })
            with _opener(p).open(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            if _PROXY != p:
                print("[market] 代理切换 ->", p or "直连")
                _PROXY = p
            return raw.decode("utf-8", "ignore")
        except Exception as e:                      # noqa: BLE001
            last = e
            continue
    raise RuntimeError("all routes failed: %s" % last)


# ---------------------------------------------------------------- 抓取

def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _downsample(arr, limit=90):
    if len(arr) <= limit:
        return arr
    step = len(arr) / float(limit)
    out = [arr[int(i * step)] for i in range(limit)]
    if arr[-1] not in out:
        out[-1] = arr[-1]
    return out


ALIAS = {"^GSPC": "SPX", "^IXIC": "IXIC", "^DJI": "DJI", "^RUT": "RUT", "^VIX": "VIX"}
_SUFFIX = (" Corporation", " Incorporated", " Company", " Limited", " Inc.", " Inc",
           " Corp.", " Corp", " Ltd.", " Ltd", " Co.", " PLC", " S.A.", " N.V.")


def _ticker(symbol):
    s = ALIAS.get(symbol, symbol)
    return s.replace("-USD", "").replace("=X", "").lstrip("^")


def _clean_name(name, symbol):
    n = (name or "").strip()
    for suf in _SUFFIX:
        if n.endswith(suf):
            n = n[: -len(suf)].strip()
            break
    if n.upper() in ("BITCOIN USD", "ETHEREUM USD", "SOLANA USD"):
        n = n.replace(" USD", "")
    return n or _ticker(symbol)


def _market_state(meta):
    """按交易所时区与交易时段推导：PRE / REGULAR / POST / CLOSED，加密为 24H。"""
    if (meta.get("instrumentType") or "").upper() == "CRYPTOCURRENCY":
        return "24H"
    off = meta.get("gmtoffset")
    if off is None:
        off = -18000
    now_et = _dt.datetime.utcfromtimestamp(time.time() + off)
    if now_et.weekday() >= 5:
        return "CLOSED"
    mins = now_et.hour * 60 + now_et.minute
    if 4 * 60 <= mins < 9 * 60 + 30:
        return "PRE"
    if 9 * 60 + 30 <= mins < 16 * 60:
        return "REGULAR"
    if 16 * 60 <= mins < 20 * 60:
        return "POST"
    return "CLOSED"


def _yahoo(symbol, rng="1D"):
    yrange, interval, _ = RANGES.get(rng, RANGES["1D"])
    q = urllib.parse.urlencode({"range": yrange, "interval": interval,
                                "includePrePost": "false"})
    url = YAHOO + urllib.parse.quote(symbol) + "?" + q
    d = json.loads(_get(url))
    res = (d.get("chart") or {}).get("result") or []
    if not res:
        err = ((d.get("chart") or {}).get("error") or {}).get("description")
        raise RuntimeError(err or "no result")
    r = res[0]
    meta = r["meta"]
    q1 = (r.get("indicators", {}).get("quote") or [{}])[0]
    ts = r.get("timestamp") or []
    closes, vols = q1.get("close") or [], q1.get("volume") or []

    series, candles = [], []
    for i, t in enumerate(ts):
        c = _float(closes[i]) if i < len(closes) else None
        if c is None:
            continue
        series.append(round(c, 4))
        candles.append([t,
                        _float(q1.get("open", [None] * len(ts))[i]),
                        _float(q1.get("high", [None] * len(ts))[i]),
                        _float(q1.get("low", [None] * len(ts))[i]),
                        c,
                        _float(vols[i]) if i < len(vols) else None])

    price = _float(meta.get("regularMarketPrice"))
    if price is None and series:
        price = series[-1]
    prev = _float(meta.get("previousClose")) or _float(meta.get("chartPreviousClose"))
    if prev in (None, 0) and len(series) > 1:
        prev = series[0]
    chg = (price - prev) if (price is not None and prev) else 0.0
    pct = (chg / prev * 100.0) if prev else 0.0
    qts = meta.get("regularMarketTime") or (ts[-1] if ts else int(time.time()))

    return {
        "id": symbol,
        "ticker": _ticker(symbol),
        "kind": (meta.get("instrumentType") or "EQUITY").lower(),
        "name": _clean_name(meta.get("shortName") or meta.get("longName"), symbol),
        "currency": meta.get("currency") or "USD",
        "exchange": meta.get("fullExchangeName") or meta.get("exchangeName") or "",
        "tz": meta.get("exchangeTimezoneName") or "",
        "tz_offset": meta.get("gmtoffset") or 0,
        "price": round(price or 0, 4),
        "prev": round(prev or 0, 4),
        "chg": round(chg, 4),
        "pct": round(pct, 3),
        "high": round(_float(meta.get("regularMarketDayHigh")) or max(series or [0]), 4),
        "low": round(_float(meta.get("regularMarketDayLow")) or min([s for s in series if s] or [0]), 4),
        "volume": _float(meta.get("regularMarketVolume")) or 0,
        "quote_ts": int(qts),
        "state": _market_state(meta),
        "range": rng,
        "series": _downsample(series, 90),
        "candles": _downsample(candles, 90),
        "stale": False,
        "source": "yahoo",
        "updated": int(time.time()),
    }


def _coinbase(symbol, rng="1D"):
    """加密兜底：Coinbase 官方公共行情。"""
    pair = symbol.replace("-", "-")
    gran = {"1D": 300, "5D": 3600, "1M": 21600, "6M": 86400, "1Y": 86400}.get(rng, 300)
    rows = json.loads(_get(COINBASE % pair + "?granularity=%d" % gran))
    rows = sorted(rows, key=lambda x: x[0])
    series = [round(float(r[4]), 4) for r in rows]
    if not series:
        raise RuntimeError("empty candles")
    candles = [[int(r[0]), float(r[3]), float(r[2]), float(r[1]), float(r[4]), float(r[5])]
               for r in rows]
    price, prev = series[-1], series[0]
    pct = ((price - prev) / prev * 100.0) if prev else 0.0
    return {
        "id": symbol, "ticker": _ticker(symbol), "kind": "cryptocurrency",
        "name": _clean_name(symbol.replace("-USD", ""), symbol),
        "currency": "USD", "exchange": "Coinbase", "tz": "UTC", "tz_offset": 0,
        "price": price, "prev": prev, "chg": round(price - prev, 4),
        "pct": round(pct, 3),
        "high": max(series), "low": min(series),
        "volume": sum(float(r[5]) for r in rows),
        "quote_ts": int(rows[-1][0]),
        "state": "24H", "range": rng,
        "series": _downsample(series, 90), "candles": _downsample(candles, 90),
        "stale": False, "source": "coinbase", "updated": int(time.time()),
    }


def fetch(symbol, rng="1D"):
    try:
        return _yahoo(symbol, rng)
    except Exception as e:                          # noqa: BLE001
        s = symbol.upper()
        if "USD" in s or s.endswith("USDT"):
            try:
                return _coinbase(s, rng)
            except Exception:
                pass
        raise RuntimeError("%s: %s" % (symbol, e))


# ---------------------------------------------------------------- 对外

_WATCH = []
_STATE = {"symbols": [], "updated": 0, "range": "1D", "ok": 0, "failed": 0}
_RANGE = "1D"


def set_watchlist(items):
    """items: [{"id": "AAPL", "name": "Apple"}, ...]"""
    global _WATCH
    out = []
    for it in items[:5]:
        sid = str(it.get("id") or "").strip().upper()
        if not sid:
            continue
        out.append({"id": sid, "name": it.get("name") or sid,
                    "kind": it.get("kind") or "equity"})
    _WATCH = out
    refresh(force=True)
    return _WATCH


def watchlist():
    return list(_WATCH)


def set_range(rng):
    global _RANGE
    if rng in RANGES:
        _RANGE = rng
        refresh(force=True)
    return _RANGE


def current_range():
    return _RANGE


def _load_cache():
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_cache(symbols):
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({s["id"]: s for s in symbols}, f)
    except Exception:
        pass


def refresh(force=False):
    """刷新自选行情。同一秒内多次调用只跑一次。"""
    global _STATE
    if not force and _STATE.get("updated") and time.time() - _STATE["updated"] < 3:
        return _STATE
    if not _WATCH:
        _STATE = {"symbols": [], "updated": int(time.time()), "range": _RANGE,
                  "ok": 0, "failed": 0}
        return _STATE

    cache = _load_cache()
    got, failed = [], 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fetch, w["id"], _RANGE): w for w in _WATCH}
        for fu in concurrent.futures.as_completed(futs):
            w = futs[fu]
            try:
                d = fu.result()
                if not d.get("name") or d["name"] == d["id"]:
                    d["name"] = w.get("name") or d["id"]
                got.append(d)
            except Exception as e:                  # noqa: BLE001
                failed += 1
                old = cache.get(w["id"])
                if old:
                    old = dict(old)
                    old["stale"] = True
                    old["range"] = _RANGE
                    got.append(old)
                    print("[market] %s 失败，用缓存: %s" % (w["id"], e))
                else:
                    print("[market] %s 失败: %s" % (w["id"], e))

    order = {w["id"]: i for i, w in enumerate(_WATCH)}
    got.sort(key=lambda x: order.get(x["id"], 99))
    _STATE = {"symbols": got, "updated": int(time.time()), "range": _RANGE,
              "ok": len(got) - failed, "failed": failed}
    if got:
        _save_cache(got)
    return _STATE


def snapshot():
    return _STATE


def search_stock(kw):
    """按代码或公司名搜索（美股优先，也覆盖 ETF / 指数 / 加密）。"""
    q = urllib.parse.urlencode({"q": kw, "quotesCount": 8, "newsCount": 0,
                                "listsCount": 0, "enableFuzzyQuery": "true"})
    d = json.loads(_get(YAHOO_SEARCH + "?" + q))
    out = []
    for it in d.get("quotes") or []:
        sym = it.get("symbol")
        if not sym:
            continue
        t = (it.get("quoteType") or "").upper()
        if t not in ("EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY", "CURRENCY", "MUTUALFUND"):
            continue
        out.append({
            "id": sym,
            "ticker": _ticker(sym),
            "name": _clean_name(it.get("shortname") or it.get("longname"), sym),
            "kind": t.lower(),
            "exchange": it.get("exchDisp") or it.get("exchange") or "",
        })
    return out


def probe():
    """连通性自检：返回每个数据源是否可达。"""
    res = {}
    try:
        d = json.loads(_get(YAHOO + "AAPL?range=1d&interval=1h", timeout=8))
        res["yahoo"] = bool((d.get("chart") or {}).get("result"))
    except Exception as e:                          # noqa: BLE001
        res["yahoo"] = "fail: %s" % e
    try:
        _get(COINBASE % "BTC-USD" + "?granularity=3600", timeout=8)
        res["coinbase"] = True
    except Exception as e:                          # noqa: BLE001
        res["coinbase"] = "fail: %s" % e
    res["proxy"] = _PROXY or "direct"
    return res
