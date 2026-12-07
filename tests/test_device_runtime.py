import concurrent.futures
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core.device_runtime import AccessDenied, DeviceRuntime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "runtime.sqlite3"
        self.runtime = DeviceRuntime(self.path)
        self.a = self.runtime.provision(1, 101)
        self.b = self.runtime.provision(2, 202)

    def test_state_isolation(self):
        r = self.runtime
        r.update_state(1, 101, {"agent": {"title": "A"}, "todos": ["A"]})
        r.update_state(2, 202, {"agent": {"title": "B"}})
        self.assertEqual(r.sync(101, self.a)["agent"]["title"], "A")
        self.assertEqual(r.sync(202, self.b)["agent"]["title"], "B")
        self.assertNotIn("todos", r.sync(202, self.b))
        self.assertEqual(r.read_owner(1, 101)["state"]["todos"], ["A"])

    def test_independent_revisions(self):
        r = self.runtime
        self.assertEqual(r.update_state(1, 101, {"face": "flip"}), 2)
        self.assertEqual(r.update_state(1, 101, {"face": "flip"}), 2)
        self.assertFalse(r.sync(101, self.a, "2")["changed"])
        self.assertFalse(r.sync(202, self.b, 1)["changed"])
        self.assertEqual(r.update_market(1, 101, {"symbols": [{"id": "A"}]}), 1)
        self.assertEqual(r.read_owner(2, 202)["market_rev"], 0)
        self.assertEqual(r.update_market(2, 202, {"symbols": [{"id": "B"}]}), 1)
        self.assertEqual(r.market(101, self.a)["symbols"], [{"id": "A"}])
        self.assertEqual(r.market(202, self.b)["symbols"], [{"id": "B"}])
        self.assertFalse(r.market(101, self.a, "1")["changed"])
        self.assertFalse(r.sync(101, self.a, 2)["changed"])
        self.assertEqual(r.read_owner(2, 202)["rev"], 1)

    def test_command_not_drained_by_other_operations(self):
        r = self.runtime
        r.enqueue(1, 101, "BEEP:once")
        r.enqueue(2, 202, "PAGE:clock")
        r.market(101, self.a)
        r.heartbeat(101, self.a, -50)
        r.page_event(101, self.a, "agent")
        rev = r.read_owner(1, 101)["rev"]
        self.assertEqual(r.sync(202, self.b)["cmd"], ["PAGE:clock"])
        self.assertEqual(r.sync(101, self.a, rev)["cmd"], ["BEEP:once"])
        self.assertFalse(r.sync(101, self.a, rev)["changed"])
        self.assertEqual(r.sync(202, self.b)["cmd"], [])
        self.assertEqual(r.read_owner(1, 101)["telemetry"]["rssi"], -50)
        self.assertEqual(r.read_owner(2, 202)["telemetry"], {})
        self.assertNotIn("pages", r.read_owner(2, 202)["state"])

    def test_concurrent_dequeue_only_once(self):
        self.runtime.enqueue(1, 101, "BEEP:once")
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: DeviceRuntime(self.path).sync(101, self.a), range(8)))
        self.assertEqual([cmd for item in results for cmd in item["cmd"]], ["BEEP:once"])

    def test_concurrent_enqueue_no_lost_updates(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: DeviceRuntime(self.path).enqueue(1, 101, str(i)), range(32)))
        self.assertCountEqual(self.runtime.sync(101, self.a)["cmd"], map(str, range(32)))

    def test_owner_cross_account_denied(self):
        r = self.runtime
        attempts = [lambda: r.read_owner(2, 101), lambda: r.update_state(2, 101, {"face": "x"}),
                    lambda: r.update_market(2, 101, {"symbols": []}), lambda: r.enqueue(2, 101, "x"),
                    lambda: r.rotate(2, 101), lambda: r.revoke(2, 101), lambda: r.provision(2, 101)]
        for attempt in attempts:
            with self.subTest(attempt=attempt), self.assertRaises(AccessDenied):
                attempt()
        self.assertEqual(r.sync(101, self.a)["rev"], 1)

    def test_wrong_device_token_denied(self):
        r = self.runtime
        r.enqueue(1, 101, "A")
        for token in (self.b, None, "", "x" * 43):
            with self.subTest(token_type=type(token).__name__):
                for attempt in (lambda: r.sync(101, token), lambda: r.market(101, token),
                                lambda: r.heartbeat(101, token, -50), lambda: r.page_event(101, token, "clock")):
                    with self.assertRaises(AccessDenied):
                        attempt()
        with self.assertRaises(AccessDenied):
            r.sync(999, self.a)
        self.assertEqual(r.sync(101, self.a)["cmd"], ["A"])

    def test_revoke_rotate_and_restart(self):
        r = self.runtime
        r.update_state(1, 101, {"face": "flip"})
        r.update_market(1, 101, {"symbols": [{"id": "A"}]})
        r.enqueue(1, 101, "A")
        r.enqueue(2, 202, "B")
        reopened = DeviceRuntime(self.path)
        self.assertEqual(reopened.read_owner(1, 101)["commands"], ["A"])
        self.assertEqual(reopened.read_owner(1, 101)["market_rev"], 1)
        self.assertEqual(reopened.market(101, self.a)["symbols"], [{"id": "A"}])
        reopened.revoke(1, 101)
        with self.assertRaises(AccessDenied):
            DeviceRuntime(self.path).sync(101, self.a)
        with self.assertRaises(AccessDenied):
            reopened.enqueue(1, 101, "blocked")
        new_token = reopened.rotate(1, 101)
        newer = DeviceRuntime(self.path)
        with self.assertRaises(AccessDenied):
            newer.sync(101, self.a)
        self.assertEqual(newer.sync(101, new_token)["face"], "flip")
        self.assertEqual(newer.sync(101, new_token)["cmd"], [])
        self.assertEqual(newer.sync(202, self.b)["cmd"], ["B"])
        self.assertEqual(DeviceRuntime(self.path).sync(202, self.b)["cmd"], [])

    def test_same_owner_multiple_devices(self):
        r = self.runtime
        other = r.provision(1, 303)
        r.update_state(1, 101, {"face": "flip"})
        r.enqueue(1, 303, "PAGE:clock")
        snapshot = r.sync(303, other)
        self.assertNotIn("face", snapshot)
        self.assertEqual(snapshot["cmd"], ["PAGE:clock"])
        self.assertEqual(r.sync(101, self.a)["cmd"], [])
        with self.assertRaises(AccessDenied):
            r.sync(303, self.a)
        self.assertEqual(r.read_owner(1, 303)["rev"], 2)

    def test_active_rotation_invalidates_previous_token(self):
        r = self.runtime
        token = r.rotate(1, 101)
        self.assertNotEqual(token, self.a)
        with self.assertRaises(AccessDenied):
            r.sync(101, self.a)
        self.assertTrue(r.sync(101, token)["changed"])
        self.assertTrue(r.sync(202, self.b)["changed"])

    def test_no_plaintext_tokens(self):
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT token_digest FROM device_runtime").fetchall()
        self.assertTrue(all(len(row[0]) == 64 for row in rows))
        self.assertNotIn(self.a.encode(), self.path.read_bytes())
        self.assertNotIn(self.b.encode(), self.path.read_bytes())

    def test_validation_and_queue_limit(self):
        r = self.runtime
        for patch in ({"rev": 999}, {"cmd": ["x"]}, {"face": float("nan")}):
            with self.assertRaises(ValueError):
                r.update_state(1, 101, patch)
        with self.assertRaises(ValueError):
            r.update_market(1, 101, {"rev": 999})
        with self.assertRaises(AccessDenied):
            r.provision(True, 303)
        with self.assertRaises(ValueError):
            r.heartbeat(101, self.a, 100)
        for i in range(64):
            r.enqueue(1, 101, str(i))
        with self.assertRaises(ValueError):
            r.enqueue(1, 101, "overflow")
        self.assertEqual(len(r.sync(101, self.a)["cmd"]), 64)


if __name__ == "__main__":
    unittest.main()
