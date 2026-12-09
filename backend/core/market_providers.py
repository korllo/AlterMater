"""Normalize optional Massive and Twelve Data feeds for the market service."""

import calendar
from datetime import datetime, timezone
import json
import math
import os
import re
import threading
import time
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


MASSIVE = "https://api.massive.com"
TWELVE_DATA = "https://api.twelvedata.com"
MASSIVE_KEY = "ALTERMATER_MASSIVE_API_KEY"
TWELVE_KEY = "ALTERMATER_TWELVE_DATA_API_KEY"
_FX = re.compile(r"[A-Z]{3}/[A-Z]{3}\Z")
_CRYPTO = re.compile(r"[A-Z0-9]{2,12}-(?:USD|USDC|USDT|EUR|GBP|BTC|ETH)\Z")
_US_STOCK = re.compile(r"[A-Z]{1,6}(?:[.-][AB])?\Z")
_SYMBOL = re.compile(r"[A-Z0-9^][A-Z0-9.^=/\-]{0,31}\Z")
_SHORT_FX = {"JPY", "CNY", "CNH", "CAD", "CHF", "HKD", "SGD", "INR", "KRW",
             "TWD", "MXN", "BRL", "SEK", "NOK", "DKK", "ZAR", "THB", "IDR"}
_FIAT = _SHORT_FX | {"USD", "EUR", "GBP", "AUD", "NZD", "AED", "ARS", "CLP", "COP", "CZK",
                     "EGP", "HUF", "ILS", "ISK", "MYR", "NGN", "PEN", "PHP", "PLN", "RUB",
                     "SAR", "TRY", "UAH", "VND"}
_MASSIVE_INTERVALS = {"1D": "5/minute", "5D": "30/minute", "30D": "1/day",
                      "1M": "1/day", "6M": "1/day", "1Y": "1/week"}
_TWELVE_INTERVALS = {"1D": "5min", "5D": "30min", "30D": "8h",
                     "1M": "1day", "6M": "1day", "1Y": "1week"}
_STATUS_LOCK = threading.Lock()
_STATUS_CACHE = None
_GOLD_LOCK = threading.Lock()
_GOLD_CACHE = None


def normalize_symbol(symbol):
    if not isinstance(symbol, str):
        return ""
    symbol = symbol.strip().upper()
    if not _SYMBOL.fullmatch(symbol):
        return ""
    if symbol in ("XAUUSD", "XAUUSD=X", "XAU/USD"):
        return "XAU/USD"
    raw = symbol.removesuffix("=X").replace("/", "")
    if len(raw) == 6 and raw[:3] in _FIAT and raw[3:] in _FIAT:
        base, counter = raw[:3], raw[3:]
        if base == "USD" and counter in _SHORT_FX:
            return counter + "=X"
        return base + counter + "=X"
    if "/" in symbol:
        crypto = symbol.replace("/", "-")
        if _CRYPTO.fullmatch(crypto):
            return crypto
        if _FX.fullmatch(symbol):
            return raw + "=X"
    if _US_STOCK.fullmatch(symbol):
        return symbol.replace(".", "-")
    return symbol


def yahoo_symbol(symbol):
    return "XAUUSD=X" if symbol == "XAU/USD" else symbol


def pair(symbol):
    if symbol == "XAU/USD":
        return symbol, "commodity"
    if symbol.endswith("=X"):
        raw = symbol[:-2]
        if len(raw) == 3 and raw.isalpha():
            return "USD/" + raw, "currency"
        if len(raw) == 6 and raw.isalpha():
            return raw[:3] + "/" + raw[3:], "currency"
    if _CRYPTO.fullmatch(symbol):
        return symbol.replace("-", "/"), "cryptocurrency"
    return None, None


def number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def positive(value):
    value = number(value)
    return value if value is not None and value > 0 else None


def epoch(value, now, divisor=1):
    if type(value) is int:
        seconds = value // divisor
    else:
        value = positive(value)
        if value is None:
            return None
        seconds = int(value / divisor)
    return seconds if 0 < seconds <= now + 5 else None


def iso_epoch(value, now, default_zone=None):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            if default_zone is None:
                return None
            dt = dt.replace(tzinfo=default_zone)
        return epoch(dt.timestamp(), now)
    except (ValueError, OverflowError, OSError):
        return None


def range_start(rng, end):
    days = {"1D": 1, "5D": 5, "30D": 30}.get(rng)
    if days is not None:
        return end - days * 86400
    now = datetime.fromtimestamp(end, timezone.utc)
    months = {"1M": 1, "6M": 6, "1Y": 12}[rng]
    year, month = divmod(now.year * 12 + now.month - 1 - months, 12)
    day = min(now.day, calendar.monthrange(year, month + 1)[1])
    return int(now.replace(year=year, month=month + 1, day=day).timestamp())


def _configured_quality(name):
    quality = os.environ.get(name, "").strip().lower()
    return quality if quality in ("realtime", "delayed", "eod") else "unknown"


