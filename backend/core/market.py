# -*- coding: utf-8 -*-
"""行情、历史 K 线及交易状态，保留数据源提供的时间和质量。"""

import concurrent.futures
import datetime as _dt
import gzip
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from . import market_providers as providers

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
YAHOO_SEARCH = "https://query2.finance.yahoo.com/v1/finance/search"
COINBASE = "https://api.exchange.coinbase.com/products/%s/candles"
COINBASE_TICKER = "https://api.exchange.coinbase.com/products/%s/ticker"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"

# 区间 → (Yahoo range, interval, 期望点数)
RANGES = {
    "1D": ("1d", "5m", 78),
    "5D": ("5d", "30m", 65),
    "30D": (None, "1d", 30),
    "1M": ("1mo", "1d", 22),
    "6M": ("6mo", "1d", 126),
    "1Y": ("1y", "1wk", 52),
}

# 代理候选：环境变量优先，其次系统代理（Clash Verge 默认 7897），最后直连
_PROXY = None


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


def _get(url, timeout=10, headers=None):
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
            for name, value in (headers or {}).items():
                req.add_unredirected_header(name, value)
            with _opener(p).open(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            _PROXY = p
            return raw.decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            last = "HTTP %d" % exc.code
            exc.close()
            # Do not retry upstream authentication, entitlement and rate-limit responses on other routes.
            if 400 <= exc.code < 500 and exc.code != 407:
                break
        except (OSError, ValueError) as exc:
            last = type(exc).__name__
    raise RuntimeError("market request failed: %s" % last)


# ---------------------------------------------------------------- 抓取

def _downsample(arr, limit=90):
    if len(arr) <= limit:
        return arr
    return [arr[i * (len(arr) - 1) // (limit - 1)] for i in range(limit)]


ALIAS = {"^GSPC": "SPX", "^IXIC": "IXIC", "^DJI": "DJI", "^RUT": "RUT", "^VIX": "VIX"}
_SUFFIX = (" Corporation", " Incorporated", " Company", " Limited", " Inc.", " Inc",
           " Corp.", " Corp", " Ltd.", " Ltd", " Co.", " PLC", " S.A.", " N.V.")


def _ticker(symbol):
    s = ALIAS.get(symbol, symbol)
    pair, kind = providers.pair(symbol)
    if kind in ("currency", "commodity"):
        return pair
    return s.replace("-USD", "").replace("=X", "").lstrip("^")


def _clean_name(name, symbol):
    n = name.strip() if isinstance(name, str) else ""
    for suf in _SUFFIX:
        if n.endswith(suf):
            n = n[: -len(suf)].strip()
            break
    if n.upper() in ("BITCOIN USD", "ETHEREUM USD", "SOLANA USD"):
        n = n.replace(" USD", "")
    return n or _ticker(symbol)


def _pack(symbol, rng, now, quote):
    quote = dict(quote)
    price = quote.get("price")
    prev = quote.get("prev")
    change = price - prev if price is not None and prev is not None else None
    candles = _downsample(quote.pop("candles", []))
    ticker = _ticker(symbol)
    tz = quote.get("tz") or ""
    base = {"id": symbol, "ticker": ticker, "kind": "equity", "name": ticker,
            "currency": "USD", "exchange": "", "tz": "", "tz_offset": providers.tz_offset(tz, now),
            "high": None, "low": None, "volume": None,
            "price": None, "prev": None, "quote_ts": None, "state": "UNKNOWN",
            "state_verified": False, "quality": "unknown", "source": "", "stale": False}
    base.update(quote, range=rng, candles=candles, series=[bar[4] for bar in candles], updated=now)
    base["name"] = _clean_name(base["name"], symbol)
    base["chg"] = change
    base["pct"] = round(change / prev * 100, 3) if change is not None else None
    return base


def _yahoo_state(meta, kind, now):
    if kind == "cryptocurrency":
        return "24H"
    state = meta.get("marketState")
    if state in ("REGULAR", "PRE", "POST", "CLOSED"):
        return state
    periods = meta.get("currentTradingPeriod") or {}
    for key, label in (("pre", "PRE"), ("regular", "REGULAR"), ("post", "POST")):
        period = periods.get(key) or {}
        begin = providers.positive(period.get("start"))
        end = providers.positive(period.get("end"))
        if begin is not None and end is not None and begin <= now < end:
            return label
    return "UNKNOWN"


def _yahoo(symbol, rng="1D"):
    now = int(time.time())
    yrange, interval, _ = RANGES[rng]
    intraday = interval in ("5m", "30m")
    params = {"interval": interval, "includePrePost": str(intraday).lower()}
    start = providers.range_start(rng, now) if rng == "30D" else None
    if start is None:
        params["range"] = yrange
    else:
        params.update(period1=start, period2=now)
    url = YAHOO + urllib.parse.quote(providers.yahoo_symbol(symbol), safe="") + "?" + urllib.parse.urlencode(params)
    d = json.loads(_get(url))
    res = (d.get("chart") or {}).get("result") or []
    if not res:
        raise RuntimeError("Yahoo has no result for this symbol")
    r = res[0]
    meta = r["meta"]
    q1 = (r.get("indicators", {}).get("quote") or [{}])[0]
    columns = [q1.get(key) or [] for key in ("open", "high", "low", "close", "volume")]
    rows = {}
    for i, raw in enumerate(r.get("timestamp") or []):
        stamp = providers.epoch(raw, now)
        if stamp is None or stamp > now or (start is not None and stamp < start):
            continue
        values = [providers.number(col[i]) if i < len(col) else None for col in columns]
        if all(values[pos] is not None and values[pos] > 0 for pos in range(4)):
            rows[stamp] = [stamp, *values]
    candles = [rows[stamp] for stamp in sorted(rows)]

    observed = int(time.time())
    price = providers.positive(meta.get("regularMarketPrice"))
    stamp = providers.epoch(meta.get("regularMarketTime"), observed) if price is not None else None
    for session in ("preMarket", "postMarket"):
        session_stamp = providers.epoch(meta.get(session + "Time"), observed)
        session_price = providers.positive(meta.get(session + "Price"))
        if session_stamp and session_price is not None and (stamp is None or session_stamp > stamp):
            price, stamp = session_price, session_stamp
    if candles and (price is None or (intraday and (stamp is None or candles[-1][0] > stamp))):
        price, stamp = candles[-1][4], candles[-1][0]
    if price is None:
        raise RuntimeError("Yahoo has no quote or candles for this symbol")
    prev = providers.positive(meta.get("previousClose"))
    if prev is None and rng == "1D":
        prev = providers.positive(meta.get("chartPreviousClose"))
    if prev is None and rng != "1D":
        # chartPreviousClose on a long window is the close before that window.
        # Use a complete short-window quote to keep the latest price and change paired.
        try:
            latest = _yahoo(symbol, "1D")
        except (OSError, RuntimeError, TypeError, ValueError, AttributeError, KeyError):
            latest = None
        if latest and latest["prev"] is not None and (stamp is None or (latest["quote_ts"] or 0) >= stamp):
            return _pack(symbol, rng, latest["updated"], {**latest, "candles": candles})
    _, known_kind = providers.pair(symbol)
    kind = known_kind or str(meta.get("instrumentType") or "EQUITY").lower()
    delay = providers.positive(meta.get("exchangeDataDelayedBy"))
    return _pack(symbol, rng, observed, {
        "price": price, "prev": prev, "quote_ts": stamp, "kind": kind,
        "name": "Gold Spot / US Dollar" if symbol == "XAU/USD" else meta.get("shortName") or meta.get("longName"),
        "currency": meta.get("currency") or "USD",
        "exchange": meta.get("fullExchangeName") or meta.get("exchangeName") or "",
        "tz": meta.get("exchangeTimezoneName") or "", "tz_offset": meta.get("gmtoffset"),
        "high": providers.positive(meta.get("regularMarketDayHigh")),
        "low": providers.positive(meta.get("regularMarketDayLow")),
        "volume": providers.number(meta.get("regularMarketVolume")),
        "state": _yahoo_state(meta, kind, observed), "source": "yahoo",
        "quality": "delayed" if delay and stamp else "unknown", "candles": candles,
    })


def _coinbase(symbol, rng="1D"):
    """加密兜底：Coinbase 官方公共行情。"""
    gran = {"1D": 300, "5D": 3600, "30D": 86400, "1M": 21600, "6M": 86400, "1Y": 86400}[rng]
    end = int(time.time())
    start = providers.range_start(rng, end)
    # Exclude the partial bucket straddling the left edge of the requested period.
    first = ((start + gran - 1) // gran) * gran
    by_time = {}
    # Sharing the page boundary works with inclusive or exclusive API ends.
    # Even an inclusive response contains at most 300 bucket starts.
    product = urllib.parse.quote(symbol, safe="")
    for begin in range(first, end + 1, 299 * gran):
        stop = min(begin + 299 * gran, end + 1)
        query = urllib.parse.urlencode({
            "granularity": gran,
            "start": _dt.datetime.fromtimestamp(begin, _dt.timezone.utc).isoformat(),
            "end": _dt.datetime.fromtimestamp(max(begin + 1, min(stop, end)), _dt.timezone.utc).isoformat(),
        })
        page = json.loads(_get(COINBASE % product + "?" + query))
        if not isinstance(page, list):
            raise RuntimeError("invalid Coinbase candle response")
        for row in page:
            if not isinstance(row, list) or len(row) < 6:
                continue
            ts = providers.epoch(row[0], end)
            prices = [providers.positive(row[i]) for i in (3, 2, 1, 4)]
            if ts is not None and begin <= ts < stop and all(price is not None for price in prices):
                by_time[ts] = [ts, *prices, providers.number(row[5])]
    candles = [by_time[ts] for ts in sorted(by_time)]
    if not candles:
        raise RuntimeError("empty candles")
    stamp, price, quality = candles[-1][0], candles[-1][4], "unknown"
    try:
        last = json.loads(_get(COINBASE_TICKER % product))
    except (OSError, RuntimeError, ValueError):
        last = {}
    observed = int(time.time())
    if isinstance(last, dict):
        trade_stamp = providers.iso_epoch(last.get("time"), observed)
        trade_price = providers.positive(last.get("price"))
        if trade_stamp and trade_stamp >= stamp and trade_price is not None:
            stamp, price = trade_stamp, trade_price
            quality = providers.quote_quality("realtime", stamp, observed, True)
    volumes = [bar[5] for bar in candles if bar[5] is not None]
    return _pack(symbol, rng, observed, {
        "kind": "cryptocurrency", "currency": symbol.rsplit("-", 1)[-1],
        "exchange": "Coinbase", "tz": "UTC", "price": price,
        "high": max(c[2] for c in candles), "low": min(c[3] for c in candles),
        "volume": sum(volumes) if volumes else None, "quote_ts": stamp,
        "state": "24H", "source": "coinbase", "quality": quality, "candles": candles,
    })


def fetch(symbol, rng="1D"):
    symbol = providers.normalize_symbol(symbol)
    if not symbol:
        raise ValueError("invalid market symbol")
    rng = rng if isinstance(rng, str) and rng in RANGES else "1D"
    now = int(time.time())
    for provider in (providers.massive, providers.twelve_data):
        try:
            quote = provider(_get, symbol, rng, now)
            if quote is not None:
                return _pack(symbol, rng, int(time.time()), quote)
        except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
            # Keep this independent of provider bodies and authentication details.
            pass
    try:
        return _yahoo(symbol, rng)
    except (OSError, RuntimeError, TypeError, ValueError, AttributeError, KeyError):
        try:
            if symbol == "XAU/USD":
                return _pack(symbol, rng, now, providers.gold_api(_get, now))
            if providers.pair(symbol)[1] == "cryptocurrency":
                return _coinbase(symbol, rng)
        except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
            pass
    raise RuntimeError("no usable quote for %s" % symbol)


# ---------------------------------------------------------------- 对外

def normalize_watchlist(items, *, limit=5):
    if not isinstance(items, (list, tuple)):
        return []
    out = []
    seen = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        sid = providers.normalize_symbol(it.get("id"))
        if not sid or sid in seen:
            continue
        name, kind = it.get("name"), it.get("kind")
        seen.add(sid)
        out.append({"id": sid, "name": (name.strip() if isinstance(name, str) else "") or sid,
                    "kind": providers.pair(sid)[1] or
                            (kind.strip().lower() if isinstance(kind, str) else "") or "equity"})
        if limit is not None and len(out) >= limit:
            break
    return out


def refresh(watch, rng, previous=None):
    """Fetch a snapshot for one device; only reuse prices from the same range."""
    rng = rng if isinstance(rng, str) and rng in RANGES else "1D"
    watch = normalize_watchlist(watch, limit=None)
    previous = previous or {}
    cache = {providers.normalize_symbol(s.get("id")): s for s in previous.get("symbols", [])
             if isinstance(s, dict) and previous.get("range") == rng}
    if not watch:
        return {"symbols": [], "updated": int(time.time()), "range": rng, "ok": 0, "failed": 0}
    got, failed = [], 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fetch, w["id"], rng): w for w in watch}
        for fu in concurrent.futures.as_completed(futs):
            w = futs[fu]
            try:
                d = fu.result()
                if not d.get("name") or d["name"] in (d["id"], d.get("ticker")):
                    d["name"] = w.get("name") or d["id"]
                got.append(d)
            except Exception as e:                  # noqa: BLE001
                failed += 1
                old = cache.get(w["id"])
                if old:
                    got.append(dict(old, id=w["id"], stale=True, state_verified=False, range=rng))
                print("[market] %s unavailable (%s)" % (w["id"], type(e).__name__))

    order = {w["id"]: i for i, w in enumerate(watch)}
    got.sort(key=lambda x: order.get(x["id"], 99))
    return {"symbols": got, "updated": int(time.time()), "range": rng,
            "ok": sum(not s.get("stale") for s in got), "failed": failed}


def search_stock(kw):
    """按代码或公司名搜索（美股优先，也覆盖 ETF / 指数 / 加密）。"""
    if not isinstance(kw, str) or not kw.strip():
        return []
    alias = {"黄金": "XAU/USD", "现货黄金": "XAU/USD", "GOLD SPOT": "XAU/USD"}
    direct = alias.get(kw.strip().upper()) or providers.normalize_symbol(kw)
    pair, kind = providers.pair(direct)
    if kind in ("currency", "commodity"):
        return [{"id": direct, "ticker": pair, "kind": kind, "exchange": "",
                 "name": "Gold Spot / US Dollar" if kind == "commodity" else pair}]
    q = urllib.parse.urlencode({"q": kw, "quotesCount": 8, "newsCount": 0,
                                "listsCount": 0, "enableFuzzyQuery": "true"})
    d = json.loads(_get(YAHOO_SEARCH + "?" + q))
    out = []
    for it in d.get("quotes") or []:
        sym = providers.normalize_symbol(it.get("symbol"))
        if not sym:
            continue
        t = (it.get("quoteType") or "").upper()
        if t not in ("EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY", "CURRENCY", "MUTUALFUND", "FUTURE"):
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
    if _PROXY:
        proxy = urllib.parse.urlsplit(_PROXY)
        res["proxy"] = proxy.scheme + "://" + proxy.netloc.rsplit("@", 1)[-1]
    else:
        res["proxy"] = "direct"
    return res
