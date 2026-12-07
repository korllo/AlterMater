"""Regression checks for device state, heartbeats and command migration."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import store


class DeviceRuntimeTests(unittest.TestCase):
    a = "02:00:00:00:00:01"
    b = "02:00:00:00:00:02"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        store.configure(self.temp.name)
        store.select_device(self.a)

    def test_display_order_migration_and_new_devices(self):
        from core import page_layout

        self.assertEqual(store.snapshot()["pages"]["display_order"], list(page_layout.DEFAULT))
        old = store.current()
        old["pages"] = {"rotation": ["clock", "todo"], "current": "timer"}
        store.save()
        store.configure(self.temp.name)
        store.select_device(self.a)
        self.assertEqual(store.snapshot()["pages"]["display_order"], list(page_layout.ALL))
        self.assertEqual(store.snapshot()["pages"]["current"], "timer")
        store.select_device(self.b)
        self.assertEqual(store.snapshot()["pages"]["display_order"], list(page_layout.DEFAULT))
        store.set_pages({"display_order": ["weather", "timer"]})
        store.bump()
        store.configure(self.temp.name)
        store.select_device(self.b)
        self.assertEqual(store.snapshot()["pages"]["display_order"], ["weather", "timer"])
        self.assertEqual(store.snapshot()["pages"]["current"], "weather")
        store.select_device(self.a)
        self.assertEqual(store.snapshot()["pages"]["current"], "timer")

    def test_unselected_queued_page_never_overrides_clock_or_reminders(self):
        store.current()["face"] = "analog"
        store.enqueue("PAGE:market")
        store.enqueue("BEEP:once")
        snap = store.snapshot(acknowledged=True)
        self.assertEqual(snap["pages"]["current"], "clock")
        self.assertEqual(snap["face"], "analog")
        self.assertEqual(snap["cmd"], ["BEEP:once"])
        state = store.current()
        state["device"]["speech"] = True
        state["alert_item"] = {"id": "fixture", "event": "Wind", "severity": "Severe"}
        store.enqueue("ALERT:beep", alert_id="fixture")
        store.set_pages({"display_order": ["timer"]})
        store.bump()
        alert = store.snapshot(acknowledged=True, ack=snap["cmd_id"])
        self.assertEqual(alert["cmd_alert"]["event"], "Wind")
        self.assertEqual(alert["cmd"], ["ALERT:beep"])
        self.assertEqual(alert["pages"]["current"], "timer")

    def test_queue_retries_and_ack_survive_restart(self):
        first = store.enqueue("CHIME:school")
        second = store.enqueue("BEEP:once")
        self.assertEqual(str(uuid.UUID(first)), first)
        store.bump()
        def receive(ack=""):
            return store.snapshot(store.current()["rev"], acknowledged=True, ack=ack)
        self.assertEqual(receive()["cmd_id"], first)
        store.select_device(self.b)
        self.assertFalse(receive(first)["changed"])
        store.configure(self.temp.name)
        store.select_device(self.a)
        self.assertEqual(receive()["cmd_id"], first)
        self.assertEqual(receive(first)["cmd_id"], second)
        self.assertEqual(receive(first)["cmd_id"], second)
        self.assertFalse(receive(second)["changed"])
        store.configure(self.temp.name)
        self.assertFalse(receive()["changed"])

    def test_timer_and_unsupported_or_expired_audio_commands(self):
        s = store.current()
        s["device"]["speech"] = True
        s["timers"] = [dict(running=True, started_at=1000, remain_sec=10)]
        with patch.object(store.time, "time", return_value=1011):
            self.assertEqual(store.snapshot(acknowledged=True)["cmd"], ["TIMER:done"])
            self.assertEqual(len(s["cmd"]), 1)
        with patch.object(store.time, "time", return_value=1131):
            self.assertEqual(store.snapshot(acknowledged=True)["cmd"], [])
        s["device"]["speech"] = False
        store.enqueue("VOICE:" + "f" * 64)
        store.enqueue("CHIME:school")
        self.assertEqual(store.snapshot()["cmd"], ["CHIME:school"])

    def test_legacy_delivery_and_upgrade(self):
        store.enqueue("CHIME:digital")
        store.bump()
        self.assertEqual(store.snapshot()["cmd"], ["CHIME:digital"])
        store.configure(self.temp.name)
        self.assertEqual(store.snapshot()["cmd"], [])
        p = Path(store.STATE_FILE)
        data = json.loads(p.read_text())
        data["cmd"] = ["REBOOT"]
        p.write_text(json.dumps(data))
        store.configure(self.temp.name)
        self.assertEqual(store.snapshot()["cmd"], [])
        self.assertEqual(store.current()["legacy_unconfirmed"], ["REBOOT"])

    def test_separate_state_and_expired_timer(self):
        store.current()["face"] = "rings"
        store.save()
        store.select_device(self.b)
        self.assertEqual(store.current()["face"], "flip")
        store.current()["timers"] = [dict(running=True, started_at=1000, remain_sec=10)]
        with patch.object(store.time, "time", return_value=1009.8):
            self.assertEqual(store.snapshot()["timers"][0]["live_remain"], 1)
        with patch.object(store.time, "time", return_value=1010):
            timer = store.snapshot()["timers"][0]
            self.assertEqual(timer["live_remain"], 0)
            self.assertFalse(timer["running"])
        store.configure(self.temp.name)
        self.assertEqual(store.current()["face"], "rings")
        store.select_device(self.b)
        self.assertEqual(store.current()["timers"][0]["remain_sec"], 0)


if __name__ == "__main__":
    unittest.main()
