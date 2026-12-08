"""Offline weather, state persistence and timezone regressions (no supplier calls)."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import geo, store, weather


def stamp(value):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()


def report():
    return {"current": {"temperature_2m": 0, "relative_humidity_2m": 0, "weather_code": 0,
                        "time": "2026-12-08T12:00"},
            "daily": {"temperature_2m_max": [0], "temperature_2m_min": [-8]}}


class WeatherStorage(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        store.configure(self.root)

    def setup_location(self):
        store.current()["location"].update(city="New York", cc="US", lat=40.7, lon=-74)

    def test_zero_and_missing_condition(self):
        self.setup_location()
        payload = report()
        with patch.object(weather, "_intl_get", return_value=payload):
            w = weather.refresh()
            self.assertEqual((w["temp"], w["high"], w["humidity"], w["text"]), (0, 0, 0, "Clear"))
            self.assertEqual(w["unit"], "F")
            self.assertIsNone(w["aqi"])
            del payload["current"]["weather_code"]
            self.assertEqual(weather.refresh()["text"], "")

    def test_incomplete_or_invalid_observation_preserves_last_good_sample(self):
        self.setup_location()
        with patch.object(weather, "_intl_get", return_value=report()):
            cached = weather.refresh()
        rev = store.current()["rev"]
        for area, field, invalid in [
            ("current", "temperature_2m", None), ("current", "temperature_2m", "invalid0"),
            ("current", "temperature_2m", 999), ("current", "relative_humidity_2m", False),
            ("current", "temperature_2m", float("nan")), ("daily", "temperature_2m_min", []),
            ("daily", "temperature_2m_max", [None]), ("daily", "temperature_2m_min", [50])]:
            bad = report()
            bad[area][field] = invalid
            with self.subTest(field=field, invalid=invalid), patch.object(weather, "_intl_get", return_value=bad):
                with self.assertRaises(RuntimeError):
                    weather.refresh()
                self.assertEqual(store.current()["weather"], cached)
                self.assertEqual(store.current()["rev"], rev)

    def test_weather_refresh_due_and_online_selection(self):
        self.assertFalse(weather.refresh_due(now=100))
        a, b = "02:00:00:00:00:01", "02:00:00:00:00:02"
        store.select_device(a)
        self.setup_location()
        store.current()["device"]["last_seen"] = 101
        self.assertTrue(weather.refresh_due(now=150))
        store.current()["weather"].update(city="New York", updated=101)
        self.assertFalse(weather.refresh_due(now=150))
        self.assertTrue(weather.refresh_due(now=1901))
        store.current()["location"]["city"] = "Boston"
        self.assertTrue(weather.refresh_due(now=150))
        store.select_device(b)
        store.current()["device"]["last_seen"] = 30
        self.assertEqual(store.online_device_ids(now=155), [a])

    def test_corruption_blocks_disk_replacement_and_partial_configure(self):
        store.save()
        path = Path(store.STATE_FILE)
        path.write_bytes(b'{"rev":')
        for operation in (store.save, lambda: store.configure(self.root), store.save):
            with self.assertRaises(store.StateFileError):
                operation()
            self.assertEqual(path.read_bytes(), b'{"rev":')
        with tempfile.TemporaryDirectory() as other:
            path2 = Path(other, "device-states", "020000000001.json")
            path2.parent.mkdir()
            path2.write_bytes(b"[]")
            with self.assertRaises(store.StateFileError):
                store.configure(other)
            self.assertEqual(Path(store.STATE_FILE), path)
            self.assertEqual(path2.read_bytes(), b"[]")
        path.write_text(json.dumps({"rev": 7, "location": {"source": "manual", "utc_offset": 3600}}))
        store.configure(self.root)
        self.assertEqual(store.current()["rev"], 7)
        self.assertFalse(geo.refresh_offset(store.current()["location"]))
        self.assertEqual(store.current()["location"]["utc_offset"], 3600)
        store.save()

    def test_late_created_device_file_is_not_claimed(self):
        store.select_device("02:00:00:00:00:01")
        mac = "02:00:00:00:00:02"
        secondary = self.root / "device-states" / "020000000002.json"
        secondary.parent.mkdir()
        secondary.write_text("broken")
        with self.assertRaises(store.StateFileError):
            store.select_device(mac)
        self.assertNotIn(mac, store.device_ids())
        self.assertEqual(secondary.read_text(), "broken")

    def test_failed_atomic_save_keeps_old_bytes(self):
        store.save()
        path = Path(store.STATE_FILE)
        before = path.read_bytes()
        store.current()["bad"] = float("nan")
        with self.assertRaises(ValueError):
            store.save()
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(list(path.parent.glob("*.tmp")))

    def test_fallback_dst_boundaries_and_fixed_offsets(self):
        with patch.dict(sys.modules, {"zoneinfo": None}):
            for date, hours in [("2026-03-08T06:59:59", -5), ("2026-03-08T07:00:00", -4),
                                ("2026-11-01T05:59:59", -4), ("2026-11-01T06:00:00", -5)]:
                self.assertEqual(geo._offset_of("America/New_York", stamp(date)), hours * 3600)
            self.assertEqual(geo._offset_of("America/Chicago",stamp("2026-11-01T07:00")), -6*3600)
            self.assertEqual(geo._offset_of("America/Mexico_City", stamp("2026-07-01T12:00")), -6*3600)
            self.assertEqual(geo._offset_of("America/Vancouver", stamp("2026-11-15T12:00")), -7*3600)
            loc = dict(tz_id="America/New_York", utc_offset=-18000, source="manual")
            self.assertTrue(geo.refresh_offset(loc, stamp("2026-07-01T12:00")))
            self.assertFalse(geo.refresh_offset(loc, stamp("2026-07-01T12:00")))
            fixed = dict(tz_id="", utc_offset=20700)
            self.assertFalse(geo.refresh_offset(fixed))
            self.assertEqual(fixed["utc_offset"], 20700)
            self.assertFalse(geo.refresh_offset(dict(tz_id="America/Unknown", utc_offset=-14400)))


if __name__ == "__main__":
    unittest.main()
