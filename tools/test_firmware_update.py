"""Durable, bounded OTA delivery using a temporary device-state directory."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import firmware_update as ota, store


class FirmwareLifecycleTests(unittest.TestCase):
    mac = "02:00:00:00:08:20"
    release = dict(ok=True, version="tfx1-0.4.2", sha256="a"*64)
    origin = "https://release.example.invalid"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        store.configure(tmp.name)
        store.select_device(self.mac)
        self.s = store.current()
        self.now = 1796690000
        self.clock = self.enterContext(patch.object(store.time, "time", return_value=self.now))
        self.s["device"].update(fw="tfx1-0.4.1", ack_commands=True, last_seen=self.now)

    def start(self):
        ident = store.enqueue("OTA:fixture")
        ota.start(self.s, self.release, ident, self.now)
        store.bump()
        return ident

    def restart(self):
        store.configure(self.root)
        store.select_device(self.mac)
        self.s = store.current()

    def view(self):
        return ota.status(self.s, self.release, self.origin, self.clock.return_value)

    def test_offers_are_bounded_across_process_restarts(self):
        ident = self.start()
        cmds = []
        for seconds in range(25):
            self.clock.return_value = self.now + seconds
            self.restart()
            payload = store.snapshot(acknowledged=True)
            if payload["cmd"]:
                cmds.append((seconds, payload["cmd_id"]))
        self.assertEqual(cmds, [(0, ident), (5, ident), (10, ident)])
        self.assertEqual(self.view()["status"], "installing")
        self.assertFalse(self.s["cmd"])
        self.clock.return_value = self.now + ota.INSTALL_SECONDS
        self.assertTrue(ota.reconcile(self.s, self.clock.return_value, self.release))
        store.bump()
        self.restart()
        self.assertEqual(self.view()["status"], "failed")
        self.assertFalse(store.snapshot(acknowledged=True)["cmd"])
        self.assertTrue(ota.reconcile(self.s, self.clock.return_value, self.release, self.release["version"]))
        self.s["device"]["fw"] = self.release["version"]
        self.assertEqual(self.view()["status"], "succeeded")

    def test_queue_expires_without_offering_or_claiming_success(self):
        self.start()
        now = self.now + ota.QUEUE_SECONDS
        self.assertTrue(ota.reconcile(self.s, now, self.release))
        self.assertFalse(self.s["cmd"])
        self.assertFalse(ota.reconcile(self.s, now+1, self.release, self.release["version"]))
        self.assertEqual(self.s["_firmware_update"]["status"], "failed")
        self.assertFalse(ota.event(self.s, {"type": "ota_ok", "fw": self.release["version"]}, now+1))

    def test_release_replaced_or_device_downgraded(self):
        self.start()
        self.assertTrue(ota.reconcile(self.s, self.now, {**self.release, "sha256": "b"*64}))
        self.assertFalse(self.s["cmd"])
        self.start()
        self.assertTrue(ota.reconcile(self.s, self.now, self.release, capable=False))
        self.assertFalse(self.s["cmd"])
        self.assertFalse(ota.status(self.s, self.release, "http://release.example.invalid", self.now)["can_update"])
        self.assertFalse(ota.status(self.s, self.release, self.origin, self.now+120)["can_update"])

    def test_legacy_boot_receipt_and_tagged_failure(self):
        ident = self.start()
        store.snapshot(acknowledged=True)
        data = {"type": "ota_ok", "fw": "tfx1-0.4.2", "page": "tfx1-0.4.2"}
        self.assertFalse(ota.event(self.s, {**data, "target_version": "tfx1-1.0.0"}, self.now))
        self.assertTrue(ota.event(self.s, data, self.now))
        self.assertFalse(ota.event(self.s, data, self.now))
        self.assertEqual(self.view()["current"], "tfx1-0.4.2")
        self.s["device"]["fw"] = "tfx1-0.4.1"
        retry = self.start()
        store.snapshot(acknowledged=True)
        error = {"type": "ota_fail_7", "fw": "tfx1-0.4.1", "target_version": "tfx1-0.4.2"}
        self.assertFalse(ota.event(self.s, {**error, "cmd_id": ident}, self.now))
        self.assertTrue(ota.event(self.s, {**error, "cmd_id": retry}, self.now))
        self.assertEqual(self.view()["error_code"], 7)
        self.assertFalse(self.s["cmd"])

    def test_orphan_command_from_older_server_is_not_replayed(self):
        store.enqueue("OTA:legacy-fixture")
        other = store.enqueue("CHIME:school")
        store.bump()
        self.restart()
        snap = store.snapshot(acknowledged=True)
        self.assertEqual(snap["cmd_id"], other)
        self.assertEqual(self.view()["status"], "available")


if __name__ == "__main__":
    unittest.main()
