"""Saved watchlist presentation and the condition for a closed-market clock."""
import math

DEFAULT = {"chart": "line", "layout": "list", "clock_on_close": False, "primary_symbol": ""}
_CHOICES = {"chart": ("line", "area", "candles"), "layout": ("list", "detail")}
_STATUS_TTL = 90


def validate(settings, watchlist):
    if not isinstance(settings, dict) or settings.keys() - DEFAULT.keys():
        raise ValueError("Invalid market display settings.")
    result = {**DEFAULT, **settings}
    if any(result[key] not in choices for key, choices in _CHOICES.items()):
        raise ValueError("Choose a valid chart style and screen layout.")
    if type(result["clock_on_close"]) is not bool or not isinstance(result["primary_symbol"], str):
        raise ValueError("Invalid market clock settings.")
    if result["primary_symbol"] and result["primary_symbol"] not in {row["id"] for row in watchlist}:
        raise ValueError("Choose a primary symbol from the watchlist.")
    return result


def snapshot(state, watchlist):
    """Show current watchlist order and avoid using a different chart range."""
    market = state["market"]
    if market.get("range") != state["market_range"]:
        market = {"updated": 0, "range": state["market_range"]}
    quotes = {item["id"]: item for item in market.get("symbols", ())}
    return {**market, "symbols": [quotes.get(item["id"], {**item, "ticker": item["id"],
                                "price": None, "state": "UNKNOWN", "quality": "unknown", "stale": True})
                                for item in watchlist]}


def clock_active(settings, watchlist, market, now):
    updated = market.get("updated") or 0
    if not settings["clock_on_close"] or not watchlist or not 0 <= now - updated <= _STATUS_TTL:
        return False
    primary = settings["primary_symbol"] or watchlist[0]["id"]
    quote = next((item for item in market["symbols"] if item["id"] == primary), None)
    return bool(quote and quote.get("state") == "CLOSED"
                and 0 <= now - (quote.get("updated") or updated) <= _STATUS_TTL
                and quote.get("state_verified") is True and not quote.get("stale"))


def screen_candles(rows):
    valid = []
    for row in rows or ():
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            continue
        stamp, opened, high, low, close = row[:5]
        if not all(type(value) in (float, int) and math.isfinite(value)
                   for value in (stamp, opened, high, low, close)):
            continue
        if stamp > 0 and low <= min(opened, close) <= max(opened, close) <= high:
            valid.append([int(stamp), opened, high, low, close])
    if len(valid) <= 30:
        return valid
    # Each reduced candle still covers that entire interval's high and low.
    result = []
    for i in range(30):
        chunk = valid[i * len(valid) // 30:(i + 1) * len(valid) // 30]
        result.append([chunk[0][0], chunk[0][1], max(row[2] for row in chunk),
                       min(row[3] for row in chunk), chunk[-1][4]])
    return result
