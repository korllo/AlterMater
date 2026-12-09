"""U.S. NWS alert regions, county catalog and active alerts."""
from datetime import datetime
from functools import lru_cache
import json
import os
import re
import time
import urllib.parse
import urllib.request

UA = "AlterMater/1.0 (ops@meenova.cn)"
BASE = "https://api.weather.gov"
RANK = {"Extreme": 4, "Severe": 3, "Moderate": 2, "Minor": 1, "Unknown": 0}
STATES = dict(line.split(" ", 1) for line in """AK Alaska
AL Alabama
AR Arkansas
AZ Arizona
CA California
CO Colorado
CT Connecticut
DC District of Columbia
DE Delaware
FL Florida
GA Georgia
HI Hawaii
IA Iowa
ID Idaho
IL Illinois
IN Indiana
KS Kansas
KY Kentucky
LA Louisiana
MA Massachusetts
MD Maryland
ME Maine
MI Michigan
MN Minnesota
MO Missouri
MS Mississippi
MT Montana
NC North Carolina
ND North Dakota
NE Nebraska
NH New Hampshire
NJ New Jersey
NM New Mexico
NV Nevada
NY New York
OH Ohio
OK Oklahoma
OR Oregon
PA Pennsylvania
RI Rhode Island
SC South Carolina
SD South Dakota
TN Tennessee
TX Texas
UT Utah
VA Virginia
VT Vermont
WA Washington
WI Wisconsin
WV West Virginia
WY Wyoming""".splitlines())

def _get(url, timeout=10):
    proxies = [os.environ.get(k) for k in ("TFX1_PROXY", "MARKET_PROXY", "HTTPS_PROXY", "https_proxy")]
    proxies = [p for p in proxies if p and "127.0.0.1:7812" not in p]
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/geo+json"})
    for proxy in dict.fromkeys(proxies + ["http://127.0.0.1:18081", None]):
        if proxy and "://" not in proxy:
            proxy = "http://" + proxy
        handler = urllib.request.ProxyHandler({"https": proxy} if proxy else {})
        try:
            with urllib.request.build_opener(handler).open(req, timeout=timeout) as res:
                return json.load(res)
        except (ValueError, OSError) as exc:
            last = exc
    raise RuntimeError("The National Weather Service is temporarily unavailable.") from last


def _features(path):
    url = BASE + path
    visited = set()
    while url:
        if not url.startswith(BASE + "/") or url in visited:
            raise RuntimeError("The NWS returned an invalid pagination link.")
        visited.add(url)
        page = _get(url)
        if not isinstance(page, dict) or not isinstance(page.get("features"), list):
            raise RuntimeError("The NWS returned an unexpected response.")
        yield from page["features"]
        url = (page.get("pagination") or {}).get("next")


@lru_cache(maxsize=128)
def _counties(state, day):
    counties = {}
    for f in _features("/zones/county?area=" + state):
        props = f["properties"]
        code = props["id"]
        if re.fullmatch(state + r"C[0-9]{3}", code):
            counties[code] = props["name"]
    return dict(sorted(counties.items(), key=lambda item: item[1]))


def counties(state):
    if not isinstance(state, str) or state not in STATES:
        raise ValueError("Select a valid U.S. state.")
    return _counties(state, int(time.time()) // 86400)


def preference(body):
    if body.get("mode") == "auto":
        return {"mode": "auto"}
    state, county = body.get("state"), body.get("county", "")
    if body.get("mode") != "manual" or not isinstance(state, str) or state not in STATES:
        raise ValueError("Select a valid alert region.")
    if not isinstance(county, str) or (county and not re.fullmatch(state + r"C[0-9]{3}", county)):
        raise ValueError("Select a county in the chosen state.")
    pref = {"mode": "manual", "state": state}
    if county:
        name = counties(state).get(county)
        if not name:
            raise ValueError("The county isn't listed in the NWS directory for this state.")
        pref.update(county=county, name=name)
    return pref


def target(device):
    pref = device["alert_region"]
    if pref["mode"] == "manual":
        return ("zone", pref["county"]) if pref.get("county") else ("area", pref["state"])
    loc = device["location"]
    if loc.get("cc", "").upper() in ("US", "PR", "GU", "VI", "AS", "MP") and loc.get("lat") and loc.get("lon"):
        return ("point", "%.4f,%.4f" % (float(loc["lat"]), float(loc["lon"])))
    return None


def _short(text, limit):
    return " ".join((text or "").split())[:limit]


def expired(iso, now):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() <= now
    except (ValueError, AttributeError):
        return False


@lru_cache(maxsize=128)
def _active(region, bucket):
    items = {}
    for f in _features("/alerts/active?" + urllib.parse.urlencode([region]) + "&status=actual"):
        p = f["properties"]
        ident = p.get("id") or f.get("id")
        if ident and p.get("messageType") != "Cancel":
            items[ident] = {"id": ident, "event": p.get("event") or "",
                            "severity": p.get("severity") or "Unknown", "urgency": p.get("urgency") or "",
                            "headline": _short(p.get("headline") or p.get("event"), 120),
                            "area": _short(p.get("areaDesc"), 100),
                            "ends": p.get("ends") or p.get("expires") or "",
                            "expires": p.get("expires") or ""}
    return sorted(items.values(), key=lambda item: RANK.get(item["severity"], 0), reverse=True)


def fetch(region):
    now = int(time.time())
    items = [item for item in _active(region, now // 30)
             if not expired(item["ends"], now) and not expired(item["expires"], now)] if region else []
    return {"ok": True, "items": items, "top": items[0] if items else None, "updated": now}


def summarize(res):
    item = res["top"]
    if item:
        return {"event": item["event"][:28], "severity": item["severity"], "headline": item["headline"][:90],
                "ends": item["ends"], "expires": item["expires"], "area": item["area"], "count": len(res["items"])}
