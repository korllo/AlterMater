"""Offline schedule, ownership handoff, and quiet-hours regressions without hardware."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import reminders, store
import server


class ReminderTests(unittest.TestCase):
    # Monday, December 7, 2026 at 22:00 UTC.
    now = int(datetime(2026, 12, 7, 22, tzinfo=timezone.utc).timestamp())
    mac = "02:00:00:00:04:01"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        store.configure(self.root)
        store.select_device(self.mac)
        self.s = store.current()
        self.s["location"]["utc_offset"] = 0
        self.s["device"]["speech"] = True
        self.clock = self.enterContext(patch.object(store.time, "time", return_value=self.now))

    def alarm(self, hhmm="22:00", days=None):
        row = reminders.new_alarm({"time": hhmm, "days": days or [], "label": "Desk"}, self.s["alarms"])
        self.s["alarms"].append(row)
        return row

    def timer(self, due, ident=5):
        row = dict(id=ident, running=True, started_at=due-15, remain_sec=15, total_sec=15)
        self.s["timers"].append(row)
        return row

    def test_older_offline_clock_downgrade_and_next_alarm(self):
        self.alarm()
        t = self.timer(self.now+1)
        store.negotiate_reminders(True)
        first = store.snapshot(acknowledged=True)
        self.assertEqual(first["timers"][0]["deadline"], self.now+1)
        self.assertTrue(first["local_reminders"])
        self.clock.return_value += 1
        store.negotiate_reminders(False)
        self.assertFalse(t["running"])
        self.assertNotIn("completed_deadline", t)
        self.assertEqual(store.snapshot(acknowledged=True)["cmd"], [])
        self.clock.return_value += 86400
        store.check_alarms()
        self.assertEqual(store.snapshot()["cmd"], ["BEEP:once"])
        store.check_alarms()
        self.assertEqual(store.snapshot()["cmd"], [])

    def test_late_legacy_alarm_across_midnight_has_original_weekday_and_expiry(self):
        self.alarm("23:59", [0])
        due = self.now+119*60
        self.clock.return_value = due+90
        store.check_alarms()
        self.assertEqual(self.s["alarms"][0]["legacy_fired_date"], "2026-12-07")
        self.assertEqual(self.s["cmd"][0]["expires"], due+120)
        self.assertEqual(store.snapshot()["cmd"], ["BEEP:once"])
        store.check_alarms()
        self.assertEqual(store.snapshot()["cmd"], [])

    def test_recent_completion_and_schedule_survive_restart(self):
        a = self.alarm(days=[0, 2])
        self.timer(self.now)
        store.negotiate_reminders(True)
        store.check_alarms()
        self.clock.return_value = self.now+119
        snap = store.snapshot(acknowledged=True)
        self.assertIsNone(snap["alarm"])
        self.assertEqual(snap["alarms"][0]["id"], a["id"])
        self.assertEqual(snap["timers"][0]["completed_deadline"], self.now)
        self.assertEqual(snap["cmd"], [])
        store.configure(self.root)
        store.select_device(self.mac)
        self.assertTrue(store.current()["device"]["local_reminders"])
        self.clock.return_value += 1
        self.assertNotIn("completed_deadline", store.snapshot()["timers"][0])
        self.assertEqual(store.snapshot()["cmd"], [])

    def test_legacy_queue_handoff_preserves_only_unoffered_reminders(self):
        a = self.alarm()
        self.timer(self.now)
        store.check_alarms()
        store.tick_timers()
        # Legacy ACK-aware client received the alarm, while its timer was still queued.
        self.assertEqual(store.snapshot(acknowledged=True)["cmd"], ["BEEP:once"])
        manual = store.enqueue("CHIME:digital")
        store.negotiate_reminders(True)
        snap = store.snapshot(acknowledged=True)
        self.assertEqual(snap["cmd_id"], manual)
        self.assertEqual(a["legacy_fired_date"], "2026-12-07")
        self.assertEqual(snap["timers"][0]["completed_deadline"], self.now)

    def test_unoffered_alarm_and_offered_timer_on_upgrade(self):
        a = self.alarm()
        self.timer(self.now)
        store.tick_timers()
        store.check_alarms()
        self.assertEqual(store.snapshot(acknowledged=True)["cmd"], ["TIMER:done"])
        store.negotiate_reminders(True)
        snap = store.snapshot(acknowledged=True)
        self.assertNotIn("legacy_fired_date", a)
        self.assertNotIn("completed_deadline", snap["timers"][0])
        self.assertEqual(snap["cmd"], [])

    def test_oversize_legacy_schedule_preserved_and_migrated(self):
        for i in range(17):
            self.alarm("08:00")
        store.negotiate_reminders(True)
        self.assertTrue(self.s["device"]["reminders"])
        self.assertFalse(store.snapshot()["local_reminders"])
        self.assertEqual(len(self.s["alarms"]), 17)
        self.s["alarms"][-1]["enabled"] = False
        store.negotiate_reminders(True)
        self.assertEqual(len(store.snapshot()["alarms"]), 16)
        for i in range(9):
            self.timer(self.now+60, i+1)
        store.negotiate_reminders(True)
        self.assertFalse(self.s["device"]["local_reminders"])
        self.assertEqual(len(self.s["timers"]), 9)
        self.s["location"]["utc_offset"] = 99999999
        self.s["timers"][1]["id"] = 1
        store.save()
        store.configure(self.root)
        store.select_device(self.mac)
        snap = store.snapshot()
        self.assertEqual(snap["local"]["utc_offset"], 0)
        self.assertEqual(len({t["id"] for t in store.current()["timers"]}), 9)
        self.assertEqual(len(snap["timers"]), 1)

    def test_quiet_window_meeting_and_boundaries_in_device_zone(self):
        self.s["location"]["utc_offset"] = 8*3600
        q = self.s["quiet"] = reminders.quiet_update(self.s["quiet"], {"enabled": True}, self.now)
        for hour, expected in ((-9, False), (-8, True), (0, True), (1, False)):
            self.assertEqual(reminders.quiet_now(self.s, self.now+hour*3600), expected)
        self.s["quiet"] = reminders.quiet_update(q, {"enabled": False, "meeting_until": self.now+60}, self.now)
        self.assertTrue(reminders.muted(self.s, self.now))
        self.assertFalse(reminders.muted(self.s, self.now, "Extreme"))
        self.assertFalse(reminders.muted(self.s, self.now, preview=True))
        self.assertFalse(reminders.muted(self.s, self.now+60))
        for bad in ({"enabled": 1}, {"start": "24:00"}, {"start": "07:00"},
                    {"meeting_until": self.now-1}, {"meeting_until": self.now+86401}, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reminders.quiet_update(q, bad, self.now)

    def test_quiet_delivery_for_alerts_preview_chime_and_legacy_timer(self):
        self.s["quiet"]["meeting_until"] = self.now+300
        self.s["chime"].update(enabled=True, mode="beep")
        self.timer(self.now)
        self.alarm()
        store.check_alarms()
        item = {"id": "fixture", "event": "Rain", "severity": "Moderate", "area": "Fixture"}
        self.s["alert_item"] = item
        self.assertIsNone(server._queue_alert(item))
        self.assertEqual(self.s["alert_announced"], ["fixture"])
        with patch.object(server.voice, "prepare_alert", return_value="a"*64):
            manual = server._queue_alert(item, preview=True)
        snap = store.snapshot(acknowledged=True)
        self.assertEqual(snap["cmd_id"], manual)
        self.assertTrue(snap["cmd_alert"]["preview"])
        self.assertFalse(snap["chime"]["enabled"])
        self.assertTrue(self.s["chime"]["enabled"])
        self.assertFalse(store.snapshot(snap["rev"], acknowledged=True, ack=manual)["changed"])
        severe = {**item, "id": "fixture-2", "severity": "Severe"}
        self.s["alert_item"] = severe
        self.assertIsNotNone(server._queue_alert(severe))
        self.s["quiet"]["allow_severe"] = False
        school = store.enqueue("CHIME:school")
        snap = store.snapshot(acknowledged=True)
        self.assertEqual(snap["cmd_id"], school)
        self.clock.return_value += 300
        self.assertTrue(store.snapshot(snap["rev"], acknowledged=True, ack=school)["chime"]["enabled"])

    def test_next_item_weekday_focus_age_and_isolation(self):
        self.alarm("21:00", [0])
        self.assertEqual(reminders.next_item(self.s, self.now)["due"], self.now + 7*86400-3600)
        self.alarm("22:03", [0])
        self.timer(self.now+60)
        self.s["device"]["focus"] = {"state": "running", "due": self.now+30, "reported_at": self.now}
        self.assertEqual(reminders.next_item(self.s, self.now)["kind"], "focus")
        self.s["device"]["focus"]["reported_at"] -= 120
        self.assertEqual(reminders.next_item(self.s, self.now)["kind"], "timer")
        store.select_device("02:00:00:00:04:02")
        self.assertIsNone(store.snapshot()["next_reminder"])


if __name__ == "__main__":
    unittest.main()
