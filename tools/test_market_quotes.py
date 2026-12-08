"""Offline Coinbase range, pagination and aggregate regressions."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import market


def utc(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp())


class CoinbaseQuotes(unittest.TestCase):
    # Leap day makes 1Y differ from an arbitrary fixed 365-day slice.
    now = utc("2024-02-29T00:00:21")

    def fetch(self, rng):
        calls, supplied = [], {}
        def get(url):
            p = urlsplit(url)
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
        self.assertEqual(quote["quote_ts"], max(supplied))
        self.assertEqual(quote["volume"], 2 * len(supplied))
        self.assertEqual((quote["low"], quote["high"]), (79,121))
        self.assertEqual(quote["price"], supplied[max(supplied)][4])
        self.assertLessEqual(len(quote["candles"]), 90)
        self.assertEqual(quote["candles"][0][0], min(supplied))
        self.assertEqual(quote["candles"][-1][0], max(supplied))
        self.assertEqual(quote["series"], [c[4] for c in quote["candles"]])
        return calls

    def test_all_ranges_boundaries_and_candle_values(self):
        starts = {"1D":"2024-02-28", "5D":"2024-02-24", "1M":"2024-01-29",
                  "6M":"2023-08-29", "1Y":"2023-02-28"}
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


if __name__ == "__main__":
    unittest.main()