def quote_quality(configured, stamp, now, live_timestamp):
    if stamp is None:
        return "unknown"
    if configured == "realtime":
        return "realtime" if live_timestamp and now - stamp <= 120 else "unknown"
    return configured


def gold_api(get, now):
    global _GOLD_CACHE
    # Price-only fallback. The provider requires a key for historical OHLC.
    with _GOLD_LOCK:
        if _GOLD_CACHE is None or time.monotonic() >= _GOLD_CACHE[0]:
            payload = json.loads(get("https://api.gold-api.com/price/XAU", timeout=5))
            price = positive(payload.get("price"))
            stamp = iso_epoch(payload.get("updatedAt"), now)
            if payload.get("symbol") != "XAU" or payload.get("currency") != "USD" or price is None or stamp is None:
                raise RuntimeError("Gold API has no usable spot quote")
            _GOLD_CACHE = (time.monotonic() + 30, price, stamp)
        _, price, stamp = _GOLD_CACHE
    return {"source": "gold_api", "price": price, "quote_ts": stamp, "currency": "USD",
            "kind": "commodity", "name": "Gold Spot / US Dollar", "stale": now - stamp > 120}


def _json(get, base, path, auth, params=None):
    url = base + path
    if params:
        url += "?" + urlencode(params)
    data = json.loads(get(url, headers={"Authorization": auth}, timeout=5))
    if not isinstance(data, dict) or str(data.get("status", "")).upper() in (
            "ERROR", "NOT_AUTHORIZED", "FORBIDDEN"):
        raise RuntimeError("provider rejected request")
    return data


def _massive_status(get, key, now):
    global _STATUS_CACHE
    with _STATUS_LOCK:
        mono = time.monotonic()
        cache = _STATUS_CACHE
        if cache and cache[0] == key and mono < cache[1]:
            return cache[2]
        try:
            payload = _json(get, MASSIVE, "/v1/marketstatus/now", "Bearer " + key)
        except (ValueError, OSError, RuntimeError):
            payload = {}
        server_time = iso_epoch(payload.get("serverTime"), now)
        state = "UNKNOWN"
        if server_time is not None and now - server_time <= 90:
            session_flags = (("overnight", "OVERNIGHT"), ("earlyHours", "PRE"), ("afterHours", "POST"))
            active = [session for flag, session in session_flags if payload.get(flag) is True]
            if len(active) == 1:
                state = active[0]
            elif not active:
                status = payload.get("market")
                if status == "open":
                    state = "REGULAR"
                elif status == "closed" and all(payload.get(flag) in (False, None) for flag, _ in session_flags):
                    state = "CLOSED"

        result = state, state != "UNKNOWN"
        _STATUS_CACHE = key, time.monotonic() + 10, result
        return result


def _massive_bars(get, auth, symbol, interval, start, end):
    path = f"/v2/aggs/ticker/{quote(symbol, safe='')}/range/{interval}/{start * 1000}/{end * 1000}"
    payload = _json(get, MASSIVE, path, auth, {"adjusted": "true", "sort": "asc", "limit": 5000})
    rows = {}
    for bar in payload.get("results") or []:
        if not isinstance(bar, dict):
            continue
        stamp = epoch(bar.get("t"), end, 1000)
        values = [positive(bar.get(field)) for field in ("o", "h", "l", "c")]
        if stamp is not None and start <= stamp <= end and all(v is not None for v in values):
            rows[stamp] = [stamp, *values, number(bar.get("v"))]
    return [rows[stamp] for stamp in sorted(rows)], payload.get("status") == "DELAYED"


def massive(get, symbol, rng, now):
    key = os.environ.get(MASSIVE_KEY, "").strip()
    if not key or not _US_STOCK.fullmatch(symbol):
        return None
    symbol = symbol.replace("-", ".")
    auth = "Bearer " + key
    configured = _configured_quality("ALTERMATER_MASSIVE_QUOTE_QUALITY")
    # Include up to a week to preserve the latest trading day during weekends and holidays.
    start = now - 7 * 86400 if rng == "1D" else range_start(rng, now)
    candles, delayed = _massive_bars(get, auth, symbol, _MASSIVE_INTERVALS[rng], start, now)
    if rng == "1D" and candles:
        candles = [bar for bar in candles if bar[0] > candles[-1][0] - 86400]

    ticker = {}
    if configured != "eod":
        try:
            path = "/v2/snapshot/locale/us/markets/stocks/tickers/" + quote(symbol, safe="")
            snapshot = _json(get, MASSIVE, path, auth)
            ticker = snapshot.get("ticker") or {}
            delayed = delayed or snapshot.get("status") == "DELAYED"
        except (ValueError, OSError, RuntimeError):
            # Stocks Basic can use aggregates and market status without snapshot access.
            pass
    trade = ticker.get("lastTrade") or {}
    minute = ticker.get("min") or {}
    day = ticker.get("day") or {}
    observed = int(time.time())
    trade_ts = epoch(trade.get("t"), observed, 1_000_000_000)
    minute_ts = epoch(minute.get("t"), observed, 1000)
    price = positive(trade.get("p")) if trade_ts else None
    stamp = trade_ts if price is not None else None
    intraday = stamp is not None
    if minute_ts and (stamp is None or minute_ts > stamp) and positive(minute.get("c")) is not None:
        price, stamp, intraday = positive(minute["c"]), minute_ts, True
    if candles and (stamp is None or (rng in ("1D", "5D") and candles[-1][0] > stamp)):
        stamp, price, intraday = candles[-1][0], candles[-1][4], False
    if price is None:
        raise RuntimeError("Massive has no quote or candles for this symbol")

    state, verified = _massive_status(get, key, int(time.time()))
    return {"source": "massive", "price": price, "quote_ts": stamp,
            "prev": positive((ticker.get("prevDay") or {}).get("c")),
            "high": positive(day.get("h")), "low": positive(day.get("l")),
            "volume": number(day.get("v")), "currency": "USD", "exchange": "",
            "tz": "America/New_York", "state": state, "state_verified": verified,
            "quality": quote_quality("delayed" if delayed else configured, stamp, observed, intraday),
            "candles": candles}


