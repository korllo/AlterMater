"""Account and device-access regression tests. Run with python tools/test_accounts.py."""

import http.client
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


class AccountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        env = patch.dict(os.environ, ALTERMATER_DATA=cls.tmp.name, ALTERMATER_DB="sqlite",
                         ALTERMATER_STATE_DIR=str(Path(cls.tmp.name) / "runtime"))
        env.start()
        cls.addClassCleanup(env.stop)
        import api_auth
        import app_db
        import auth
        import server
        from core import store

        # Discovery may have imported server/app_db via other test modules before
        # this class started. The SQLite paths are evaluated at import time.
        root = Path(cls.tmp.name)
        isolated = patch.multiple(app_db, DATA_DIR=str(root), DB_APP=str(root / "app.db"),
                                  DB_DEMO=str(root / "demo.db"), DB_PATH=str(root / "app.db"),
                                  BACKEND="sqlite", IS_PG=False, DEMO=False, _LOCAL=None)
        isolated.start()
        cls.addClassCleanup(isolated.stop)
        cls.db, cls.auth, cls.policy = app_db, auth, api_auth
        store.configure(Path(cls.tmp.name) / "runtime")
        from core import device_access
        registry = Path(store.STATE_FILE).parent / "device-keys"
        for suffix in ("00:01", "00:02", "00:31", "00:32", "00:53", "00:54", "06:01", "06:03", "07:01",
                       "07:02", "07:04", "08:01", "08:02", "09:01", "10:01", "11:01", "11:02", "11:03", "11:04"):
            device_access.register(registry, "02:00:00:00:" + suffix)
        # The HTTP fixtures use loopback, including the LAN address in /admin/state.
        lan = patch.object(server, "_lan_ip", return_value="127.0.0.1")
        lan.start()
        cls.addClassCleanup(lan.stop)

        class QuietHandler(server.Handler):
            def log_message(self, *args):
                pass

        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        cls.worker = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.worker.start()
        cls.addClassCleanup(cls.db.set_demo, False)
        cls.addClassCleanup(cls.http.server_close)
        cls.addClassCleanup(cls.worker.join)
        cls.addClassCleanup(cls.http.shutdown)

    def account(self, role, label):
        account = self.db.create_account(label + "@example.invalid", "", label, role=role)
        return account["id"], self.session(account["id"])

    def session(self, account_id):
        token = self.auth.new_token()
        self.db.create_session(account_id, token)
        return token

    def request(self, method, path, token=None, body=None, status=200, extra_headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
        try:
            headers = {"Content-Type": "application/json", **(extra_headers or {})}
            if token:
                headers["Cookie"] = self.auth.COOKIE + "=" + token
            conn.request(method, "/api/v1/" + path, json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            payload = json.loads(response.read())
            self.assertEqual(response.status, status, (path, payload.get("error")))
            return payload, response.getheader("Allow")
        finally:
            conn.close()

    def test_first_buyer_from_email_to_bound_device(self):
        email, password = "fresh-buyer@example.invalid", "first-start-fixture"
        info = {"email": email, "password": password, "name": "New buyer"}
        with patch.object(self.policy.mailer, "configured", return_value=False):
            self.request("POST", "auth/register", body=info, status=503)
        with patch.object(self.policy.mailer, "configured", return_value=True), patch.object(self.policy.mailer, "send") as mail:
            self.request("POST", "auth/send-code", body={"email": "invalid address@example.invalid"}, status=400)
            self.request("POST", "auth/send-code", body={"email": email})
            destination, subject, plain, _ = mail.call_args.args
            self.assertEqual(destination, email)
            self.assertEqual(subject, "Your AlterMater verification code")
            code = re.search(r"\b[0-9]{6}\b", plain).group()
            wrong = "999999" if code != "999999" else "000000"
            self.request("POST", "auth/register", body=dict(info, code=wrong), status=400)
            conn = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
            try:
                conn.request("POST", "/api/v1/auth/register", json.dumps(dict(info, code=code)),
                             {"Content-Type": "application/json"})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("HttpOnly", response.getheader("Set-Cookie"))
                buyer = self.auth.parse_cookie(response.getheader("Set-Cookie"))[self.auth.COOKIE]
                response.read()
            finally:
                conn.close()
            self.request("POST", "auth/register", body=dict(info, code=code), status=400)
        self.assertEqual(self.request("GET", "portal/me", buyer)[0]["devices"], [])
        _, owner = self.account("owner", "onboarding-merchant")
        mac = "02:00:00:00:19:61"
        self.db.touch_device(mac, "tfx1-0.4.4", online=False)
        pair, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
        result, _ = self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"], "name": "Desk"})
        self.assertEqual(result["device"]["mac"], mac)
        current, _ = self.request("GET", "admin/state?mac=" + mac, buyer)
        self.assertFalse(current["device_online"])
        self.request("POST", "portal/devices/placement", buyer, {"device_id": result["device"]["id"],
                     "placement_note": "Home office", "expected_note": ""})
        self.request("POST", "auth/logout", buyer)
        self.request("GET", "portal/me", buyer, status=401)
        self.request("POST", "auth/login", body={"email": email, "password": password})

    def test_customer_root_and_separate_admin_and_developer_routes(self):
        _, owner = self.account("owner", "route-owner")
        _, customer = self.account("customer", "route-buyer")
        _, support = self.account("support", "route-support")

        def get(path, token=None):
            conn = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
            try:
                headers = {"Host": "altermater.spotairpod.com"}
                if token:
                    headers["Cookie"] = self.auth.COOKIE + "=" + token
                conn.request("GET", path, headers=headers)
                response = conn.getresponse()
                return response.status, response.getheader("Location"), response.read().decode()
            finally:
                conn.close()

        root = get("/")
        self.assertEqual(root[0], 200)
        self.assertIn('lang="en-US"', root[2])
        self.assertIn('src="/portal/portal.js?v=', root[2])
        self.assertNotIn('href="/admin/"', root[2])
        self.assertNotIn('href="/dev/"', root[2])
        self.assertEqual(get("/portal/")[2], root[2])
        self.assertEqual(get("/index.html")[2], root[2])
        self.assertEqual(get("/admin?from=bookmark")[:2], (308, "/admin/?from=bookmark"))
        self.assertEqual(get("/admin/")[0], 200)
        self.assertEqual(get("/dev")[:2], (308, "/dev/"))
        self.assertEqual(get("/dev/")[:2], (302, "/admin/login.html?next=/dev/"))
        self.assertEqual(get("/dev/", customer)[0], 403)
        self.assertEqual(get("/dev/", support)[0], 403)
        self.assertEqual(get("/dev/", owner)[0], 200)

    def test_demo_with_pg_configured(self):
        original = self.db.BACKEND
        try:
            self.db.BACKEND = "postgres"
            self.db.set_demo(True)
            self.assertEqual(self.db.db().__class__.__module__, "sqlite3")
            self.assertEqual(self.db.accounts(size=50)["total"], 12)
        finally:
            self.db.BACKEND = original
            self.db.set_demo(False)
        self.assertIsNone(self.db.by_email(self.db.NAMES[0][0]))

    def test_binding_and_target_selection(self):
        _, owner = self.account("owner", "devices-admin")
        _, buyer = self.account("customer", "screens")
        self.assertEqual(self.request("GET", "portal/bind", status=405)[1], "POST")
        self.assertEqual(self.request("POST", "device/bindcode", status=405)[1], "GET")
        self.assertEqual(self.request("GET", "portal/me", buyer)[0]["devices"], [])
        targets = {"02:00:00:00:00:01": 29, "02:00:00:00:00:02": 68}
        for mac, volume in targets.items():
            self.db.touch_device(mac, "fixture")
            pair, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
            bound, _ = self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
            self.assertEqual(bound["device"]["mac"], mac)
            self.assertNotIn("bind_code", bound["device"])
            self.request("POST", "admin/chime?mac=" + mac, buyer, {"volume": volume})
        for mac, volume in targets.items():
            state, _ = self.request("GET", "admin/state?mac=" + mac, buyer)
            self.assertEqual(state["device"]["mac"], mac)
            self.assertEqual(state["chime"]["volume"], volume)
            self.assertNotIn("cmd", state)

    def test_display_pairing_code_requires_device_key_and_expires(self):
        from core import device_access, store

        mac = "02:00:00:00:12:01"
        key = "12" * 32
        registry = Path(store.STATE_FILE).parent / "device-keys"
        device_access.register(registry, mac, device_access.digest(key))
        headers = {"X-TFX-Device-Key": key}
        sync = f"device/sync?mac={mac}&fw=tfx1-0.4.12&pairing=1"
        _, owner = self.account("owner", "pairing-012-owner")
        _, buyer = self.account("customer", "pairing-012-buyer")

        refused, _ = self.request("GET", sync, status=401)
        self.assertNotIn("pairing_code", refused)
        self.assertNotIn("pairing_bound", refused)
        first, _ = self.request("GET", sync, extra_headers=headers)
        code = first["pairing_code"]
        self.assertRegex(code, r"^[A-Z]{4}$")
        self.assertGreater(first["pairing_expires"], self.db.now())
        merchant, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
        self.assertEqual(merchant["bind"]["code"], code)
        unchanged, _ = self.request("GET", sync + "&rev=" + str(first["rev"]), extra_headers=headers)
        self.assertEqual(unchanged["pairing_code"], code)

        self.db.ex("UPDATE devices SET bind_deadline=? WHERE mac=?", (self.db.now() - 1, mac))
        self.request("POST", "portal/bind", buyer, {"code": code}, status=400)
        renewed, _ = self.request("GET", sync, extra_headers=headers)
        self.assertNotEqual(renewed["pairing_code"], code)
        self.db.ex("UPDATE devices SET bind_code=? WHERE mac=?", ("SSAB", mac))
        self.request("POST", "portal/bind", buyer, {"code": "\u00dfAB"}, status=400)
        self.db.ex("UPDATE devices SET bind_code=? WHERE mac=?", (renewed["pairing_code"], mac))
        entered = {"code": renewed["pairing_code"].lower()}
        bound, _ = self.request("POST", "portal/bind", buyer, entered)
        self.assertEqual(bound["device"]["mac"], mac)
        self.request("POST", "portal/bind", buyer, entered, status=400)
        paired, _ = self.request("GET", sync, extra_headers=headers)
        self.assertEqual(paired["pairing_code"], "")
        self.assertTrue(paired["pairing_bound"])

    def test_setup_pairing_code_survives_reconnect_and_cannot_claim_paired_display(self):
        from core import device_access, store

        mac = "02:00:00:00:12:02"
        key = "34" * 32
        device_access.register(Path(store.STATE_FILE).parent / "device-keys", mac, device_access.digest(key))
        sync = f"device/sync?mac={mac}&pairing=1&offline_pairing=1"
        headers = {"X-TFX-Device-Key": key}
        _, buyer = self.account("customer", "setup-code-buyer")
        _, other = self.account("customer", "setup-code-other")
        code = device_access.setup_pairing_code(key)
        self.assertRegex(code, r"^[A-Z2-9]{6}$")
        self.request("POST", "portal/bind", buyer, {"code": code}, status=400)
        first, _ = self.request("GET", sync, extra_headers=headers)
        self.assertEqual(first["pairing_code"], code)
        self.assertFalse(first["pairing_bound"])

        self.db.ex("UPDATE devices SET bind_deadline=? WHERE mac=?", (self.db.now() - 1, mac))
        self.request("POST", "portal/bind", buyer, {"code": code}, status=400)
        again, _ = self.request("GET", sync, extra_headers=headers)
        self.assertEqual(again["pairing_code"], code)
        bound, _ = self.request("POST", "portal/bind", buyer, {"code": code})
        self.assertEqual(bound["device"]["mac"], mac)
        paired, _ = self.request("GET", sync, extra_headers=headers)
        self.assertTrue(paired["pairing_bound"])
        self.assertEqual(paired["pairing_code"], "")
        self.request("POST", "portal/bind", other, {"code": code}, status=400)

    def test_four_letter_setup_code_matches_firmware_and_keeps_legacy_format(self):
        from core import device_access, store

        mac = "02:00:00:00:12:03"
        key = "34" * 32
        vector = device_access.setup_pairing_code(key, short=True)
        self.assertEqual(vector, "TMSE")
        self.assertRegex(device_access.setup_pairing_code(key), r"^[A-Z2-9]{6}$")

        device_access.register(Path(store.STATE_FILE).parent / "device-keys", mac, device_access.digest(key))
        _, buyer = self.account("customer", "four-letter-setup-buyer")
        headers = {"X-TFX-Device-Key": key}
        route = f"device/sync?mac={mac}&fw=tfx1-0.4.16&pairing=1&offline_pairing=2"
        self.request("POST", "portal/bind", buyer, {"code": vector}, status=400)
        sync, _ = self.request("GET", route, extra_headers=headers)
        self.assertEqual(sync["pairing_code"], vector)
        self.assertFalse(sync["pairing_bound"])

        self.db.ex("UPDATE devices SET bind_deadline=? WHERE mac=?", (self.db.now() - 1, mac))
        self.request("POST", "portal/bind", buyer, {"code": vector}, status=400)
        renewed, _ = self.request("GET", route, extra_headers=headers)
        self.assertEqual(renewed["pairing_code"], vector)
        bound, _ = self.request("POST", "portal/bind", buyer, {"code": vector})
        self.assertEqual(bound["device"]["mac"], mac)
        paired, _ = self.request("GET", route, extra_headers=headers)
        self.assertTrue(paired["pairing_bound"])
        self.assertEqual(paired["pairing_code"], "")

    def test_device_placement_follows_device_and_owner(self):
        aid, buyer = self.account("customer", "placement-buyer")
        _, stranger = self.account("customer", "placement-other")
        _, merchant = self.account("owner", "placement-merchant")
        _, viewer = self.account("viewer", "placement-viewer")
        devices = []
        for mac in ("02:00:00:19:01:01", "02:00:00:19:01:02"):
            self.db.touch_device(mac, "fixture")
            pair, _ = self.request("GET", "device/bindcode?mac=" + mac, merchant)
            result, _ = self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
            devices.append(result["device"]["id"])
        url = "portal/devices/placement"
        body = dict(device_id=devices[0], placement_note="  书房  ", expected_note="")
        self.request("POST", url, stranger, dict(body, account=aid), status=404)
        self.request("POST", url, None, body, status=401)
        self.request("POST", url, buyer, dict(body, placement_note="a"*81), status=400)
        self.request("POST", url, buyer, body)
        self.request("POST", url, buyer, body, status=409)
        self.db.touch_device("02:00:00:19:01:01", "new-fw")
        rooms = {d["id"]: d["placement_note"] for d in self.request("GET", "portal/me", buyer)[0]["devices"]}
        self.assertEqual(rooms, {devices[0]: "书房", devices[1]: ""})
        move = dict(body, placement_note="Office 914", expected_note="书房")
        self.request("POST", "mch/devices/placement", viewer, move, status=403)
        self.request("POST", "mch/devices/placement", merchant, move)
        rows = self.request("GET", "mch/devices?q=Office%20914", merchant)[0]["items"]
        self.assertEqual([d["id"] for d in rows], devices[:1])
        self.request("POST", url, buyer, dict(body, placement_note="", expected_note="Office 914"))
        self.assertTrue(all(not d["placement_note"] for d in self.request("GET", "portal/me", buyer)[0]["devices"]))

    def test_display_starts_in_english_and_honors_language_changes(self):
        from core import store

        _, owner = self.account("owner", "display-language")
        mac = "02:00:00:00:00:54"
        self.db.touch_device(mac, "tfx1-0.4.3")
        store.select_device(mac)
        state = store.current()
        self.assertEqual(state["locale"], "en-US")
        state["weather"].update(city="上海", text="多云", temp=18)
        state["todos"] = [{"id": 1, "text": "用户填写的待办", "done": False}]

        def poll():
            return self.request("GET", "device/sync?mac=" + mac + "&fw=tfx1-0.4.3")[0]

        payload = poll()
        self.assertEqual(payload["i18n"]["locale"], "en-US")
        self.assertEqual((payload["weather"]["city"], payload["weather"]["text"]), ("Shanghai", "Partly cloudy"))
        self.assertEqual(state["weather"]["text"], "多云")
        self.assertEqual(payload["todos"][0]["text"], "用户填写的待办")
        self.request("POST", "admin/locale?mac=" + mac, owner, {"locale": "zh-CN"})
        payload = poll()
        self.assertEqual(payload["i18n"]["locale"], "zh-CN")
        self.assertEqual((payload["weather"]["city"], payload["weather"]["text"]), ("上海", "多云"))

    def test_alert_regions_for_bound_devices(self):
        from core import alerts, store
        from unittest.mock import patch
        _, buyer = self.account("customer", "alert-regions")
        _, owner = self.account("owner", "alerts-admin")
        _, viewer = self.account("viewer", "alerts-viewer")
        mac, other = "02:00:00:00:00:31", "02:00:00:00:00:32"
        for target in (mac, other):
            self.db.touch_device(target, "fixture")
            pair, _ = self.request("GET", "device/bindcode?mac=" + target, owner)
            self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
        store.select_device(mac)
        store.current()["location"].update(city="上海", cc="CN", lat=31.23, lon=121.47, utc_offset=28800)
        ep = "admin/alert/region?mac=" + mac
        manual = {"mode": "manual", "state": "CA", "county": "CAC075"}
        self.request("POST", ep, viewer, manual, status=403)
        self.request("POST", ep, body=manual, status=401)
        self.request("POST", "admin/alert/region?mac=02:00:00:00:00:99", buyer, manual, status=403)
        self.request("POST", ep, buyer, {**manual, "county": "NYC001"}, status=400)
        states, _ = self.request("GET", "admin/alert/counties?mac=" + mac, buyer)
        self.assertEqual(len(states["states"]), 51)
        with patch.object(alerts, "counties", return_value={"CAC075": "San Francisco"}):
            self.request("POST", ep, buyer, {**manual, "county": "CAC999"}, status=400)
            self.request("POST", ep, buyer, manual)
        feature = {"id": "fixture", "properties": {"severity": "Severe", "event": "Test warning"}}
        with patch.object(alerts, "_features", return_value=[feature]) as nws:
            self.request("POST", "admin/alert/refresh?mac=" + mac, buyer)
            self.assertIn("zone=CAC075", nws.call_args.args[0])
        wire = store.snapshot()
        self.assertEqual((wire["location"]["city"], wire["location"]["utc_offset"]), ("上海", 28800))
        self.assertEqual(wire["alert"]["event"], "Test warning")
        self.assertEqual(self.request("GET", "admin/state?mac=" + other, buyer)[0]["alert_region"]["mode"], "auto")
        self.request("POST", ep, buyer, {"mode": "manual", "state": "TX"})
        self.assertIsNone(store.current()["alert"])
        self.assertEqual(alerts.target(store.current()), ("area", "TX"))
        self.request("POST", ep, buyer, {"mode": "auto"})
        self.assertIsNone(alerts.target(store.current()))
        self.assertEqual(store.current()["alert_status"]["state"], "outside")

    def test_english_preview_and_device_result(self):
        import hashlib
        import time
        from unittest.mock import patch
        from core import store, voice
        _, buyer = self.account("customer", "english-alerts")
        _, owner = self.account("owner", "english-admin")
        mac = "02:00:00:00:00:53"
        self.db.touch_device(mac, "fixture")
        pair, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
        self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
        store.select_device(mac)
        s = store.current()
        s["alert_item"] = {"id": "fixture", "event": "Flood Warning", "area": "Jackson, AR"}
        s["device"]["last_seen"] = time.time()
        endpoint = "admin/alert/preview?mac=" + mac
        self.request("POST", endpoint, buyer, {}, status=409)
        poll = "device/sync?mac=" + mac + "&cap=ack1&speech=1&voice16=1"
        self.request("GET", poll)
        payload = bytes(range(256)) * 80
        digest = hashlib.sha256(payload).hexdigest()
        with patch.object(voice, "_synthesize", return_value=payload) as engine:
            queued, _ = self.request("POST", endpoint, buyer, {})
            self.assertTrue(engine.call_args.kwargs["wideband"])
        sync, _ = self.request("GET", poll)
        self.assertEqual(sync["cmd"], ["VOICE16:" + digest])
        self.assertEqual(sync["cmd_id"], queued["id"])
        self.assertEqual(sync["cmd_alert"], {"event": "Flood Warning", "severity": "", "area": "Jackson, AR", "ends": "", "preview": True})
        self.request("GET", poll + "&alert_playing=" + queued["id"] + "&alert_elapsed=1250")
        now_playing = self.request("GET", "admin/state?mac=" + mac, buyer)[0]["alert_playback"]
        self.assertEqual(now_playing["event"], "Flood Warning")
        self.assertGreaterEqual(now_playing["elapsed_ms"], 1250)
        data = bytearray()
        while len(data) < len(payload):
            conn = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
            try:
                conn.request("GET", f"/api/v1/device/voice/{digest}?offset={len(data)}")
                reply = conn.getresponse()
                self.assertEqual(reply.status, 200)
                self.assertEqual(int(reply.getheader("X-Voice-Size")), len(payload))
                data.extend(reply.read())
            finally:
                conn.close()
        self.assertEqual(bytes(data), payload)
        self.request("GET", poll + "&ack=" + queued["id"] + "&speech_result=dynamic_ok&speech_id=" + queued["id"])
        self.assertFalse(s["cmd"])
        self.assertEqual(s["device"]["diag"]["speech_result"], "dynamic_ok")
        self.assertNotIn("alert_playback", self.request("GET", "admin/state?mac=" + mac, buyer)[0])

    def test_reminder_settings_capacity_and_capability_protocol(self):
        import time
        _, buyer = self.account("customer", "clock-buyer")
        _, owner = self.account("owner", "clock-admin")
        _, viewer = self.account("viewer", "clock-reader")
        mac = "02:00:00:00:06:01"
        self.db.touch_device(mac, "fixture")
        pair, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
        self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
        params = "?mac=" + mac
        quiet = {"start": "21:15", "end": "07:30", "enabled": True, "hide_labels": False}
        self.request("POST", "admin/quiet" + params, body=quiet, status=401)
        self.request("POST", "admin/quiet" + params, viewer, quiet, status=403)
        self.request("POST", "admin/quiet?mac=02:00:00:00:06:02", buyer, quiet, status=403)
        self.request("POST", "admin/quiet" + params, buyer, {"start": "25:00"}, status=400)
        saved, _ = self.request("POST", "admin/quiet" + params, buyer, quiet)
        self.assertEqual(saved["quiet"]["end"], "07:30")
        self.request("POST", "admin/timezone" + params, buyer, {"utc_offset": 99999999}, status=400)
        alarm = "admin/alarm" + params
        timer = "admin/timer" + params
        self.request("POST", alarm, buyer, {"action": "add", "days": [7]}, status=400)
        later = time.strftime("%H:%M", time.gmtime(time.time() + 9*3600))
        for i in range(16):
            added, _ = self.request("POST", alarm, buyer, {"action": "add", "time": later, "label": str(i)})
        self.assertEqual(len({a["id"] for a in added["alarms"]}), 16)
        self.request("POST", alarm, buyer, {"action": "add"}, status=400)
        for i in range(8):
            self.request("POST", timer, buyer, {"action": "start", "total_sec": 180})
        self.request("POST", timer, buyer, {"action": "start", "total_sec": 180}, status=400)
        self.request("POST", timer, buyer, {"action": "pause"})
        paused, _ = self.request("GET", "device/sync" + params + "&cap=ack1&reminders=1")
        self.assertFalse(paused["timers"][-1]["running"])
        self.assertNotIn("completed_deadline", paused["timers"][-1])
        self.request("POST", timer, buyer, {"action": "resume"})
        due = int(time.time()) + 20
        sync = params + "&cap=ack1&reminders=1&focus_state=running&focus_remain=20&focus_due=" + str(due)
        snap, _ = self.request("GET", "device/wait" + sync + "&t=1")
        self.assertTrue(snap["local_reminders"])
        self.assertEqual(len(snap["alarms"]), 16)
        self.assertEqual(len({t["id"] for t in snap["timers"] if t["deadline"] > 0}), 8)
        self.assertFalse(snap["quiet"]["hide_labels"])
        state, _ = self.request("GET", "admin/state" + params, buyer)
        self.assertTrue(state["device"]["reminders"])
        self.assertEqual(state["device"]["focus"]["due"], due)
        self.assertEqual(state["next_reminder"]["due"], due)
        old, _ = self.request("GET", "device/wait" + params + "&t=1&rev=" + str(snap["rev"]))
        self.assertFalse(old["local_reminders"])
        state, _ = self.request("GET", "admin/state" + params, buyer)
        self.assertNotIn("focus", state["device"])
        self.assertFalse(state["device"]["reminders"])

    def test_firmware_release_and_receipts_for_bound_devices(self):
        import hashlib
        import server
        from core import store
        mac, other = "02:00:00:00:08:01", "02:00:00:00:08:02"
        _, buyer = self.account("customer", "firmware-buyer")
        _, owner = self.account("owner", "firmware-owner")
        _, viewer = self.account("viewer", "firmware-viewer")
        self.db.touch_device(mac, "fixture")
        self.db.touch_device(other, "fixture")
        pair, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
        self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
        release = "tfx1-0.4.2"
        q, op = "?mac=" + mac, "admin/firmware?mac=" + mac
        fwdir = Path(self.tmp.name) / "firmware"
        fwdir.mkdir()
        binary = b"fixture TFX1_RELEASE=tfx1-0.4.2\0"
        digest = hashlib.sha256(binary).hexdigest()
        image = fwdir / (digest + ".bin")
        manifest = {"version": release, "sha256": digest, "url": "/firmware/" + image.name, "size": len(binary)}
        self.enterContext(patch.object(server, "FW_DIR", str(fwdir)))
        self.enterContext(patch.object(server, "RELEASE_ORIGIN", "https://release.example.invalid"))
        def sync(target=mac, fw="tfx1-0.4.1", extra=""):
            return self.request("GET", "device/sync?mac=" + target + "&fw=" + fw + "&cap=ack1" + extra)[0]
        def event(target=mac, **fields):
            return self.request("POST", "device/event", body={"mac": target, **fields})[0]
        def state():
            return self.request("GET", op, buyer)[0]["firmware"]
        self.request("GET", op, status=401)
        self.request("POST", op, viewer, {}, status=403)
        self.request("POST", "admin/firmware?mac=" + other, buyer, {}, status=403)
        self.request("POST", "mch/firmware/push" + q, buyer, {}, status=403)
        self.request("POST", "admin/command" + q, buyer, {"cmd": "OTA:fixture"}, status=403)
        self.request("POST", "admin/command" + q, owner, {"cmd": "OTA:fixture"}, status=400)
        self.assertEqual(state()["status"], "idle")
        (fwdir / "manifest.json").write_text(json.dumps(manifest))
        image.write_bytes(b"x" * len(binary))
        self.assertEqual(state()["status"], "idle")
        image.write_bytes(binary)
        self.assertEqual(state()["status"], "offline")
        self.request("GET", "device/sync" + q + "&fw=tfx1-0.3.5")
        self.assertEqual(state()["status"], "unsupported")
        sync(fw=release)
        self.assertEqual(state()["status"], "up_to_date")
        self.request("POST", op, buyer, {}, status=409)
        sync()
        self.assertTrue(state()["can_update"])
        self.request("POST", op, buyer, {"url": "/other.bin"}, status=400)
        self.assertEqual(self.request("POST", op, buyer, {})[0]["firmware"]["status"], "queued")
        again, _ = self.request("POST", "mch/firmware/push" + q, owner, {})
        self.assertEqual(again["firmware"]["status"], "queued")
        self.assertEqual(len(store.for_device(mac)["cmd"]), 1)
        # A 0.4.1 reboot may change negotiated capabilities on its first long
        # poll. Forcing a full response must retain the actual revision of -1.
        path = "device/wait" + q + "&fw=tfx1-0.4.1&cap=ack1&page_layout=1&t=1&rev="
        cold = self.request("GET", path + "-1")[0]
        self.assertEqual(cold["cmd"], [])
        self.assertIn("i18n", cold)
        self.assertEqual(store.for_device(mac)["_firmware_update"]["offers"], 0)
        wire = self.request("GET", path + str(cold["rev"]))[0]
        self.assertNotIn("i18n", wire)
        self.assertEqual(wire["cmd"], ["OTA:https://release.example.invalid" + manifest["url"] +
                                      "#" + str(len(binary)) + "#" + digest + "#" + release])
        ident = wire["cmd_id"]
        self.assertEqual(state()["status"], "installing")
        sync(other, release)
        self.assertEqual(state()["status"], "installing")
        event(type="ota_ok", fw="tfx1-0.4.1", cmd_id=ident)
        event(type="ota_fail_6", fw="tfx1-0.4.1", cmd_id="other-attempt")
        self.assertEqual(state()["status"], "installing")
        event(type="ota_fail_6", fw="tfx1-0.4.1")
        self.assertEqual(state()["status"], "failed")
        self.assertTrue(state()["can_update"])
        self.assertFalse(store.for_device(mac)["cmd"])
        self.request("POST", op, buyer, {})
        retry = sync()["cmd_id"]
        self.assertNotEqual(retry, ident)
        event(type="ota_fail_6", fw="tfx1-0.4.1", cmd_id=ident)
        event(type="ota_fail_6", fw="tfx1-0.4.1")
        event(type="ota_progress", fw="tfx1-0.4.1", cmd_id=retry, target_version=release, progress=75)
        event(type="ota_progress", fw="tfx1-0.4.1", cmd_id=retry, target_version=release, progress=25)
        self.assertEqual(state()["progress"], 75)
        self.assertFalse(sync(extra="&ack=" + retry)["cmd"])
        self.assertEqual(state()["status"], "installing")
        event(type="ota_ok", fw=release, cmd_id=ident)
        self.assertEqual(state()["status"], "installing")
        self.assertFalse(sync(fw=release)["cmd"])
        self.assertEqual((state()["status"], state()["current"]), ("succeeded", release))
        event(type="ota_ok", fw=release, cmd_id=retry, target_version=release)
        self.request("POST", op, buyer, {}, status=409)
        sync(other)
        merchant, _ = self.request("POST", "mch/firmware/push?mac=" + other, owner, {})
        self.assertEqual(merchant["firmware"]["status"], "queued")
        issued = sync(other)["cmd_id"]
        with store.LOCK:
            store.select_device(other)
            other_state = store.current()
            old = other_state["_firmware_update"]
            now = store.now_ts()
            old.pop("offer_limit")
            old.update(offers=2, started_at=now-500, last_offer=now-495, deadline=now+400)
            other_state["cmd"] = []
            store.save()
        before, _ = self.request("GET", "admin/firmware?mac=" + other, owner)
        self.assertFalse(before["firmware"]["delivery_confirmed"])
        self.assertFalse(store.for_device(other)["cmd"])
        self.assertFalse(sync(other, "")["cmd"])
        restored = sync(other)
        self.assertEqual(restored["cmd_id"], issued)
        self.assertEqual(restored["cmd"], wire["cmd"])
        self.assertFalse(sync(other, extra="&ack=" + issued)["cmd"])
        confirmed, _ = self.request("GET", "admin/firmware?mac=" + other, owner)
        self.assertTrue(confirmed["firmware"]["delivery_confirmed"])
        self.assertEqual(confirmed["firmware"]["status"], "installing")
        # An independent unacknowledged attempt on the buyer's device has used
        # its last offer. Polling the portal cannot manufacture device evidence.
        sync()
        self.request("POST", op, buyer, {})
        last = sync()["cmd_id"]
        device_state = store.for_device(mac)
        with store.LOCK:
            old = device_state["_firmware_update"]
            old.update(offer_limit=old["offers"], last_offer=store.now_ts()-180)
        for _ in range(3):
            self.assertEqual(state()["status"], "installing")
        self.assertNotIn("legacy_idle_since", old)
        sync(extra="&rev=" + str(device_state["rev"]))
        self.assertIn("legacy_idle_since", old)
        with store.LOCK:
            old["legacy_idle_since"] -= 31
        self.assertEqual(state()["status"], "installing")
        sync(extra="&rev=" + str(device_state["rev"]))
        self.assertTrue(state()["can_update"])
        self.assertEqual(state()["status"], "failed")
        sync(fw=release, extra="&ack=" + last)
        self.assertEqual(state()["status"], "succeeded")



    def test_page_layout_management_and_device_compatibility(self):
        from core import page_layout
        _, buyer = self.account("customer", "page-order-buyer")
        _, owner = self.account("owner", "page-order-admin")
        _, viewer = self.account("viewer", "page-order-viewer")
        mac, second = "02:00:00:00:07:01", "02:00:00:00:07:02"
        for target in (mac, second):
            self.db.touch_device(target, "fixture")
            pair, _ = self.request("GET", "device/bindcode?mac=" + target, owner)
            self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
        q = "?mac=" + mac
        ep = "admin/pages" + q
        get = lambda: self.request("GET", "admin/state" + q, buyer)[0]
        order = ["timer", "weather"]
        default = list(page_layout.DEFAULT)
        self.assertEqual(get()["pages"]["display_order"], default)
        self.assertFalse(get()["device"]["page_layout"])
        self.request("POST", ep, body={"display_order": order}, status=401)
        self.request("POST", ep, viewer, {"display_order": order}, status=403)
        self.request("POST", "admin/pages?mac=02:00:00:00:07:03", buyer, {"display_order": order}, status=403)
        for body in ({}, [], {"display_order": []}, {"display_order": ["clock", "clock"]},
                     {"display_order": ["clock", {}]}, {"display_order": ["missing"]},
                     {"display_order": order, "expected_order": "clock"}):
            with self.subTest(body=body):
                self.request("POST", ep, buyer, body, status=400)
        saved, _ = self.request("POST", ep, buyer, {"display_order": order, "expected_order": default})
        stale, _ = self.request("POST", ep, buyer, {"display_order": ["agent"], "expected_order": default}, status=409)
        self.assertEqual(stale["pages"], saved["pages"])
        replay, _ = self.request("POST", ep, buyer, {"display_order": order, "expected_order": default})
        self.assertEqual(replay["rev"], saved["rev"])
        self.assertEqual(replay["pages"]["current"], "timer")
        self.assertEqual(self.request("GET", "admin/state?mac=" + second, buyer)[0]["pages"]["display_order"], default)
        self.request("POST", "admin/page" + q, buyer, {"page": "clock", "force": True}, status=400)
        self.request("POST", "admin/patch" + q, buyer,
                     {"pages": {"current": "clock"}, "settings": {"brightness": 99}}, status=400)
        self.assertNotEqual(get()["settings"]["brightness"], 99)
        new, _ = self.request("GET", "device/wait" + q + "&page_layout=1&cap=ack1&t=1")
        self.assertTrue(get()["device"]["page_layout"])
        self.assertEqual(new["cmd"], ["PAGE:timer"])
        self.assertEqual(new["pages"]["display_order"], order)
        self.request("GET", "device/sync" + q + "&cap=ack1&page_layout=1&ack=" + new["cmd_id"])
        event = lambda **kw: self.request("POST", "device/event", body={"mac": mac, **kw})
        event(type="page_change", page="weather", rev=new["rev"])
        self.assertEqual(get()["pages"]["current"], "weather")
        self.request("POST", "admin/page" + q, buyer, {"page": "weather"})
        nav, _ = self.request("GET", "device/sync" + q + "&page_layout=1&cap=ack1")
        self.assertEqual(nav["cmd"], ["PAGE:weather"])
        self.request("GET", "device/sync" + q + "&cap=ack1&page_layout=1&ack=" + nav["cmd_id"])
        event(type="page_change", page="timer", rev=new["rev"])
        self.assertEqual(get()["pages"]["current"], "weather")
        self.request("GET", "device/wait" + q + "&t=1&page=clock")
        self.assertFalse(get()["device"]["page_layout"])
        event(type="face_change", page="clock", face="rings")
        event(type="page_change", page="clock")
        state = get()
        self.assertEqual(state["pages"]["current"], "weather")
        self.assertEqual(state["pages"]["display_order"], order)
        self.request("POST", "admin/patch" + q, buyer,
                     {"pages": {"display_order": ["weather", "clock"], "current": "clock"}})
        back, _ = self.request("GET", "device/sync" + q)
        self.assertEqual(back["cmd"], ["PAGE:clock"])
        event(type="face_change", page="clock", face="analog")
        self.assertEqual(get()["face"], "analog")

    def test_two_page_editors_race_with_the_same_expected_order(self):
        from concurrent.futures import ThreadPoolExecutor
        from core import page_layout
        _, buyer = self.account("customer", "page-race-buyer")
        _, owner = self.account("owner", "page-race-admin")
        mac = "02:00:00:00:07:04"
        self.db.touch_device(mac, "fixture")
        pair, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
        self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
        ready = threading.Barrier(2)
        def save(order):
            conn = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
            try:
                ready.wait(3)
                conn.request("POST", "/api/v1/admin/pages?mac=" + mac,
                             json.dumps({"expected_order": list(page_layout.DEFAULT), "display_order": order}),
                             {"Cookie": self.auth.COOKIE + "=" + buyer, "Content-Type": "application/json"})
                response = conn.getresponse()
                return response.status, json.loads(response.read())["pages"]["display_order"]
            finally:
                conn.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = list(pool.map(save, (["market", "clock"], ["timer", "clock"])))
        self.assertEqual(sorted(code for code, _ in writes), [200, 409])
        self.assertEqual(writes[0][1], writes[1][1])
        final, _ = self.request("GET", "admin/state?mac=" + mac, buyer)
        self.assertEqual(final["pages"]["display_order"], writes[0][1])
        self.assertEqual(final["pages"]["current"], "clock")

    def test_device_name_and_revocable_hook_relay_reach_only_paired_display(self):
        from core import agent_hooks
        _, owner = self.account("owner", "lights-owner")
        _, buyer = self.account("customer", "lights-buyer")
        _, other = self.account("customer", "lights-other")
        mac = "02:00:00:00:10:01"
        self.db.touch_device(mac, "")
        query = "?mac=" + mac
        pair = self.request("GET", "device/bindcode" + query, owner)[0]["bind"]
        device = self.request("POST", "portal/bind", buyer, {"code": pair["code"]})[0]["device"]
        name_route = "portal/devices/name"
        change = {"device_id": device["id"], "expected_name": device["name"], "name": "Studio Display"}
        self.request("POST", name_route, other, change, status=404)
        self.request("POST", name_route, buyer, {**change, "name": "坏" * 23}, status=400)
        self.assertEqual(self.request("POST", name_route, buyer, change)[0]["name"], "Studio Display")
        self.request("POST", name_route, buyer, {**change, "name": "Desk"}, status=409)
        sync = "device/sync" + query + "&cap=ack1&page_layout=1&fw=tfx1-0.4.10"
        first = self.request("GET", sync)[0]
        self.assertEqual(first["device_name"], "Studio Display")
        link = "portal/agent-link" + query
        self.request("POST", link, other, {"action": "create"}, status=403)
        secret = self.request("POST", link, buyer, {"action": "create"})[0]["token"]
        self.assertNotIn("token", self.request("GET", link, buyer)[0])
        report = "agent/status"
        headers = {"Authorization": "Bearer " + secret}
        self.request("POST", report, body={"mac": mac, "state": "working"}, status=401)
        self.request("POST", report, body={"mac": "02:00:00:00:00:31", "state": "working"}, status=401, extra_headers=headers)
        for event, expected in (("working", "thinking"), ("waiting", "confirm"), ("done", "done")):
            self.request("POST", report, body={"mac": mac, "state": event}, extra_headers=headers)
            snap = self.request("GET", sync + "&rev=" + str(first["rev"]))[0]
            self.assertEqual((snap["agent"]["slot"], snap["agent"]["state"]), ("Hook", expected))
            first = snap
        public = self.request("GET", "admin/state" + query, buyer)[0]
        self.assertNotIn("_agent_link", public)
        self.assertNotIn(secret, json.dumps(public))
        with patch.object(agent_hooks, "_leases", {}):
            expired = self.request("GET", sync + "&rev=" + str(first["rev"]))[0]
        self.assertEqual(expired["agent"]["state"], "idle")
        self.request("POST", link, buyer, {"action": "revoke"})
        self.request("POST", report, body={"mac": mac, "state": "done"}, status=401, extra_headers=headers)

    def test_desktop_pairing_nearby_delivery_and_new_display_binding(self):
        _, owner = self.account("owner", "desktop-legacy-owner")
        _, buyer = self.account("customer", "desktop-buyer")
        _, other = self.account("customer", "desktop-other")
        first, second, new, foreign = (f"02:00:00:00:11:{i:02d}" for i in range(1, 5))
        for mac in (first, second, new, foreign):
            self.request("GET", f"device/sync?mac={mac}&fw=tfx1-0.4.11")
        def bind(mac, account):
            code = self.db.ensure_bind_code(mac)["code"]
            self.request("POST", "portal/bind", account, {"mac": mac, "code": code})
        bind(first, buyer)
        bind(second, buyer)
        bind(foreign, other)
        headers = {"Authorization": "Bearer " + "r" * 43}
        endpoint = "portal/desktop-agent"
        request = self.request("POST", "agent/desktop/start", body={}, status=201, extra_headers=headers)[0]["request"]
        exchange = "agent/desktop/exchange"
        report = "agent/desktop/status"
        approval = {"action": "approve", "request": request}
        self.request("POST", endpoint, body=approval, status=401)
        self.assertFalse(self.request("POST", exchange, body={"request": request}, extra_headers=headers)[0]["paired"])
        self.request("POST", endpoint, buyer, approval)
        self.request("POST", endpoint, other, approval, status=404)
        self.request("POST", exchange, body={"request": request}, status=404,
                     extra_headers={"Authorization": "Bearer " + "x" * 43})
        self.assertTrue(self.request("POST", exchange, body={"request": request}, extra_headers=headers)[0]["paired"])
        self.assertEqual(self.request("GET", endpoint + "?request=" + request, buyer)[0]["request_state"], "paired")
        self.request("POST", f"admin/agent?mac={first}", owner, {"state": "thinking", "slot": ""})
        self.request("POST", report, body={"state": "idle", "nearby": [first], "has_recent_events": False},
                     extra_headers=headers)
        self.assertEqual(self.request("GET", f"device/sync?mac={first}&fw=tfx1-0.4.11")[0]["agent"]["state"], "idle")
        self.assertIs(self.request("GET", endpoint, buyer)[0]["has_recent_events"], False)
        self.request("POST", report, body={"state": "waiting", "nearby": [first, second, new, foreign]}, extra_headers=headers)
        status = self.request("GET", endpoint, buyer)[0]
        self.assertEqual(status["state"], "waiting")
        self.assertEqual(status["unbound"], [{"mac": new}])
        self.assertTrue(all(row["nearby"] for row in status["displays"]))
        for mac, expected in ((first, "confirm"), (second, "confirm"), (foreign, "idle"), (new, "idle")):
            self.assertEqual(self.request("GET", f"device/sync?mac={mac}&fw=tfx1-0.4.11")[0]["agent"]["state"], expected)
        code = self.db.ensure_bind_code(new)["code"]
        self.request("POST", "portal/bind", buyer, {"mac": foreign, "code": code}, status=400)
        self.request("POST", "portal/bind", buyer, {"mac": new, "code": code})
        self.request("POST", report, body={"state": "done", "nearby": [first, new]}, extra_headers=headers)
        self.assertEqual(self.request("GET", f"device/sync?mac={second}&fw=tfx1-0.4.11")[0]["agent"]["state"], "idle")
        self.assertEqual(self.request("GET", f"device/sync?mac={new}&fw=tfx1-0.4.11")[0]["agent"]["state"], "done")
        self.request("POST", endpoint, buyer, {"action": "disconnect"})
        self.request("POST", report, body={"state": "done", "nearby": [first]}, status=401, extra_headers=headers)
        self.assertEqual(self.request("GET", f"device/sync?mac={first}&fw=tfx1-0.4.11")[0]["agent"]["state"], "idle")

    def test_market_preferences_and_legacy_device_payload(self):
        from core import store
        _, buyer = self.account("customer", "market-buyer")
        _, owner = self.account("owner", "market-admin")
        _, viewer = self.account("viewer", "market-viewer")
        mac, second = "02:00:00:00:09:01", "02:00:00:00:08:02"
        self.db.touch_device(mac, "fixture")
        pair, _ = self.request("GET", "device/bindcode?mac=" + mac, owner)
        self.request("POST", "portal/bind", buyer, {"code": pair["bind"]["code"]})
        query = "?mac=" + mac
        endpoint = "admin/market/preferences" + query
        initial, _ = self.request("GET", endpoint, buyer)
        self.request("GET", endpoint, viewer, status=403)
        self.request("GET", "admin/market/preferences?mac=" + second, buyer, status=403)
        with patch("server.market.search_stock", return_value=[{"id": "MSFT"}]) as lookup:
            self.assertEqual(self.request("GET", "admin/market/search" + query + "&q=Microsoft", buyer)[0]["items"],
                             [{"id": "MSFT"}])
            lookup.assert_called_once_with("Microsoft")
        for body in ({"settings": {"chart": "polar"}}, {"settings": {"clock_on_close": 1}},
                     {"settings": {"primary_symbol": "NOTINLIST"}}, {"range": []},
                     {"watchlist": [{"id": "XAUUSD=X"}, {"id": "XAU/USD"}]}):
            self.request("POST", endpoint, buyer, body, status=400)
        watches = [{"id": ticker} for ticker in ("MSFT", "AAPL", "BTC-USD", "XAU/USD")]
        expected = [item["id"] for item in initial["watchlist"]]
        result, _ = self.request("POST", endpoint, buyer, {"watchlist": watches, "range": "30D",
                                 "settings": {"chart": "candles", "clock_on_close": True, "primary_symbol": "AAPL"},
                                 "expected_watchlist": expected})
        self.assertEqual([item["id"] for item in result["market"]["symbols"]], [item["id"] for item in watches])
        self.assertFalse(result["clock_active"])
        self.request("POST", endpoint, buyer, {"watchlist": [], "expected_watchlist": expected}, status=409)
        persisted = store.load(store._path(mac))
        self.assertEqual(persisted["market_range"], "30D")
        self.assertEqual(persisted["market_settings"]["chart"], "candles")

        now = store.now_ts()
        candles = [[now - (60 - i) * 60, 10, 15, 8, 12] for i in range(60)]
        snap = {"range": "30D", "updated": now, "symbols": [
            {"id": "AAPL", "price": 12, "state": "CLOSED", "state_verified": True, "quality": "delayed", "candles": candles},
            {"id": "MSFT", "price": 13, "state": "OVERNIGHT", "quality": "realtime", "candles": candles}]}
        with store.LOCK:
            store.for_device(mac)["market"] = snap
        # Only the institutionally verified primary market can activate the clock.
        ep = "device/market" + query
        old, _ = self.request("GET", ep)
        latest, _ = self.request("GET", ep + "&v=2")
        self.assertTrue(latest["clock_active"])
        self.assertNotIn("clock_active", old)
        self.assertNotIn("candles", old["symbols"][0])
        self.assertEqual([row["id"] for row in latest["symbols"]], ["MSFT", "AAPL", "BTC-USD"])
        self.assertEqual(latest["symbols"][0]["state"], "OVERNIGHT")
        self.assertEqual(latest["symbols"][0]["quality"], "realtime")
        self.assertEqual(len(latest["symbols"][0]["candles"]), 30)
        self.assertNotIn("candles", latest["symbols"][1])
        self.assertIsNone(latest["symbols"][2]["price"])
        with store.LOCK:
            snap["updated"] = now - 91
        expired, _ = self.request("GET", ep + "&v=2&rev=" + str(latest["rev"]))
        self.assertFalse(expired["changed"])
        self.assertFalse(expired["clock_active"])
        self.request("POST", endpoint, buyer, {"settings": {"layout": "detail"}, "watchlist": watches[2:]})
        detail, _ = self.request("GET", ep + "&v=2")
        self.assertEqual([row["id"] for row in detail["symbols"]], ["BTC-USD"])
        self.assertEqual(self.request("GET", endpoint, buyer)[0]["settings"]["primary_symbol"], "")

    def test_old_wait_cannot_reclaim_ownership_after_new_sync(self):
        from unittest.mock import patch
        from core import store
        mac = "02:00:00:00:06:03"
        self.db.touch_device(mac, "fixture")
        params = "?mac=" + mac
        old, _ = self.request("GET", "device/sync" + params)
        entered, resume = threading.Event(), threading.Event()
        reply = []

        def hold(*args):
            entered.set()
            resume.wait(3)

        with patch.object(store, "wait_change", side_effect=hold):
            t = threading.Thread(target=lambda: reply.append(self.request("GET", "device/wait" + params +
                                 "&rev=" + str(old["rev"]) + "&t=1")[0]))
            t.start()
            try:
                self.assertTrue(entered.wait(2))
                new, _ = self.request("GET", "device/sync" + params + "&cap=ack1&reminders=1")
                self.assertTrue(new["local_reminders"])
            finally:
                resume.set()
                t.join(3)
        self.assertFalse(reply[0]["changed"])
        self.assertTrue(store.for_device(mac)["device"]["local_reminders"])

    def test_sessions_and_account_fields(self):
        _, owner = self.account("owner", "sessions-admin")
        aid, buyer = self.account("customer", "sessions-customer")
        other = self.session(aid)
        me, _ = self.request("GET", "portal/me", buyer)
        self.assertFalse({"password_hash", "notes"} & me.keys())
        self.assertEqual(sum(bool(s["current"]) for s in me["sessions"]), 1)
        for s in me["sessions"]:
            self.assertNotIn("token", s)
        for path in ("mch/accounts", "mch/sessions", "mch/devices"):
            payload, _ = self.request("GET", path, owner)
            for item in payload["items"]:
                self.assertFalse({"password_hash", "token", "bind_code"} & item.keys())
        detail, _ = self.request("GET", "mch/accounts/" + str(aid), owner)
        self.assertNotIn("password_hash", detail)
        self.assertTrue(all("token" not in s for s in detail["sessions"]))
        sid = next(s["id"] for s in me["sessions"] if not s["current"])
        self.request("POST", "portal/sessions/revoke", buyer, {"session_id": sid})
        self.assertFalse(self.request("GET", "auth/me", other)[0]["authed"])
        self.assertTrue(self.request("GET", "auth/me", buyer)[0]["authed"])
        for status in ("suspended", "active"):
            self.request("POST", "mch/accounts/update", owner, {"id": aid, "status": status})
            self.assertFalse(self.request("GET", "auth/me", buyer)[0]["authed"])

    def test_roles(self):
        self.request("GET", "portal/me", status=401)
        _, viewer = self.account("viewer", "readonly")
        for path in ("overview", "accounts", "devices", "sessions", "feedback", "usage"):
            self.request("GET", "mch/" + path, viewer)
        for path in ("accounts/update", "feedback/update", "firmware/push"):
            self.assertFalse(self.policy.merchant_allowed("viewer", "POST", path))
        self.assertTrue(self.policy.merchant_allowed("support", "POST", "feedback/update"))
        self.assertFalse(self.policy.merchant_allowed("support", "POST", "accounts/update"))
        self.assertFalse(self.policy.merchant_allowed("support", "GET", "usage"))
        for role in ("viewer", "support"):
            self.assertFalse(self.policy.device_allowed(role, "POST", "timezone", {}))


if __name__ == "__main__":
    unittest.main()
