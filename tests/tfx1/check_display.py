"""Run the display candidate on a disposable copy of the TF-X1 v0.4.16 HTTP backend."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
import ipaddress
import itertools
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from zipfile import ZipFile

MAIN = "a48d5f844b4e0a2b250a3335f97845d34f494b46"
ROOT = Path(__file__).resolve().parents[2]
sequence = itertools.count(1)
example = []


class DisplayScenarios:
    """Use main's AccountTests HTTP client, temporary database and real sessions."""

    def sync(self, display, *, route="sync", status=200, **fields):
        mac, key = display
        query = dict(mac=mac, fw="tfx1-0.4.16", cap="ack1", page_layout=1, reminders=1,
                     speech=1, voice16=1, pairing=1, offline_pairing=2,
                     page="clock", rp="clock", rc=7, rd=12, ra=15, rev=0)
        query.update(fields)
        return self.request("GET", "device/" + route + "?" + urlencode(query), status=status,
                            extra_headers={"X-TFX-Device-Key": key})[0]

    def pair(self, buyer, *, fresh=False):
        from core import device_access, store

        mac = f"02:54:00:00:00:{next(sequence):02X}"
        display = (mac, secrets.token_hex(32))
        directory = Path(store.STATE_FILE).parent / "device-keys"
        device_access.register(directory, mac, device_access.digest(display[1]))
        pairing = self.sync(display, rp="pairing")
        self.assertRegex(pairing["pairing_code"], "^[A-Z]{4}$")
        device = self.request("POST", "portal/bind", buyer, {"code": pairing["pairing_code"]})[0]["device"]
        self.assertEqual((device["model"], device["mac"]), ("TF-X1", mac))
        if not fresh:
            # Model an established binding without waiting in real time.
            self.db.ex("UPDATE devices SET bound_at=? WHERE id=?", (self.db.now() - 300, device["id"]))
            self.sync(display)
        return display, device

    def state(self, buyer, screen):
        data = self.request("GET", "admin/state?mac=" + screen[0], buyer)[0]
        self.assertTrue("display_status" in data, "No TF-X1 display status on the control response")
        return data

    def test_tfx1_portal_change_wait_and_render(self):
        _, buyer = self.account("customer", "display-editor")
        screen, device = self.pair(buyer)
        mac = screen[0]
        self.request("POST", "portal/devices/name", buyer, {
            "device_id": device["id"], "expected_name": device["name"], "name": "Study"})
        self.request("POST", "admin/face?mac=" + mac, buyer, {"face": "rings"})
        self.request("POST", "admin/patch?mac=" + mac, buyer,
                     {"settings": {"brightness": 38, "night_mode": True}})
        initial = self.sync(screen)
        self.assertEqual((initial["device_name"], initial["face"]), ("Study", "rings"))
        self.assertEqual(initial["settings"]["brightness"], 38)
        self.assertTrue(initial["settings"]["night_mode"])
        self.sync(screen, rev=initial["rev"])
        order = ["clock", "agent", "weather"]
        self.request("POST", "admin/pages?mac=" + mac, buyer, {"display_order": order})
        saved = self.request("POST", "admin/page?mac=" + mac, buyer, {"page": "agent"})[0]

        def observe(phase, revision, rendering):
            summary = self.state(buyer, screen)["display_status"]
            self.assertEqual(summary["target_page"], "agent")
            self.assertEqual((summary["sync"], summary["screen"]), (revision, rendering))
            example.append({"phase": phase, **summary})

        observe("saved", "pending", "different")
        sent = self.sync(screen, route="wait", t=1, rev=initial["rev"])
        self.assertEqual(sent["cmd"], ["PAGE:agent"])
        self.assertEqual(sent["pages"]["display_order"], order)
        self.assertEqual(sent["rev"], saved["rev"])
        observe("offered", "pending", "different")
        retry = self.sync(screen, rev=initial["rev"])
        self.assertEqual(retry["cmd_id"], sent["cmd_id"])
        ack = self.sync(screen, rev=sent["rev"], ack=sent["cmd_id"], page="agent", rp="clock")
        self.assertFalse(ack["changed"])
        observe("acknowledged", "current", "different")
        self.sync(screen, rev=sent["rev"], page="agent", rp="agent", rc=9)
        observe("render_report", "current", "matches")

    def test_tfx1_multiscreen_and_merchant_permissions(self):
        _, buyer = self.account("customer", "display-a")
        _, other = self.account("customer", "display-b")
        _, owner = self.account("owner", "display-merchant")
        _, viewer = self.account("viewer", "display-viewer")
        a, _ = self.pair(buyer)
        b, _ = self.pair(buyer)
        c, _ = self.pair(other)
        self.assertEqual({d["mac"] for d in self.request("GET", "portal/me", buyer)[0]["devices"]},
                         {a[0], b[0]})
        options = self.request("GET", "mch/device-options", owner)[0]["items"]
        self.assertTrue({a[0], b[0], c[0]} <= {row["mac"] for row in options})
        self.request("GET", "mch/devices", buyer, status=403)
        self.request("GET", "admin/state", buyer, status=400)
        for token, code in ((None, 401), (other, 403)):
            refused = self.request("GET", "admin/state?mac=" + a[0], token, status=code)[0]
            self.assertNotIn("display_status", refused)
        self.request("POST", "admin/page?mac=" + a[0], viewer, {"page": "weather"}, status=403)
        self.request("POST", "admin/page?mac=" + a[0], other, {"page": "weather"}, status=403)
        self.sync((a[0], b[1]), status=401, rp="agent")
        self.request("POST", "admin/page?mac=" + a[0], buyer, {"page": "weather"})
        reply = self.sync(a)
        self.assertEqual(reply["cmd"], ["PAGE:weather"])
        self.sync(a, rev=reply["rev"], ack=reply["cmd_id"], page="weather", rp="weather")
        for display in (b, c):
            self.assertEqual(self.sync(display)["cmd"], [])
        for token in (buyer, owner, viewer):
            self.assertEqual(self.state(token, a)["display_status"]["rendered_page"], "weather")
        reads = [(buyer, a), (buyer, b), (other, c)] * 3
        with ThreadPoolExecutor(3) as pool:
            rows = list(pool.map(lambda args: self.state(*args)["display_status"], reads))
        self.assertEqual([row["rendered_page"] for row in rows], ["weather", "clock", "clock"] * 3)

    def test_tfx1_no_inference_after_bind_or_lost_history(self):
        import server
        _, buyer = self.account("customer", "display-binding")
        display, _ = self.pair(buyer, fresh=True)
        status = self.state(buyer, display)["display_status"]
        self.assertIsNone(status["rendered_page"])
        self.assertEqual(status["sync"], "unknown")
        self.db.ex("UPDATE devices SET bound_at=? WHERE mac=?", (self.db.now() - 300, display[0]))
        self.sync(display)
        with server.LOCK:
            server.SYNC_LOG.clear()
        status = self.state(buyer, display)["display_status"]
        self.assertIsNone(status["rendered_page"])
        self.assertEqual(status["screen"], "unknown")

    def test_tfx1_heartbeat_cannot_refresh_old_diagnostics(self):
        import server
        _, buyer = self.account("customer", "display-stale")
        display, _ = self.pair(buyer)
        self.state(buyer, display)
        import tfx1_display_candidate
        with patch.object(tfx1_display_candidate, "time") as sample_clock:
            sample_clock.time.return_value = time.time() - 121
            self.sync(display)
        self.request("POST", "device/heartbeat", body={"mac": display[0], "rssi": -48},
                     extra_headers={"X-TFX-Device-Key": display[1]})
        state = self.state(buyer, display)
        self.assertTrue(state["device_online"])
        self.assertEqual(state["display_status"]["screen"], "stale")
        self.assertIsNone(state["display_status"]["rendered_page"])
        with server.LOCK:
            server.store.select_device(display[0])
            server.store.current()["device"]["last_seen"] = 0
        self.assertEqual(self.state(buyer, display)["display_status"]["screen"], "offline")

    def test_tfx1_overlays_legacy_and_bad_telemetry(self):
        _, buyer = self.account("customer", "display-overlays")
        display, _ = self.pair(buyer)
        for fields, expected in [
            ({"rp": "weather_alert"}, "weather_alert"), ({"rp": "pairing"}, "pairing"),
            ({"rp": "clock", "ra": 120000}, "stale"), ({"rc": 0}, "unknown"),
            ({"rc": "x"}, "unknown"), ({"rp": "untrusted"}, "unknown"),
            ({"page_layout": 0, "page": "clock", "rp": "clock"}, "unknown"),
        ]:
            with self.subTest(fields=fields):
                self.sync(display, **fields)
                summary = self.state(buyer, display)["display_status"]
                self.assertEqual(summary["screen"], expected)
                if expected in ("unknown", "stale"):
                    self.assertIsNone(summary["rendered_page"])

    def test_tfx1_agent_and_market_remain_separate(self):
        _, buyer = self.account("customer", "display-agent")
        display, _ = self.pair(buyer)
        mac = display[0]
        path = "portal/agent-link?mac=" + mac
        token = self.request("POST", path, buyer, {"action": "create"})[0]["token"]
        headers = {"Authorization": "Bearer " + token}
        self.request("POST", "agent/status", body={"mac": mac, "state": "working"},
                     extra_headers=headers)
        reply = self.sync(display)
        self.assertEqual(reply["agent"]["state"], "thinking")
        before = self.state(buyer, display)
        self.request("GET", "device/market?mac=" + mac + "&rev=0&v=2",
                     extra_headers={"X-TFX-Device-Key": display[1]})
        after = self.state(buyer, display)
        self.assertEqual(before["rev"], after["rev"])
        self.assertEqual(after["display_status"]["sync"], "pending")
        self.assertNotIn(token, json.dumps(after))
        self.request("POST", path, buyer, {"action": "revoke"})
        self.request("POST", "agent/status", body={"mac": mac, "state": "done"},
                     extra_headers=headers, status=401)

    def test_tfx1_market_clock_needs_verified_close(self):
        from core import store
        _, buyer = self.account("customer", "display-market-clock")
        screen, _ = self.pair(buyer)
        mac = screen[0]
        self.request("POST", "admin/pages?mac=" + mac, buyer, {"display_order": ["market"]})
        self.request("POST", "admin/market/preferences?mac=" + mac, buyer,
                     {"watchlist": [{"id": "AAPL"}], "settings": {"clock_on_close": True}})
        offered = self.sync(screen)
        self.sync(screen, ack=offered["cmd_id"], rev=offered["rev"], page="market", rp="clock")
        self.assertEqual(self.state(buyer, screen)["display_status"]["screen"], "different")
        with store.LOCK:
            device = store.for_device(mac)
            device["market"] = {
                "updated": store.now_ts(), "range": device["market_range"],
                "symbols": [{"id": "AAPL", "state": "CLOSED", "state_verified": True, "price": 12}],
            }
        market = self.request("GET", "device/market?mac=" + mac + "&v=2",
                              extra_headers={"X-TFX-Device-Key": screen[1]})[0]
        self.assertTrue(market["clock_active"])
        status = self.state(buyer, screen)["display_status"]
        self.assertEqual((status["target_page"], status["screen"]), ("market", "market_clock"))

    def test_tfx1_page_match_does_not_confirm_a_brightness_change(self):
        _, buyer = self.account("customer", "display-brightness")
        screen, _ = self.pair(buyer)
        mac = screen[0]
        previous = self.sync(screen)
        self.sync(screen, rev=previous["rev"])
        saved = self.request("POST", "admin/patch?mac=" + mac, buyer, {"settings": {"brightness": 26}})[0]
        self.assertEqual(self.state(buyer, screen)["display_status"], {
            "target_page": "clock", "reported_page": "clock", "rendered_page": "clock",
            "sync": "pending", "screen": "matches",
        })
        self.sync(screen, rev=saved["rev"] + 1)
        self.assertEqual(self.state(buyer, screen)["display_status"]["sync"], "unknown")
        self.sync(screen, rev=saved["rev"])
        self.assertEqual(self.state(buyer, screen)["display_status"]["sync"], "current")
        self.db.ex("UPDATE devices SET model=? WHERE mac=?", ("other-model", mac))
        original = self.request("GET", "admin/state?mac=" + mac, buyer)[0]
        self.assertNotIn("display_status", original)

    @contextmanager
    def delayed_wait(self, screen, rev):
        from core import store
        entered, release = Event(), Event()

        def hold(revision, timeout):
            entered.set()
            if not release.wait(4):
                raise AssertionError("wait fixture timed out")

        with patch.object(store, "wait_change", hold), ThreadPoolExecutor(1) as pool:
            waiter = pool.submit(self.sync, screen, route="wait", rev=rev, rp="weather")
            try:
                self.assertTrue(entered.wait(3))
                yield
            finally:
                release.set()
            waiter.result(timeout=4)

    def test_tfx1_late_wait_does_not_replace_a_newer_render(self):
        _, buyer = self.account("customer", "display-reconnect")
        screen, _ = self.pair(buyer)
        rev = self.sync(screen)["rev"]
        with self.delayed_wait(screen, rev):
            self.sync(screen, rev=rev, rp="clock")
        status = self.state(buyer, screen)["display_status"]
        self.assertEqual(status["rendered_page"], "clock")
        self.assertEqual(status["screen"], "matches")

    def test_tfx1_wait_started_before_binding_is_not_fresh_evidence(self):
        _, buyer = self.account("customer", "display-long-poll")
        screen, _ = self.pair(buyer)
        rev = self.sync(screen)["rev"]
        with self.delayed_wait(screen, rev):
            # Simulate a new binding timestamp during the open wait.
            self.db.ex("UPDATE devices SET bound_at=? WHERE mac=?", (self.db.now(), screen[0]))
            time.sleep(1.05)  # bound_at has one-second resolution
            self.request("POST", "device/heartbeat", body={"mac": screen[0]},
                         extra_headers={"X-TFX-Device-Key": screen[1]})
        status = self.state(buyer, screen)["display_status"]
        self.assertIsNone(status["rendered_page"])
        self.assertEqual(status["sync"], "unknown")
        self.sync(screen, rev=rev)
        self.assertEqual(self.state(buyer, screen)["display_status"]["screen"], "matches")


