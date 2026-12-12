import concurrent.futures
import contextlib
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core.device_runtime import AccessDenied, DeviceRuntime, PayloadTooLarge, WaitCancelled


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
        r.update_state(1, 101, {"agent": {"title": "A"}, "todos": [{"text": "A", "done": False}]})
        r.update_state(2, 202, {"agent": {"title": "B"}})
        self.assertEqual(r.sync(101, self.a)["agent"]["title"], "A")
        self.assertEqual(r.sync(202, self.b)["agent"]["title"], "B")
        self.assertEqual(r.sync(202, self.b)["todos"], [])
        self.assertEqual(r.read_owner(1, 101)["state"]["todos"], [{"text": "A", "done": False}])

    def test_clock_growth_cannot_block_sync_or_reopen_an_admitted_state(self):
        r = self.runtime
        # At second 09 the empty envelope takes exactly 3584 UTF-8 bytes.
        state = {"agent": {"detail": "😀" * 240, "title": "😀" * 88}}
        with patch("core.device_runtime.time.time", return_value=1797033609):
            r.update_state(1, 101, state)
            r.enqueue(1, 101, "SELFTEST")
            r.enqueue(2, 202, "PAGE:clock")
            rev = r.read_owner(1, 101)["rev"]
        with patch("core.device_runtime.time.time", return_value=1797033610):
            # The next second adds one byte. Still enforce the write reserve.
            with self.assertRaisesRegex(ValueError, "insufficient room"):
                r.update_state(2, 202, state)
            reopened = DeviceRuntime(self.path)
            self.assertEqual(reopened.update_state(1, 101, state), rev)
            reopened.page_event(101, self.a, "clock")
            with self.assertRaises(PayloadTooLarge):
                reopened.sync(101, self.a, rev, max_bytes=3584)
            self.assertEqual(reopened.sync(101, self.a, rev, max_bytes=4096)["cmd"], ["SELFTEST"])
            self.assertEqual(r.sync(202, self.b)["cmd"], ["PAGE:clock"])
            self.assertEqual(r.read_owner(1, 101)["held_commands"], [])

    def test_independent_revisions(self):
        r = self.runtime
        self.assertEqual(r.update_state(1, 101, {"face": "analog"}), 2)
        self.assertEqual(r.update_state(1, 101, {"face": "analog"}), 2)
        self.assertFalse(r.sync(101, self.a, "2")["changed"])
        self.assertFalse(r.sync(202, self.b, 1)["changed"])
        self.assertEqual(r.update_market(1, 101, {"symbols": [{"id": "A"}]}), 1)
        self.assertEqual(r.read_owner(2, 202)["market_rev"], 0)
        self.assertEqual(r.update_market(2, 202, {"symbols": [{"id": "B"}]}), 1)
        self.assertEqual([x["id"] for x in r.market(101, self.a)["symbols"]], ["A"])
        self.assertEqual([x["id"] for x in r.market(202, self.b)["symbols"]], ["B"])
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
        self.assertEqual(r.read_owner(2, 202)["state"]["pages"]["current"], "clock")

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
        self.assertEqual([x["id"] for x in reopened.market(101, self.a)["symbols"]], ["A"])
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
        r.update_state(1, 101, {"face": "rings"})
        r.enqueue(1, 303, "PAGE:clock")
        snapshot = r.sync(303, other)
        self.assertEqual(snapshot["face"], "flip")
        self.assertEqual(r.read_owner(1, 303)["state"]["face"], "flip")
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

    def test_response_size_failure_preserves_pending_commands(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        with self.assertRaises(PayloadTooLarge):
            self.runtime.sync(101, self.a, max_bytes=10)
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], ["PAGE:clock"])

    def test_smaller_caller_budget_cannot_quarantine_a_deliverable_command(self):
        command = "x" * 900
        self.runtime.enqueue(1, 101, command)
        before = self.runtime.read_owner(1, 101)
        with self.assertRaises(PayloadTooLarge):
            self.runtime.sync(101, self.a, max_bytes=2800)
        self.assertEqual(self.runtime.read_owner(1, 101), before)
        self.assertEqual(self.runtime.sync(101, self.a, max_bytes=4096)["cmd"], [command])
        self.assertEqual(self.runtime.read_owner(1, 101)["held_commands"], [])

    def test_held_commands_are_owner_scoped_bounded_and_recoverable_once(self):
        runtime = self.runtime
        large = "測" * 550
        runtime.provision(1, 303)
        runtime.enqueue(1, 101, large)
        runtime.update_state(1, 101, {"agent": {"detail": "測" * 210}})
        runtime.sync(101, self.a, max_bytes=4096)
        held = runtime.read_owner(1, 101)["held_commands"]
        self.assertEqual(len(held), 1)
        ident = held[0]["id"]
        for owner, device in ((2, 101), (2, 202), (1, 303)):
            with self.subTest(owner=owner, device=device), self.assertRaises(AccessDenied):
                runtime.take_held_command(owner, device, ident)
        for i in range(63):
            runtime.enqueue(1, 101, str(i))
        with self.assertRaises(ValueError):
            runtime.enqueue(1, 101, "overflow")
        self.assertEqual(runtime.take_held_command(1, 101, ident), large)
        with self.assertRaises(AccessDenied):
            runtime.take_held_command(1, 101, ident)
        runtime.enqueue(1, 101, "last")
        self.assertEqual(runtime.sync(101, self.a, max_bytes=4096)["cmd"],
                         [str(i) for i in range(63)] + ["last"])
        self.assertEqual(runtime.read_owner(1, 101)["held_commands"], [])

    def test_concurrent_polls_hold_once_and_revocation_clears_retained_commands(self):
        self.runtime.enqueue(1, 101, "測" * 550)
        self.runtime.enqueue(1, 101, "SELFTEST")
        rev = self.runtime.update_state(1, 101, {"agent": {"detail": "測" * 210}})
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            polls = [pool.submit(self.runtime.sync, 101, self.a, rev, max_bytes=4096)
                     for _ in range(4)]
            commands = [cmd for poll in polls for cmd in poll.result().get("cmd", [])]
        self.assertEqual(commands, ["SELFTEST"])
        held = self.runtime.read_owner(1, 101)["held_commands"]
        self.assertEqual(len(held), 1)
        self.runtime.revoke(1, 101)
        self.assertEqual(DeviceRuntime(self.path).read_owner(1, 101)["held_commands"], [])
        with self.assertRaises(AccessDenied):
            self.runtime.take_held_command(1, 101, held[0]["id"])

    def test_batch_boundary_does_not_quarantine_next_command(self):
        first, second = "a" * 1000, "b" * 1000
        self.runtime.enqueue(1, 101, first)
        self.runtime.enqueue(1, 101, second)
        self.assertEqual(self.runtime.sync(101, self.a, max_bytes=4096)["cmd"], [first])
        owner = self.runtime.read_owner(1, 101)
        self.assertEqual(owner["commands"], [second])
        self.assertEqual(owner["held_commands"], [])
        self.assertEqual(self.runtime.sync(101, self.a, max_bytes=4096)["cmd"], [second])

    def test_failed_commit_rolls_back_dequeue(self):
        self.runtime.enqueue(1, 101, "SELFTEST")

        class FailingRuntime(DeviceRuntime):
            @contextlib.contextmanager
            def _tx(inner):
                with super()._tx() as db:
                    yield db
                    raise sqlite3.OperationalError("synthetic failure before commit")

        # Avoid constructor DDL: simulate failure only around the actual dequeue.
        failing = object.__new__(FailingRuntime)
        failing.path = self.runtime.path
        with self.assertRaises(sqlite3.OperationalError):
            failing.sync(101, self.a)
        self.assertEqual(DeviceRuntime(self.path).sync(101, self.a)["cmd"], ["SELFTEST"])

    def test_committed_dequeue_is_not_replayed_after_response_is_discarded(self):
        self.runtime.enqueue(1, 101, "SELFTEST")
        rev = self.runtime.read_owner(1, 101)["rev"]
        self.runtime.sync(101, self.a, rev)  # Deliberately discard the response.
        self.assertFalse(DeviceRuntime(self.path).sync(101, self.a, rev)["changed"])

    def test_wait_rejects_nonfinite_or_unbounded_duration(self):
        for timeout in (float("nan"), float("inf"), -1, 29, True):
            with self.subTest(timeout=str(timeout)), self.assertRaises(ValueError):
                self.runtime.wait(101, self.a, 1, timeout=timeout)

    def test_invalid_pages_patch_is_rejected_before_mutation_or_dequeue(self):
        self.runtime.enqueue(1, 101, "SELFTEST")
        before = self.runtime.read_owner(1, 101)
        with self.assertRaises(ValueError):
            self.runtime.update_state(1, 101, {"pages": []})
        self.assertEqual(self.runtime.read_owner(1, 101), before)

    def test_wait_cancelled_during_sqlite_lock_retains_command(self):
        entered, cancel = threading.Event(), threading.Event()

        class ObservedRuntime(DeviceRuntime):
            def sync(inner, *args, **kwargs):
                entered.set()
                return super().sync(*args, **kwargs)

        waiter = ObservedRuntime(self.path)
        with contextlib.closing(sqlite3.connect(self.path, isolation_level=None)) as blocker:
            blocker.execute("BEGIN IMMEDIATE")
            blocker.execute("UPDATE device_runtime SET commands='[\"SELFTEST\"]', rev=rev+1 WHERE device_id=101")
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(waiter.wait, 101, self.a, 1, timeout=1, cancel=cancel)
                try:
                    self.assertTrue(entered.wait(1), "wait did not reach blocked sync")
                    cancel.set()
                finally:
                    blocker.commit()
                with self.assertRaises(WaitCancelled):
                    future.result(timeout=1)
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], ["SELFTEST"])

    def test_bounded_command_batches_preserve_fifo_at_same_revision(self):
        expected = [f"PAGE:clock-{i}-" + "x" * 900 for i in range(12)]
        for command in expected:
            self.runtime.enqueue(1, 101, command)
        rev = self.runtime.read_owner(1, 101)["rev"]
        consumed = []
        for _ in range(len(expected)):
            payload = self.runtime.sync(101, self.a, rev, max_bytes=3600)
            self.assertLessEqual(len(self.runtime._json(payload).encode("utf-8")), 3600)
            if not payload["changed"]:
                break
            self.assertEqual(payload["rev"], rev)
            consumed.extend(payload["cmd"])
        self.assertEqual(consumed, expected)
        self.assertFalse(self.runtime.sync(101, self.a, rev)["changed"])


if __name__ == "__main__":
    unittest.main()