def _zone(name):
    if name in ("UTC", "Etc/UTC"):
        return timezone.utc
    try:
        return ZoneInfo(name) if name else None
    except ZoneInfoNotFoundError:
        return None


def twelve_data(get, symbol, rng, now):
    provider_symbol, kind = pair(symbol)
    key = os.environ.get(TWELVE_KEY, "").strip()
    if not key or not provider_symbol:
        return None
    auth = "apikey " + key
    configured = _configured_quality("ALTERMATER_TWELVE_DATA_QUOTE_QUALITY")
    interval = _TWELVE_INTERVALS[rng]
    default_zone = "Australia/Sydney" if kind in ("currency", "commodity") else "UTC"
    output_size = 300
    if interval in ("1day", "1week") and _zone(default_zone) is None:
        # Twelve Data can return UTC intraday bars without local IANA timezone data.
        interval, output_size = "8h", 1200
    intraday = interval not in ("1day", "1week")
    start = range_start(rng, now)
    start_date = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    args = {"symbol": provider_symbol, "interval": interval, "start_date": start_date,
            "timezone": "UTC", "outputsize": output_size, "dp": 11}
    history = _json(get, TWELVE_DATA, "/time_series", auth, args)
    meta = history.get("meta") or {}
    exchange_zone = meta.get("exchange_timezone") or default_zone
    zone = timezone.utc if intraday else _zone(exchange_zone)
    rows = {}
    for bar in history.get("values") or []:
        if not isinstance(bar, dict):
            continue
        stamp = iso_epoch(bar.get("datetime"), now, zone)
        values = [positive(bar.get(field)) for field in ("open", "high", "low", "close")]
        if stamp is not None and start <= stamp <= now and all(value is not None for value in values):
            rows[stamp] = [stamp, *values, number(bar.get("volume"))]
    candles = [rows[stamp] for stamp in sorted(rows)]

    query = {"symbol": provider_symbol}
    if configured == "eod":
        query["eod"] = "true"
    try:
        latest = _json(get, TWELVE_DATA, "/quote", auth, query)
    except (ValueError, OSError, RuntimeError):
        latest = {}
    observed = int(time.time())
    live_stamp = epoch(latest.get("last_quote_at"), observed)
    price = positive(latest.get("close"))
    stamp = live_stamp or epoch(latest.get("timestamp"), observed)
    if price is None and candles:
        price, stamp, live_stamp = candles[-1][4], candles[-1][0], None
    if price is None:
        raise RuntimeError("Twelve Data has no quote or candles for this symbol")
    is_open = latest.get("is_market_open")
    verified = isinstance(is_open, bool)
    if kind == "cryptocurrency":
        state = "24H"
        verified = False
    elif verified:
        state = "REGULAR" if is_open else "CLOSED"
    else:
        state = "UNKNOWN"

    return {"source": "twelvedata", "price": price, "quote_ts": stamp,
            "prev": positive(latest.get("previous_close")), "kind": kind,
            "high": positive(latest.get("high")), "low": positive(latest.get("low")),
            "volume": number(latest.get("volume")), "name": latest.get("name") or (
                "Gold Spot / US Dollar" if provider_symbol == "XAU/USD" else provider_symbol),
            "currency": provider_symbol.split("/", 1)[1],
            "exchange": latest.get("exchange") or meta.get("exchange") or "Twelve Data",
            "tz": exchange_zone, "state": state, "state_verified": verified,
            "quality": quote_quality(configured, stamp, observed, live_stamp is not None), "candles": candles}


def tz_offset(name, now):
    zone = _zone(name)
    if zone is None:
        return None
    return int(datetime.fromtimestamp(now, zone).utcoffset().total_seconds())
