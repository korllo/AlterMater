"""A0 hardening tests for isolated device runtime; synthetic data only."""
import concurrent.futures
import datetime
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core.device_runtime import DeviceRuntime


class RuntimeHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "runtime.sqlite3"

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX ownership/mode checks")
    def test_database_directory_db_and_wal_sidecars_are_private(self):
        runtime = DeviceRuntime(self.path)
        token = runtime.provision(1, 101)
        with runtime._tx() as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
            self.assertEqual(self.root.stat().st_uid, os.geteuid())
            self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)
            for candidate in (self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm")):
                self.assertTrue(candidate.exists(), str(candidate))
                st = candidate.stat()
                self.assertEqual(st.st_uid, os.geteuid(), str(candidate))
                self.assertEqual(stat.S_IMODE(st.st_mode), 0o600, str(candidate))
                self.assertEqual(st.st_nlink, 1, str(candidate))
        self.assertTrue(runtime.sync(101, token)["changed"])

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX symlink checks")
    def test_symlinked_parent_directory_fails_closed(self):
        real = self.root / "real"
        real.mkdir(mode=0o700)
        alias = self.root / "alias"
        alias.symlink_to(real, target_is_directory=True)
        with self.assertRaises(PermissionError):
            DeviceRuntime(alias / "runtime.sqlite3")

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX ownership checks")
    def test_wrong_directory_owner_fails_closed(self):
        uid = os.geteuid()
        with mock.patch("core.device_runtime.os.geteuid", return_value=uid + 1):
            with self.assertRaises(PermissionError):
                DeviceRuntime(self.path)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX permission checks")
    def test_existing_database_with_group_or_other_access_fails_closed(self):
        sqlite3.connect(self.path).close()
        os.chmod(self.path, 0o640)
        with self.assertRaises(PermissionError):
            DeviceRuntime(self.path)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX permission checks")
    def test_insecure_database_directory_fails_closed(self):
        os.chmod(self.root, 0o755)
        with self.assertRaises(PermissionError):
            DeviceRuntime(self.path)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX symlink checks")
    def test_database_symlink_fails_closed(self):
        target = self.root / "target.sqlite3"
        sqlite3.connect(target).close()
        link = self.root / "runtime.sqlite3"
        link.symlink_to(target)
        with self.assertRaises(PermissionError):
            DeviceRuntime(link)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX symlink checks")
    def test_symlinked_wal_sidecar_fails_closed(self):
        sqlite3.connect(self.path).close()
        os.chmod(self.path, 0o600)
        target = self.root / "outside"
        target.write_text("synthetic", encoding="utf-8")
        Path(str(self.path) + "-wal").symlink_to(target)
        with self.assertRaises(PermissionError):
            DeviceRuntime(self.path)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX permission checks")
    def test_existing_insecure_shm_sidecar_fails_closed(self):
        sqlite3.connect(self.path).close()
        os.chmod(self.path, 0o600)
        shm = Path(str(self.path) + "-shm")
        shm.write_bytes(b"synthetic")
        os.chmod(shm, 0o644)
        with self.assertRaises(PermissionError):
            DeviceRuntime(self.path)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX permission checks")
    def test_existing_insecure_wal_sidecar_fails_closed(self):
        sqlite3.connect(self.path).close()
        os.chmod(self.path, 0o600)
        wal = Path(str(self.path) + "-wal")
        wal.write_bytes(b"synthetic")
        os.chmod(wal, 0o644)
        with self.assertRaises(PermissionError):
            DeviceRuntime(self.path)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX hard-link checks")
    def test_hard_linked_database_fails_closed(self):
        sqlite3.connect(self.path).close()
        os.chmod(self.path, 0o600)
        alias = self.root / "alias.sqlite3"
        os.link(self.path, alias)
        with self.assertRaises(PermissionError):
            DeviceRuntime(self.path)

    def test_existing_candidate_rows_backfill_defaults_and_bump_revisions(self):
        runtime = DeviceRuntime(self.path)
        token = runtime.provision(1, 101)
        with runtime._tx() as db:
            db.execute(
                "UPDATE device_runtime SET state=?,market=?,rev=7,market_rev=9 WHERE device_id=101",
                ('{"face":"analog"}', '{"symbols":[]}'),
            )
        reopened = DeviceRuntime(self.path)
        owner = reopened.read_owner(1, 101)
        self.assertEqual(owner["rev"], 8)
        self.assertEqual(owner["market_rev"], 10)
        self.assertEqual(owner["state"]["locale"], "zh-CN")
        self.assertEqual(owner["state"]["pages"]["current"], "clock")
        sync = reopened.sync(101, token, rev=7)
        self.assertTrue(sync["changed"])
        self.assertEqual(sync["face"], "analog")
        self.assertIn("calendar", sync)
        market = reopened.market(101, token, rev=9)
        self.assertTrue(market["changed"])
        self.assertEqual(market["symbols"], [])

    def test_new_device_gets_complete_legacy_sync_and_market_defaults(self):
        runtime = DeviceRuntime(self.path)
        token = runtime.provision(
            1, 101, locale="en-US",
            location={"city": "Los Angeles", "tz_id": "America/Los_Angeles",
                      "utc_offset": -28800, "source": "manual"},
        )
        payload = runtime.sync(101, token)
        expected = {
            "rev", "changed", "server_time", "local", "locale", "time_format", "face",
            "location", "agent", "pages", "settings", "weather", "todos", "timers",
            "market_rev", "market_range", "alarm", "alert", "chime", "cmd", "i18n", "calendar",
        }
        self.assertTrue(expected <= set(payload))
        self.assertEqual(payload["locale"], "en-US")
        self.assertEqual(payload["face"], "flip")
        self.assertEqual(payload["time_format"], "24h")
        self.assertEqual(payload["agent"]["state"], "idle")
        self.assertEqual(payload["pages"]["current"], "clock")
        self.assertEqual(payload["settings"]["brightness"], 60)
        self.assertEqual(payload["todos"], [])
        self.assertEqual(payload["timers"], [])
        self.assertIsNone(payload["alarm"])
        self.assertEqual(payload["chime"], {"enabled": False, "volume": 60})
        self.assertEqual(payload["i18n"]["locale"], "en-US")
        self.assertEqual(payload["i18n"]["states"]["idle"], "IDLE")
        self.assertEqual(len(payload["i18n"]["weekdays"]), 7)
        self.assertEqual(len(payload["i18n"]["months"]), 12)
        local = datetime.datetime.fromtimestamp(
            payload["server_time"], datetime.timezone.utc
        ) + datetime.timedelta(seconds=-28800)
        self.assertEqual((payload["local"]["year"], payload["local"]["month"], payload["local"]["day"]),
                         (local.year, local.month, local.day))
        self.assertEqual(payload["local"]["utc_offset"], -28800)
        self.assertEqual(payload["calendar"]["year"], local.year)
        self.assertEqual(payload["calendar"]["month"], local.month)
        self.assertEqual(len(payload["calendar"]["rows"][0]), 7)
        if local.month == 12:
            next_month = datetime.date(local.year + 1, 1, 1)
        else:
            next_month = datetime.date(local.year, local.month + 1, 1)
        days = (next_month - datetime.date(local.year, local.month, 1)).days
        self.assertEqual(sorted(n for row in payload["calendar"]["rows"] for n in row if n),
                         list(range(1, days + 1)))
        market = runtime.market(101, token)
        self.assertEqual(market["symbols"], [])
        self.assertEqual(market["range"], "1D")
        self.assertEqual(market["rev"], 0)
        state = runtime.read_owner(1, 101)["state"]
        self.assertEqual(state["alarms"], [])
        self.assertEqual(state["market_range"], "1D")

    def test_timezone_locale_and_calendar_are_independent_per_device(self):
        runtime = DeviceRuntime(self.path)
        a = runtime.provision(1, 101, locale="zh-CN",
                              location={"city": "Shanghai", "utc_offset": 28800})
        b = runtime.provision(1, 202, locale="en-US",
                              location={"city": "Los Angeles", "utc_offset": -28800})
        pa, pb = runtime.sync(101, a), runtime.sync(202, b)
        self.assertEqual(pa["location"]["city"], "Shanghai")
        self.assertEqual(pb["location"]["city"], "Los Angeles")
        self.assertEqual(pa["i18n"]["locale"], "zh-CN")
        self.assertEqual(pb["i18n"]["locale"], "en-US")
        self.assertEqual(pa["local"]["utc_offset"], 28800)
        self.assertEqual(pb["local"]["utc_offset"], -28800)
        self.assertNotEqual(pa["local"]["hour"], pb["local"]["hour"])

    def test_nested_state_updates_preserve_other_defaults(self):
        runtime = DeviceRuntime(self.path)
        token = runtime.provision(1, 101)
        runtime.update_state(1, 101, {"settings": {"brightness": 35}})
        payload = runtime.sync(101, token)
        self.assertEqual(payload["settings"]["brightness"], 35)
        self.assertEqual(payload["settings"]["volume"], 50)
        self.assertEqual(payload["settings"]["color_scheme"], "us")

    def test_state_schema_rejects_wrong_types_ranges_and_unknown_fields(self):
        runtime = DeviceRuntime(self.path)
        runtime.provision(1, 101)
        invalid = [
            {"locale": "fr-FR"},
            {"time_format": "25h"},
            {"face": "unknown"},
            {"location": {"utc_offset": 50401}},
            {"location": {"lat": 91}},
            {"agent": {"state": "unlisted"}},
            {"agent": {"title": 123}},
            {"pages": {"current": "unknown"}},
            {"settings": {"brightness": 101}},
            {"settings": {"volume": True}},
            {"weather": {"temp": 131}},
            {"weather": {"humidity": -1}},
            {"todos": [{"text": "x", "done": False}] * 5},
            {"timers": [{"id": i + 1, "label": "Focus", "total_sec": 60,
                         "remain_sec": 60, "running": False} for i in range(5)]},
            {"alarms": [{"id": i + 1, "time": "08:00", "days": [], "enabled": True,
                         "label": "Wake"} for i in range(17)]},
            {"alarms": [{"id": 1, "time": "25:99", "days": [7], "enabled": True,
                         "label": "Wake"}]},
            {"chime": {"volume": 101}},
            {"settings": {"unexpected": True}},
            {"unknown_top_level": True},
            {"agent": {"detail": "x" * 300}},
            {"alert": {"severity": "not-a-severity"}},
        ]
        for patch in invalid:
            with self.subTest(patch=patch):
                with self.assertRaises(ValueError):
                    runtime.update_state(1, 101, patch)

    def test_nonfinite_and_deep_json_values_are_rejected(self):
        runtime = DeviceRuntime(self.path)
        runtime.provision(1, 101)
        with self.assertRaises(ValueError):
            runtime.update_state(1, 101, {"location": {"lat": float("nan")}})
        with self.assertRaises(ValueError):
            runtime.update_market(1, 101, {"symbols": [{"id": "A", "name": "A",
                                                        "kind": "equity", "series": [float("inf")]}]})
        with self.assertRaises(ValueError):
            runtime.update_state(1, 101, {"agent": {"title": {"x": {"y": {"z": []}}}}})

    def test_enum_container_types_are_rejected_without_changing_any_device(self):
        runtime = DeviceRuntime(self.path)
        for owner, device in ((1, 101), (1, 102), (2, 202)):
            runtime.provision(owner, device)
            runtime.enqueue(owner, device, "PAGE:clock")
        before = {device: runtime.read_owner(owner, device)
                  for owner, device in ((1, 101), (1, 102), (2, 202))}
        for invalid in ([], {}, ["clock"], {"value": "clock"}):
            patches = [
                {"locale": invalid}, {"time_format": invalid}, {"face": invalid},
                {"market_range": invalid}, {"location": {"source": invalid}},
                {"agent": {"state": invalid}}, {"pages": {"current": invalid}},
                {"pages": {"rotation": [invalid]}},
                {"settings": {"color_scheme": invalid}}, {"weather": {"unit": invalid}},
                {"alert": {"event": "Test", "severity": invalid, "headline": "Synthetic",
                           "ends": "", "count": 1}},
            ]
            for patch in patches:
                with self.subTest(patch=patch), self.assertRaises(ValueError):
                    runtime.update_state(1, 101, patch)
                for owner, device in ((1, 101), (1, 102), (2, 202)):
                    self.assertEqual(runtime.read_owner(owner, device), before[device])

    def test_market_enum_container_types_are_rejected_without_revision_changes(self):
        runtime = DeviceRuntime(self.path)
        runtime.provision(1, 101)
        runtime.enqueue(1, 101, "PAGE:market")
        before = runtime.read_owner(1, 101)
        for invalid in ([], {}, ["1D"], {"value": "1D"}):
            patches = [{"range": invalid}] + [
                {"symbols": [{"id": "AAA", key: invalid}]}
                for key in ("kind", "state", "range")
            ]
            for patch in patches:
                with self.subTest(patch=patch), self.assertRaises(ValueError):
                    runtime.update_market(1, 101, patch)
                self.assertEqual(runtime.read_owner(1, 101), before)

    def test_invalid_provisioning_locale_does_not_enroll_a_device(self):
        runtime = DeviceRuntime(self.path)
        runtime.provision(1, 101)
        before = runtime.read_owner(1, 101)
        for invalid in ([], {}, None, True, 1):
            with self.subTest(locale=invalid), self.assertRaises(ValueError):
                runtime.provision(2, 202, locale=invalid)
        token = runtime.provision(2, 202, locale="en-US")
        self.assertEqual(runtime.sync(202, token)["locale"], "en-US")
        self.assertEqual(runtime.read_owner(1, 101), before)

    def test_market_schema_and_size_limits_are_enforced(self):
        runtime = DeviceRuntime(self.path)
        runtime.provision(1, 101)
        valid = {"id": "A", "name": "A", "kind": "equity"}
        invalid = [
            {"range": "2D"},
            {"symbols": [{**valid, "series": [1.0] * 61}]},
            {"symbols": [{**valid, "price": True}]},
            {"symbols": [{**valid, "unexpected": 1}]},
            {"symbols": [{**valid, "name": "x" * 129}]},
            {"symbols": [{**valid, "series": [float("nan")]}]},
            {"symbols": [{**valid, "id": str(i)} for i in range(4)]},
        ]
        for patch in invalid:
            with self.subTest(patch=patch):
                with self.assertRaises(ValueError):
                    runtime.update_market(1, 101, patch)

    def test_market_serialized_size_limit_is_enforced(self):
        runtime = DeviceRuntime(self.path)
        runtime.provision(1, 101)
        symbols = [
            {"id": "SYM%d" % i, "name": "N" * 64, "kind": "equity",
             "series": [1000000000000.0] * 60}
            for i in range(3)
        ]
        with self.assertRaises(ValueError):
            runtime.update_market(1, 101, {"symbols": symbols})

    def test_state_market_and_worker_snapshots_never_cross_devices(self):
        runtime = DeviceRuntime(self.path)
        tokens = {device: runtime.provision(owner, device)
                  for owner, device in ((1, 101), (2, 202), (1, 303))}
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            futures = [
                pool.submit(runtime.update_state, 1, 101, {"agent": {"title": "A"}}),
                pool.submit(runtime.update_state, 2, 202, {"agent": {"title": "B"}}),
                pool.submit(runtime.update_state, 1, 303, {"agent": {"title": "C"}}),
                pool.submit(runtime.update_market, 1, 101, {"symbols": [{"id": "AAA", "name": "A", "kind": "equity"}]}),
                pool.submit(runtime.update_market, 2, 202, {"symbols": [{"id": "BBB", "name": "B", "kind": "equity"}]}),
                pool.submit(runtime.update_market, 1, 303, {"symbols": [{"id": "CCC", "name": "C", "kind": "equity"}]}),
            ]
            for future in futures:
                future.result(timeout=5)
        for device, expected in ((101, "A"), (202, "B"), (303, "C")):
            payload = runtime.sync(device, tokens[device])
            market = runtime.market(device, tokens[device])
            self.assertEqual(payload["agent"]["title"], expected)
            self.assertEqual([s["id"] for s in market["symbols"]], [expected * 3])

    def test_state_serialized_size_limit_is_enforced(self):
        runtime = DeviceRuntime(self.path)
        runtime.provision(1, 101)
        alarms = [{"id": i + 1, "time": "08:00", "days": [0, 1, 2, 3, 4, 5, 6],
                   "enabled": True, "label": "W" * 48, "last_fire": "2026-12-08"}
                  for i in range(16)]
        with self.assertRaises(ValueError):
            runtime.update_state(1, 101, {"alarms": alarms})

    def test_timers_alarms_weather_and_alert_are_scoped_per_device(self):
        runtime = DeviceRuntime(self.path)
        token_a = runtime.provision(1, 101)
        token_b = runtime.provision(1, 202)
        runtime.update_state(1, 101, {
            "timers": [{"id": 1, "label": "Focus", "total_sec": 1500,
                        "remain_sec": 900, "running": True}],
            "alarms": [{"id": 7, "time": "07:30", "days": [0, 1, 2, 3, 4],
                        "enabled": True, "label": "Wake"}],
            "alarm": {"label": "Wake", "time": "07:30", "ts": 123},
            "weather": {"city": "New York", "temp": 12, "text": "Rain"},
            "alert": {"event": "Flood Warning", "severity": "Severe",
                      "headline": "Flood warning in effect", "ends": "2026-12-09T08:00:00",
                      "count": 1},
        })
        a, b = runtime.sync(101, token_a), runtime.sync(202, token_b)
        self.assertEqual(a["timers"][0]["label"], "Focus")
        self.assertEqual(a["weather"]["city"], "New York")
        self.assertEqual(a["alarm"]["time"], "07:30")
        self.assertEqual(a["alert"]["severity"], "Severe")
        self.assertEqual(b["timers"], [])
        self.assertEqual(b["weather"]["city"], "")
        self.assertIsNone(b["alarm"])
        self.assertIsNone(b["alert"])
        self.assertEqual(runtime.read_owner(1, 101)["state"]["alarms"][0]["id"], 7)
        self.assertEqual(runtime.read_owner(1, 202)["state"]["alarms"], [])

    def test_state_and_market_revisions_remain_independent(self):
        runtime = DeviceRuntime(self.path)
        token = runtime.provision(1, 101)
        state_rev = runtime.read_owner(1, 101)["rev"]
        market_rev = runtime.read_owner(1, 101)["market_rev"]
        runtime.update_market(1, 101, {"symbols": [{"id": "AAA", "name": "A", "kind": "equity"}]})
        after_market = runtime.read_owner(1, 101)
        self.assertEqual(after_market["rev"], state_rev)
        self.assertEqual(after_market["market_rev"], market_rev + 1)
        runtime.update_state(1, 101, {"face": "analog"})
        after_state = runtime.read_owner(1, 101)
        self.assertEqual(after_state["rev"], state_rev + 1)
        self.assertEqual(after_state["market_rev"], market_rev + 1)
        self.assertEqual(runtime.sync(101, token)["face"], "analog")


if __name__ == "__main__":
    unittest.main()
