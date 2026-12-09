"""Offline provider, range and data-quality regressions for market snapshots."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import market, market_providers


def utc(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp())


class CoinbaseQuotes(unittest.TestCase):
    # Leap day makes 1Y differ from an arbitrary fixed 365-day slice.
    now = utc("2024-02-29T00:00:21")

    def fetch(self, rng, live_trade=False):
        calls, supplied = [], {}
        def get(url):
            p = urlsplit(url)
            if p.path == "/products/BTC-USD/ticker":
                if live_trade:
                    return json.dumps({"price": "105.77", "time": "2024-02-29T00:00:10Z"})
                raise RuntimeError("ticker unavailable")
            self.assertEqual(p.path, "/products/BTC-USD/candles")
            args = parse_qs(p.query)
            gran = int(args["granularity"][0])
            start, end = [int(datetime.fromisoformat(args[k][0]).timestamp()) for k in ("start", "end")]
            calls.append((start, end, gran))
            times = list(range(start, end + 1, gran))
            self.assertLessEqual(len(times), 300)
            batch = []
            for ts in times:
                # Repeated closing prices must not disconnect the chart's final
                # sample from the last candle when downsampling.
                close = 101 if ts//gran % 3 else 102
                row = [ts, 79, 121, 100, close, 2]
                supplied[ts] = row
                batch.append(row)
            # Coinbase can return candles preceding start. Emulate backward
            # order, duplicates and records outside both page boundaries.
            return json.dumps([[times[-1]+gran, -999, 999, 0, 0, 1000],
                               *reversed(batch), batch[0], [start-gran, -999, 999, 0, 0, 1000]])
        with patch.object(market.time, "time", return_value=self.now), patch.object(market,"_get",side_effect=get):
            quote = market._coinbase("BTC-USD", rng)
        self.assertEqual(quote["quote_ts"], utc("2024-02-29T00:00:10") if live_trade else max(supplied))
        self.assertEqual(quote["volume"], 2 * len(supplied))
        self.assertEqual((quote["low"], quote["high"]), (79,121))
        self.assertEqual(quote["price"], 105.77 if live_trade else supplied[max(supplied)][4])
        self.assertEqual(quote["quality"], "realtime" if live_trade else "unknown")
        self.assertIsNone(quote["prev"])
        self.assertLessEqual(len(quote["candles"]), 90)
        self.assertEqual(quote["candles"][0][0], min(supplied))
        self.assertEqual(quote["candles"][-1][0], max(supplied))
        self.assertEqual(quote["series"], [c[4] for c in quote["candles"]])
        return calls

    def test_all_ranges_boundaries_and_candle_values(self):
        starts = {"1D":"2024-02-28", "5D":"2024-02-24", "1M":"2024-01-29",
                  "30D":"2024-01-30", "6M":"2023-08-29", "1Y":"2023-02-28"}
        for rng, date in starts.items():
            with self.subTest(rng=rng):
                calls = self.fetch(rng)
                start, _, gran = calls[0]
                self.assertEqual(start, utc(date) + gran)
                self.assertEqual(calls[-1][1], self.now)
                self.assertEqual(len(calls), 2 if rng=="1Y" else 1)
                for left,right in zip(calls,calls[1:]):
                    self.assertEqual(left[1],right[0])

    def test_partial_year_failure_reuses_only_same_range_stale(self):
        watch = [{"id":"BTC-USD","name":"Bitcoin"}]
        old = {"range":"1Y","symbols":[{"id":"BTC-USD","price":705.0,"range":"1Y","stale":False}]}
        # A working first page must not be advertised as a complete fresh year.
        def get(url):
            begin = datetime.fromisoformat(parse_qs(urlsplit(url).query)["start"][0])
            if begin.month != 3:
                raise RuntimeError("disconnected")
            return json.dumps([[int(begin.timestamp()), 10, 12, 11, 12, 5]])
        with patch.object(market.time, "time", return_value=self.now), \
             patch.object(market, "_yahoo", side_effect=RuntimeError("unavailable")), \
             patch.object(market, "_get", side_effect=get):
            snap = market.refresh(watch,"1Y",old)
        self.assertEqual((snap["ok"],snap["failed"]), (0,1))
        self.assertTrue(snap["symbols"][0]["stale"])
        self.assertEqual(snap["symbols"][0]["price"],705.0)
        self.assertFalse(old["symbols"][0]["stale"])

    def test_downsample_duplicate_last_close(self):
        values = [3] * 95 + [2, 1, 2, 1, 3]
        self.assertEqual(market._downsample(values)[-1], values[-1])

    def test_latest_trade_is_used_without_treating_candle_as_a_trade(self):
        self.fetch("30D", live_trade=True)


class MarketProviders(unittest.TestCase):
    now = utc("2026-12-09T02:05:00")

    def test_spot_gold_fallback_does_not_fabricate_history(self):
        payload = json.dumps({"symbol": "XAU", "currency": "USD", "price": 4000.25,
                              "updatedAt": "2026-12-09T02:04:58Z"})
        with patch.dict(os.environ, {}, clear=True), patch.object(market.time, "time", return_value=self.now), \
             patch.object(market, "_yahoo", side_effect=RuntimeError("unavailable")), \
             patch.object(market_providers, "_GOLD_CACHE", None), patch.object(market, "_get", return_value=payload) as get:
            quote = market.fetch("XAU/USD", "30D")
            market.fetch("XAUUSD=X", "1D")
        get.assert_called_once_with("https://api.gold-api.com/price/XAU", timeout=5)
        self.assertEqual((quote["source"], quote["price"], quote["quality"]), ("gold_api", 4000.25, "unknown"))
        self.assertEqual(quote["quote_ts"], self.now - 2)
        self.assertEqual(quote["candles"], [])
        self.assertIsNone(quote["pct"])

    def get_yahoo(self, url):
        args = parse_qs(urlsplit(url).query)
        if args.get("range") == ["1d"]:
            raise RuntimeError("The 1D quote is temporarily unavailable")
        self.assertEqual(args["period1"], [str(self.now - 30 * 86400)])
        self.assertEqual(args["period2"], [str(self.now)])
        self.assertNotIn("range", args)
        return json.dumps({"chart": {"result": [{
            "meta": {"marketState": "CLOSED", "regularMarketPrice": 144.5,
                     "chartPreviousClose": 111.0},
            "timestamp": [self.now - 31 * 86400, self.now - 29 * 86400, self.now - 86400],
            "indicators": {"quote": [{"open": [1, 10, 11], "high": [2, 12, 14],
                                      "low": [1, 8, 9], "close": [1, 11, 13], "volume": [1]}]},
        }]}})

    def test_yahoo_30d_does_not_invent_trade_time_or_previous_close(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(market.time, "time", return_value=self.now), \
             patch.object(market, "_get", side_effect=self.get_yahoo):
            result = market.fetch("NVDA", "30D")
        self.assertEqual(result["price"], 144.5)
        self.assertEqual(result["series"], [11, 13])
        self.assertFalse(result["state_verified"])
        self.assertEqual(result["quality"], "unknown")
        self.assertIsNone(result["quote_ts"])
        self.assertIsNone(result["prev"])
        self.assertIsNone(result["pct"])

    def test_yahoo_30d_preserves_the_latest_intraday_quote_and_change(self):
        def get(url):
            if parse_qs(urlsplit(url).query).get("range") != ["1d"]:
                return self.get_yahoo(url)
            return json.dumps({"chart": {"result": [{"meta": {
                "regularMarketPrice": 150, "regularMarketTime": self.now - 60,
                "chartPreviousClose": 125,
            }}]}})
        with patch.dict(os.environ, {}, clear=True), patch.object(market.time, "time", return_value=self.now), \
             patch.object(market, "_get", side_effect=get):
            result = market.fetch("NVDA", "30D")
        self.assertEqual((result["price"], result["pct"], result["series"]), (150, 20, [11, 13]))

    def test_massive_uses_authoritative_state_and_timed_extended_trade(self):
        for flags, expected in (({"overnight": True}, "OVERNIGHT"), ({"earlyHours": True}, "PRE"),
                                ({"afterHours": True}, "POST"), ({"market": "open"}, "REGULAR"),
                                ({"market": "closed"}, "CLOSED")):
            with self.subTest(state=expected):
                def get(url, *, timeout, headers):
                    path = urlsplit(url).path
                    self.assertEqual(headers, {"Authorization": "Bearer test-massive-key"})
                    self.assertNotIn("test-massive-key", url)
                    if path == "/v1/marketstatus/now":
                        return json.dumps({"serverTime": "2026-12-09T02:05:00Z", **flags})
                    if path.startswith("/v2/aggs/ticker/NVDA/range/"):
                        return json.dumps({"results": [{"t": (self.now - 600) * 1000,
                                                        "o": 145, "h": 150, "l": 143, "c": 146, "v": 100}]})
                    self.assertTrue(path.endswith("/tickers/NVDA"))
                    return json.dumps({"ticker": {"lastTrade": {"p": 149, "t": (self.now - 10) * 10**9},
                                                  "prevDay": {"c": 141}}})

                settings = {market_providers.MASSIVE_KEY: "test-massive-key",
                            "ALTERMATER_MASSIVE_QUOTE_QUALITY": "realtime"}
                with patch.dict(os.environ, settings, clear=True), \
                     patch.object(market.time, "time", return_value=self.now), \
                     patch.object(market_providers, "_STATUS_CACHE", None), patch.object(market, "_get", side_effect=get):
                    result = market.fetch("NVDA", "1D")
                self.assertEqual((result["source"], result["state"], result["quality"]), ("massive", expected, "realtime"))
                self.assertTrue(result["state_verified"])
                self.assertEqual((result["price"], result["prev"], result["quote_ts"]), (149, 141, self.now - 10))

    def test_massive_delayed_response_and_old_closed_status_override_assumptions(self):
        def get(url, *, timeout, headers):
            path = urlsplit(url).path
            if path == "/v1/marketstatus/now":
                return json.dumps({"market": "closed", "serverTime": "2026-12-09T00:05:00Z"})
            if path.startswith("/v2/aggs/ticker/NVDA/range/"):
                return json.dumps({"status": "DELAYED", "results": [{"t": (self.now - 1200) * 1000,
                                  "o": 145, "h": 150, "l": 143, "c": 146, "v": 100}]})
            return json.dumps({"status": "OK", "ticker": {"lastTrade": {"p": 150, "t": (self.now - 3) * 10**9}}})

        settings = {market_providers.MASSIVE_KEY: "test-massive-key", "ALTERMATER_MASSIVE_QUOTE_QUALITY": "realtime"}
        with patch.dict(os.environ, settings, clear=True), patch.object(market.time, "time", return_value=self.now), \
             patch.object(market_providers, "_STATUS_CACHE", None), patch.object(market, "_get", side_effect=get):
            result = market.fetch("NVDA", "30D")
        self.assertFalse(result["state_verified"])
        self.assertEqual((result["state"], result["quality"]), ("UNKNOWN", "delayed"))

    def test_twelve_data_spot_gold_keeps_the_provider_pair_and_30d_boundary(self):
        def get(url, *, timeout, headers):
            req = urlsplit(url)
            args = parse_qs(req.query)
            self.assertEqual(headers, {"Authorization": "apikey test-twelve-key"})
            self.assertEqual(args["symbol"], ["XAU/USD"])
            if req.path == "/quote":
                return json.dumps({"close": "2990.54", "previous_close": "3001.25", "last_quote_at": self.now - 6,
                                   "is_market_open": True})
            self.assertEqual(req.path, "/time_series")
            self.assertEqual(args["interval"], ["8h"])
            self.assertEqual(args["start_date"], ["2026-11-09 02:05:00"])
            bar = {"open": "3002", "high": "3009", "low": "2999.23", "close": "3001.25"}
            return json.dumps({"values": [dict(bar, datetime="2026-12-08 16:00:00"),
                                          dict(bar, datetime="2026-11-09 00:00:00")]})

        with patch.dict(os.environ, {market_providers.TWELVE_KEY: "test-twelve-key"}, clear=True), \
             patch.object(market.time, "time", return_value=self.now), patch.object(market, "_get", side_effect=get):
            result = market.fetch("XAUUSD=X", "30D")
        self.assertEqual((result["id"], result["source"], result["kind"]), ("XAU/USD", "twelvedata", "commodity"))
        self.assertEqual((result["quality"], result["quote_ts"]), ("unknown", self.now - 6))
        self.assertTrue(result["state_verified"])
        self.assertEqual(result["candles"], [[utc("2026-12-08T16:00:00"), 3002, 3009, 2999.23, 3001.25, None]])

    def test_watchlist_keeps_first_five_unique_symbols_refresh_can_batch_more(self):
        watch = [None, {"id": 33}, {"id": "eur/usd", "name": []}, {"id": "EURUSD=X"},
                 {"id": " usd/jpy "}, {"id": "XAUUSD=X"}, {"id": "btc/usd"}, {"id": "AAPL"}, {"id": "NVDA"}]
        expected = ["EURUSD=X", "JPY=X", "XAU/USD", "BTC-USD", "AAPL", "NVDA"]
        self.assertEqual([item["id"] for item in market.normalize_watchlist(watch)], expected[:5])
        with patch.object(market, "fetch", side_effect=lambda symbol, rng: {"id": symbol, "range": rng}):
            snapshot = market.refresh(watch, "30D")
        self.assertEqual([item["id"] for item in snapshot["symbols"]], expected)


if __name__ == "__main__":
    unittest.main()
