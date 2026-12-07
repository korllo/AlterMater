"""Regression tests for NWS selection, feeds and device refresh races."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import alerts, store
import server


class AlertTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        store.configure(self.root)
        store.select_device("02:00:00:00:00:44")
        alerts._active.cache_clear()
        alerts._counties.cache_clear()

    def test_pagination_ranking_expiry_and_dedup(self):
        early = {"id": "expired", "properties": {"severity": "Extreme", "expires": "2001-01-01T13:00:00-06:00"}}
        items = [{"id": str(i), "properties": {"severity": "Minor"}} for i in range(16)]
        final = {"id": "last", "properties": {"severity": "Extreme"}}
        pages = [{"features": items + [early], "pagination": {"next": alerts.BASE + "/page2"}},
                 {"features": [final, items[0]]}]
        with patch.object(alerts, "_get", side_effect=pages) as call:
            res = alerts.fetch(("area", "CA"))
            self.assertIn("area=CA", call.call_args_list[0].args[0])
        self.assertEqual(res["top"]["id"], "last")
        self.assertEqual(alerts.summarize(res)["count"], 17)

    def test_region_change_during_request_and_restart(self):
        s = store.current()
        s["alert_region"] = {"mode": "manual", "state": "CA"}
        def switch(region):
            s["alert_region"] = {"mode": "manual", "state": "NY"}
            server._reset_alert(s)
            store.bump()
            return {"top": None, "items": [], "updated": 42}
        with patch.object(alerts, "fetch", side_effect=switch):
            self.assertIsNone(server._fetch_alert())
        store.configure(self.root)
        self.assertEqual(alerts.target(store.current()), ("area", "NY"))
        self.assertEqual(store.current()["alert_status"]["state"], "pending")

    def test_alert_delivery_dedup_modes_and_region_changes(self):
        s = store.current()
        s["device"]["speech"] = True
        item = {"id": "a", "event": "Flood Warning"}
        server._set_alert_item(s, item)
        with patch.object(server.voice, "prepare_alert", return_value="a"*64) as synth:
            ident = server._queue_alert(item)
            self.assertTrue(ident)
            self.assertIsNone(server._queue_alert(item))
            self.assertTrue(server._queue_alert(item, preview=True))
            self.assertEqual(synth.call_count, 2)
        store.configure(self.root)
        s = store.current()
        self.assertIsNone(server._queue_alert(item))
        server._reset_alert(s)
        self.assertFalse(s["cmd"])
        item = {**item, "id": "b"}
        server._set_alert_item(s, item)
        s["chime"]["mode"] = "tone"
        server._queue_alert(item)
        self.assertEqual(s["cmd"][0]["command"], "ALERT:beep")
        s["chime"]["mode"] = "voice"
        item = {**item, "id": "c"}
        server._set_alert_item(s, item)
        with patch.object(server.voice, "prepare_alert", side_effect=RuntimeError("unavailable")):
            server._queue_alert(item)
            self.assertEqual(s["cmd"][0]["command"], "ALERT:voice")
            with self.assertRaises(RuntimeError):
                server._queue_alert(item, preview=True)

    def test_failure_does_not_report_all_clear(self):
        s = store.current()
        s["location"].update(city="Toronto", cc="CA", lat=43.6, lon=-79.4)
        self.assertIsNone(alerts.target(s))
        s["location"].update(city="Fairbanks", cc="US", lat=64.8, lon=-147.7)
        self.assertEqual(alerts.target(s), ("point", "64.8000,-147.7000"))
        s["alert"] = {"event": "warning", "ends": "2099-01-01T00:00:00Z"}
        with patch.object(alerts, "_get", return_value={"error": "unavailable"}):
            with self.assertRaises(RuntimeError):
                server._fetch_alert()
            self.assertTrue(s["alert"])
            self.assertEqual(s["alert_status"]["state"], "error")
            s["alert"]["ends"] = "2001-01-01T01:00:00-08:00"
            with self.assertRaises(RuntimeError):
                server._fetch_alert()
            self.assertIsNone(s["alert"])


if __name__ == "__main__":
    unittest.main()