def loopback_only(event, args):
    if event in ("socket.bind", "socket.connect", "socket.sendto"):
        address = args[-1]
        host = address[0] if isinstance(address, tuple) else address
    elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
        host = args[0]
    else:
        return
    if host != "localhost" and not ipaddress.ip_address(host).is_loopback:
        raise PermissionError("Only loopback is allowed")


@contextmanager
def isolated_backend(*, baseline=False):
    archive = subprocess.check_output(["git", "-C", str(ROOT), "archive", "--format=zip",
                                       MAIN, "backend", "tools/test_accounts.py"])
    with tempfile.TemporaryDirectory(prefix="tfx1-display-") as temp:
        work = Path(temp)
        with ZipFile(BytesIO(archive)) as source:
            source.extractall(work)
        for name in list(os.environ):
            if name.startswith(("ALTERMATER_", "TFX1_")):
                del os.environ[name]
        os.environ.update(ALTERMATER_DB="sqlite", ALTERMATER_DATA=str(work / "db"),
                          ALTERMATER_STATE_DIR=str(work / "state"), HOME=temp)
        sys.addaudithook(loopback_only)
        sys.path[:0] = [str(work / "backend"), str(work / "tools")]
        import server
        import test_accounts
        if not baseline:
            module = "tfx1_display_candidate.py"
            shutil.copyfile(ROOT / "backend" / module, work / "backend" / module)
            import tfx1_display_candidate
            server.Handler = tfx1_display_candidate.preview_handler(server)
        yield work, test_accounts.AccountTests


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true", help="Run against unmodified main")
    args = parser.parse_args()
    with isolated_backend(baseline=args.baseline) as (_, accounts):

        class Combined(DisplayScenarios, accounts):
            pass

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Combined)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if result.wasSuccessful() and not result.skipped:
            print("Display sequence", json.dumps(example, sort_keys=True))
            return 0
        return 1


if __name__ == "__main__":
    sys.exit(run())
