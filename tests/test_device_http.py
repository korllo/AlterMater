"""Real loopback HTTP tests for the unconnected device runtime candidate.

All owners, devices, commands and credentials are synthetic. Firmware request
shapes are reproduced in Python; these are not firmware or hardware tests.
"""
import concurrent.futures
import http.client
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core.device_runtime import DeviceRuntime
from device_http_candidate import make_server


class DeviceHTTPTests(unittest.TestCase):
    DENIED = {"ok": False, "error": "device access denied"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "runtime.sqlite3"
        self.runtime = DeviceRuntime(self.path)
        self.a = self.runtime.provision(1, 101)
        self.b = self.runtime.provision(2, 202)
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=12)
        self._start_server()

    def _start_server(self, **kwargs):
        self.server = make_server(self.runtime, poll_interval=0.02, **kwargs)
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self.thread.start()

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive(), "HTTP server did not stop")

    def tearDown(self):
        try:
            self._stop_server()
        finally:
            self.pool.shutdown(wait=True)
            self.tmp.cleanup()

    def request(self, path, *, device=101, token=None, method="GET", body=None,
                raw_body=None, headers=None, auth=True):
        """A new TCP connection per request, preserving duplicate headers."""
        if token is None:
            token = self.a if device == 101 else self.b
        fields = []
        if auth:
            fields.extend([
                ("Authorization", "Bearer " + token),
                ("X-Device-ID", str(device)),
            ])
        if body is not None:
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            fields.append(("Content-Type", "application/json"))
        if raw_body is not None:
            if not any(k.lower() == "content-length" for k, _ in (headers or [])):
                fields.append(("Content-Length", str(len(raw_body))))
        fields.extend(headers or [])
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        try:
            conn.putrequest(method, path, skip_accept_encoding=True)
            for key, value in fields:
                conn.putheader(key, value)
            conn.endheaders(raw_body)
            response = conn.getresponse()
            raw = response.read()
            return response.status, dict(response.getheaders()), json.loads(raw)
        finally:
            conn.close()

    def get(self, name="sync", query="", **kwargs):
        return self.request("/api/v1/device/" + name + query, **kwargs)

    def post(self, name, body, **kwargs):
        return self.request("/api/v1/device/" + name, method="POST", body=body, **kwargs)

    def wait_until_active(self, count=1):
        deadline = time.monotonic() + 2
        while self.server.active_waits != count and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(self.server.active_waits, count)

    def current_rev(self, owner=1, device=101):
        return self.runtime.read_owner(owner, device)["rev"]

    def start_wait(self, *, device=101, token=None, duration=2):
        owner = 1 if device == 101 else 2
        rev = self.current_rev(owner, device)
        return self.pool.submit(self.get, "wait", f"?rev={rev}&t={duration}",
                                device=device, token=token)

    def test_state_market_and_same_owner_device_isolation(self):
        r = self.runtime
        c = r.provision(1, 303)
        for owner, device, label in ((1, 101, "A"), (2, 202, "B"), (1, 303, "C")):
            r.update_state(owner, device, {"agent": {"title": label}})
            r.update_market(owner, device, {"symbols": [{"id": label}]})
        for device, token, label in ((101, self.a, "A"), (202, self.b, "B"), (303, c, "C")):
            with self.subTest(device=device):
                status, _, state = self.get(device=device, token=token)
                self.assertEqual(status, 200)
                self.assertEqual(state["agent"]["title"], label)
                self.assertNotIn("symbols", state)
                status, _, market = self.get("market", device=device, token=token)
                self.assertEqual(status, 200)
                self.assertEqual([item["id"] for item in market["symbols"]], [label])
                self.assertNotIn("agent", market)
                self.assertNotIn("cmd", market)
        self.assertEqual(self.get(device=303, token=self.a)[2], self.DENIED)

    def test_missing_wrong_revoked_and_unknown_credentials_have_one_error(self):
        attempts = [
            {"auth": False},
            {"auth": False, "headers": [("X-Device-ID", "101")]},
            {"auth": False, "headers": [("Authorization", "Bearer " + self.a)]},
            {"token": self.b},
            {"token": "x" * 43},
            {"device": 999, "token": self.a},
            {"device": 0, "token": self.a},
            {"device": 2**63, "token": self.a},
        ]
        for index, kwargs in enumerate(attempts):
            with self.subTest(case=index):
                for name in ("sync", "market", "wait"):
                    status, _, result = self.get(name, "?t=0" if name == "wait" else "", **kwargs)
                    self.assertEqual(status, 401)
                    self.assertEqual(result, self.DENIED)
        self.runtime.revoke(1, 101)
        for name in ("sync", "market", "wait"):
            self.assertEqual(self.get(name)[0::2], (401, self.DENIED))
        self.assertEqual(self.server.active_waits, 0)

    def test_duplicate_authentication_headers_are_denied(self):
        for extra in ([('Authorization', 'Bearer ' + self.a)],
                      [('X-Device-ID', '101')],
                      [('Authorization', 'Bearer ' + self.b)],
                      [('X-Device-ID', '202')]):
            with self.subTest(header=extra[0][0]):
                status, _, body = self.get(headers=extra)
                self.assertEqual((status, body), (401, self.DENIED))
        self.assertEqual(self.server.active_waits, 0)

    def test_bad_authentication_syntax_is_denied(self):
        for value in ("Basic abc", "Bearer", "Bearer short", "Bearer " + "!" * 43):
            with self.subTest(syntax=value[:6]):
                status, _, body = self.get(auth=False, headers=[
                    ("X-Device-ID", "101"), ("Authorization", value)])
                self.assertEqual((status, body), (401, self.DENIED))
        for identity in ("-1", "1.5", "true", "101,202"):
            with self.subTest(identity=identity):
                status, _, body = self.get(auth=False, headers=[
                    ("X-Device-ID", identity), ("Authorization", "Bearer " + self.a)])
                self.assertEqual((status, body), (401, self.DENIED))

    def test_credentials_in_query_cannot_supply_or_override_identity(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        for query in ("?device_id=202", "?owner_id=2", "?token=synthetic", "?access_token=synthetic"):
            with self.subTest(query=query):
                self.assertEqual(self.get(query=query)[0], 400)
        self.assertEqual(self.get(query="?mac=synthetic-B", auth=False)[0], 401)
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], ["PAGE:clock"])

    def test_legacy_query_metadata_is_not_identity_or_telemetry(self):
        self.runtime.update_state(1, 101, {"pages": {"current": "clock"}, "agent": {"title": "A"}})
        self.runtime.update_state(2, 202, {"agent": {"title": "B"}})
        before = self.runtime.read_owner(1, 101)
        query = "?" + urlencode({"mac": "02:00:00:00:02:02", "fw": "0.3.4", "rev": -1,
                                  "page": "market", "heap": 100000, "rc": 10, "rp": "market",
                                  "rd": 12, "sd": 20, "ra": 50, "rssi": -40})
        for name, legacy_query in (("sync", query), ("wait", query + "&t=25")):
            status, _, payload = self.get(name, legacy_query)
            self.assertEqual(status, 200)
            self.assertEqual(payload["agent"]["title"], "A")
            self.assertEqual(payload["pages"]["current"], "clock")
        self.assertEqual(self.runtime.read_owner(1, 101), before)
        self.assertEqual(self.runtime.read_owner(2, 202)["telemetry"], {})

    def test_legacy_unchanged_sync_and_wait_preserve_presentation(self):
        self.runtime.update_state(1, 101, {"face": "analog", "time_format": "12h"})
        rev = self.current_rev()
        for name, query in (("sync", f"?rev={rev}"), ("wait", f"?rev={rev}&t=0")):
            with self.subTest(endpoint=name):
                status, _, payload = self.get(name, query)
                self.assertEqual(status, 200)
                self.assertFalse(payload["changed"])
                self.assertEqual(payload["rev"], rev)
                self.assertEqual(payload["face"], "analog")
                self.assertEqual(payload["time_format"], "12h")
                self.assertIsInstance(payload["server_time"], int)
                self.assertNotIn("cmd", payload)
        _, _, defaults = self.get(device=202)
        self.assertEqual((defaults["face"], defaults["time_format"]), ("flip", "24h"))

    def test_event_and_heartbeat_only_mutate_authenticated_device(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        self.runtime.enqueue(2, 202, "PAGE:timer")
        before_b = self.runtime.read_owner(2, 202)
        status, _, result = self.post("event", {"mac": "synthetic-B", "type": "page_change", "page": "agent"})
        self.assertEqual((status, result), (200, {"ok": True}))
        rev = self.current_rev()
        status, _, result = self.post("heartbeat", {"mac": "synthetic-B", "rssi": -51})
        self.assertEqual((status, result), (200, {"ok": True}))
        a = self.runtime.read_owner(1, 101)
        self.assertEqual(a["state"]["pages"]["current"], "agent")
        self.assertEqual(a["telemetry"]["rssi"], -51)
        self.assertIsInstance(a["telemetry"]["last_seen"], int)
        self.assertEqual(a["rev"], rev)
        self.assertEqual(a["commands"], ["PAGE:clock"])
        self.assertEqual(self.runtime.read_owner(2, 202), before_b)

    def test_legacy_nonpage_events_are_inert_and_do_not_consume(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        before = self.runtime.read_owner(1, 101)
        for event in ("boot", "face_change", "ota_ok", "ota_fail_6"):
            with self.subTest(event=event):
                status, _, result = self.post("event", {"type": event, "page": "clock", "mac": "synthetic"})
                self.assertEqual((status, result), (200, {"ok": True}))
                self.assertEqual(self.runtime.read_owner(1, 101), before)

    def test_bad_post_credentials_cannot_mutate_or_dequeue(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        before = self.runtime.read_owner(1, 101)
        for endpoint, body in (("heartbeat", {"rssi": -50}),
                               ("event", {"type": "page_change", "page": "timer"})):
            for kwargs in ({"auth": False}, {"token": self.b}):
                with self.subTest(endpoint=endpoint, authenticated=kwargs.get("auth", True)):
                    self.assertEqual(self.post(endpoint, body, **kwargs)[0::2], (401, self.DENIED))
        self.assertEqual(self.runtime.read_owner(1, 101), before)

    def test_revoked_credential_cannot_post_events_or_heartbeat(self):
        self.runtime.revoke(1, 101)
        before = self.runtime.read_owner(1, 101)
        for endpoint, body in (("heartbeat", {"rssi": -50}),
                               ("event", {"type": "page_change", "page": "timer"}),
                               ("event", {"type": "boot", "page": "clock"})):
            with self.subTest(endpoint=endpoint, event=body.get("type")):
                self.assertEqual(self.post(endpoint, body)[0::2], (401, self.DENIED))
        self.assertEqual(self.runtime.read_owner(1, 101), before)

    def test_commands_only_dequeued_by_target_sync_even_at_same_revision(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        self.runtime.enqueue(1, 101, "SELFTEST")
        self.runtime.enqueue(2, 202, "PAGE:timer")
        rev = self.current_rev()
        self.get("market")
        self.post("heartbeat", {"rssi": -55})
        self.post("event", {"type": "boot", "page": "clock"})
        self.assertEqual(self.get(device=202)[2]["cmd"], ["PAGE:timer"])
        status, _, payload = self.get(query=f"?rev={rev}")
        self.assertEqual(status, 200)
        self.assertTrue(payload["changed"])
        self.assertEqual(payload["cmd"], ["PAGE:clock", "SELFTEST"])
        self.assertFalse(self.get(query=f"?rev={rev}")[2]["changed"])
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], [])

    def test_pending_command_wait_returns_immediately_at_same_revision(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        future = self.start_wait(duration=2)
        status, _, payload = future.result(timeout=1)
        self.assertEqual(status, 200)
        self.assertTrue(payload["changed"])
        self.assertEqual(payload["cmd"], ["PAGE:clock"])
        self.assertEqual(self.server.active_waits, 0)

    def test_wait_observes_committed_write_from_independent_runtime(self):
        future = self.start_wait()
        self.wait_until_active()
        DeviceRuntime(self.path).update_state(1, 101, {"agent": {"title": "fresh"}})
        status, _, payload = future.result(timeout=1)
        self.assertEqual(status, 200)
        self.assertEqual(payload["agent"]["title"], "fresh")
        self.assertTrue(payload["changed"])
        self.wait_until_active(0)

    def test_other_device_and_market_updates_do_not_complete_sync_wait(self):
        future = self.start_wait()
        self.wait_until_active()
        self.runtime.update_state(2, 202, {"face": "analog"})
        self.runtime.update_market(1, 101, {"symbols": [{"id": "A"}]})
        self.runtime.heartbeat(101, self.a, -50)
        with self.assertRaises(concurrent.futures.TimeoutError):
            future.result(timeout=0.1)
        self.assertEqual(self.server.active_waits, 1)
        self.runtime.update_state(1, 101, {"face": "rings"})
        self.assertEqual(future.result(timeout=1)[2]["face"], "rings")

    def test_wait_timeout_returns_authenticated_unchanged_payload(self):
        before = time.monotonic()
        future = self.start_wait(duration=0.15)
        status, _, payload = future.result(timeout=1)
        elapsed = time.monotonic() - before
        self.assertEqual(status, 200)
        self.assertFalse(payload["changed"])
        self.assertGreaterEqual(elapsed, 0.12)
        self.assertNotIn("cmd", payload)
        self.wait_until_active(0)

    def test_revoke_during_wait_reauthenticates_and_leaves_other_device(self):
        self.runtime.enqueue(2, 202, "PAGE:timer")
        before_b = self.runtime.read_owner(2, 202)
        future = self.start_wait()
        self.wait_until_active()
        DeviceRuntime(self.path).revoke(1, 101)
        self.assertEqual(future.result(timeout=1)[0::2], (401, self.DENIED))
        self.assertEqual(self.runtime.read_owner(2, 202), before_b)
        self.assertEqual(self.get(device=202)[2]["cmd"], ["PAGE:timer"])
        self.wait_until_active(0)

    def test_rotate_during_wait_denies_old_token_without_draining_new_command(self):
        future = self.start_wait()
        self.wait_until_active()
        new_token = DeviceRuntime(self.path).rotate(1, 101)
        self.runtime.enqueue(1, 101, "PAGE:timer")
        self.assertEqual(future.result(timeout=1)[0::2], (401, self.DENIED))
        self.assertEqual(self.get()[0], 401)
        self.assertEqual(self.get(token=new_token)[2]["cmd"], ["PAGE:timer"])
        self.wait_until_active(0)

    def test_sync_and_wait_race_dequeues_command_once(self):
        waiter = self.start_wait()
        self.wait_until_active()
        self.runtime.enqueue(1, 101, "SELFTEST")
        readers = [self.pool.submit(self.get) for _ in range(6)]
        results = [waiter.result(timeout=1)] + [future.result(timeout=1) for future in readers]
        self.assertTrue(all(status == 200 for status, _, _ in results))
        commands = [command for _, _, payload in results for command in payload.get("cmd", [])]
        self.assertEqual(commands, ["SELFTEST"])
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], [])

    def test_waiter_limits_and_unauthorized_requests_do_not_allocate_slots(self):
        self._stop_server()
        self._start_server(max_waiters=2, max_waiters_per_device=1)
        first = self.start_wait()
        self.wait_until_active(1)
        self.assertEqual(self.get("wait", "?rev=1&t=0.1")[0], 429)
        self.assertEqual(self.get("wait", "?rev=1&t=0.1", token=self.b)[0], 401)
        self.assertEqual(self.server.active_waits, 1)
        second = self.start_wait(device=202)
        self.wait_until_active(2)
        token_c = self.runtime.provision(3, 303)
        self.assertEqual(self.get("wait", "?rev=1&t=0.1", device=303, token=token_c)[0], 429)
        self.assertEqual(self.server.active_waits, 2)
        self.runtime.revoke(1, 101)
        self.runtime.revoke(2, 202)
        self.assertEqual(first.result(timeout=1)[0], 401)
        self.assertEqual(second.result(timeout=1)[0], 401)
        self.wait_until_active(0)

    def test_shutdown_releases_long_wait_and_preserves_state(self):
        before = self.runtime.read_owner(1, 101)
        waiter = self.start_wait(duration=28)
        self.wait_until_active()
        self._stop_server()
        self.assertEqual(waiter.result(timeout=1)[0::2],
                         (503, {"ok": False, "error": "server stopping"}))
        self.assertEqual(self.runtime.read_owner(1, 101), before)
        self.assertEqual(self.server.active_waits, 0)

    def test_reopen_preserves_state_revisions_and_consumed_queue(self):
        self.runtime.update_state(1, 101, {"face": "rings"})
        self.runtime.update_market(1, 101, {"symbols": [{"id": "A"}]})
        self.runtime.enqueue(1, 101, "PAGE:clock")
        self.runtime.enqueue(2, 202, "PAGE:timer")
        self.assertEqual(self.get()[2]["cmd"], ["PAGE:clock"])
        before = self.runtime.read_owner(1, 101)
        self._stop_server()
        self.runtime = DeviceRuntime(self.path)
        self._start_server()
        _, _, payload = self.get()
        self.assertEqual(payload["face"], "rings")
        self.assertEqual(payload["rev"], before["rev"])
        self.assertEqual(payload["market_rev"], before["market_rev"])
        self.assertEqual(payload["cmd"], [])
        self.assertEqual(self.get(device=202)[2]["cmd"], ["PAGE:timer"])

    def test_oversized_utf8_state_is_rejected_before_dequeue(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        with self.assertRaises(ValueError):
            self.runtime.update_state(1, 101, {"agent": {"title": "测" * 2000}})
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], ["PAGE:clock"])
        self.assertEqual(self.get()[2]["cmd"], ["PAGE:clock"])

    def test_oversized_market_is_rejected_before_mutation_or_command_dequeue(self):
        self.runtime.enqueue(1, 101, "PAGE:clock")
        with self.assertRaises(ValueError):
            self.runtime.update_market(1, 101, {"symbols": [{"id": "测" * 2000}]})
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], ["PAGE:clock"])
        self.assertEqual(self.get("market")[2]["symbols"], [])
        self.assertEqual(self.get()[2]["cmd"], ["PAGE:clock"])

    def test_revision_and_wait_parameters_are_bounded(self):
        for query in ("?rev=nan", "?rev=1.5", "?rev=-2", "?rev=9223372036854775808", "?rev=1&rev=2"):
            with self.subTest(query=query):
                self.assertEqual(self.get(query=query)[0], 400)
        for value in ("NaN", "Infinity", "-1", "28.01", "abc"):
            with self.subTest(timeout=value):
                self.assertEqual(self.get("wait", "?rev=1&t=" + value)[0], 400)
        self.assertEqual(self.get("wait", "?rev=1&t=0&t=1")[0], 400)
        self.assertEqual(self.get(query="?rev=-1")[0], 200)
        self.assertEqual(self.get(query="?rev=9223372036854775807")[0], 200)
        self.assertEqual(self.server.active_waits, 0)

    def test_invalid_json_types_and_duplicate_keys_cannot_mutate(self):
        before = self.runtime.read_owner(1, 101)
        for body in ({"rssi": True}, {"rssi": 1}, {"rssi": -128}, {"rssi": -50.5},
                     {"rssi": "-50"}, {"rssi": -50, "device_id": 202}, []):
            with self.subTest(body_type=type(body).__name__):
                self.assertEqual(self.post("heartbeat", body)[0], 400)
        for body in ({"type": "page_change", "page": ""}, {"type": "page_change", "page": 1},
                     {"type": "page_change", "page": "x" * 65}, {"type": "unknown"}):
            with self.subTest(event=body["type"]):
                self.assertEqual(self.post("event", body)[0], 400)
        for raw in (b'{"rssi":-40,"rssi":-50}', b'{', b'{"rssi":NaN}', b'\xff'):
            with self.subTest(size=len(raw)):
                status, _, _ = self.request("/api/v1/device/heartbeat", method="POST", raw_body=raw,
                                            headers=[("Content-Type", "application/json")])
                self.assertEqual(status, 400)
        self.assertEqual(self.runtime.read_owner(1, 101), before)

    def test_body_size_and_content_type_are_enforced(self):
        status, _, _ = self.request("/api/v1/device/heartbeat", method="POST", raw_body=b'x' * 4097,
                                    headers=[("Content-Type", "application/json")])
        self.assertEqual(status, 413)
        status, _, _ = self.request("/api/v1/device/heartbeat", method="POST", raw_body=b'{"rssi":-50}',
                                    headers=[("Content-Type", "text/plain")])
        self.assertEqual(status, 415)
        self.assertEqual(self.runtime.read_owner(1, 101)["telemetry"], {})

    def test_overflowing_json_numbers_are_rejected_even_in_ignored_metadata(self):
        before = self.runtime.read_owner(1, 101)
        for number in ("1e309", "-1e309"):
            for route, raw in (
                ("heartbeat", '{"rssi":-40,"mac":%s}' % number),
                ("event", '{"type":"page_change","page":"timer","mac":%s}' % number),
            ):
                with self.subTest(route=route, number=number):
                    status, _, _ = self.request("/api/v1/device/" + route, method="POST",
                                                raw_body=raw.encode("ascii"),
                                                headers=[("Content-Type", "application/json")])
                    self.assertEqual(status, 400)
                    self.assertEqual(self.runtime.read_owner(1, 101), before)

    def test_legacy_mac_metadata_is_bounded_text_and_never_selects_identity(self):
        before = self.runtime.read_owner(1, 101)
        for invalid in (None, 123, [], {}, "x" * 65):
            for route, body in (
                ("heartbeat", {"rssi": -40, "mac": invalid}),
                ("event", {"type": "page_change", "page": "timer", "mac": invalid}),
            ):
                with self.subTest(route=route, mac=invalid):
                    self.assertEqual(self.post(route, body)[0], 400)
                    self.assertEqual(self.runtime.read_owner(1, 101), before)
        other = self.runtime.read_owner(2, 202)
        self.assertEqual(self.post("heartbeat", {"rssi": -40, "mac": "synthetic-device-B"})[0], 200)
        self.assertEqual(self.runtime.read_owner(2, 202), other)

    def test_unsafe_storage_returns_redacted_503_and_preserves_queues(self):
        for owner, device in ((1, 101), (2, 202)):
            self.runtime.enqueue(owner, device, "PAGE:clock")
        before = {device: self.runtime.read_owner(owner, device)
                  for owner, device in ((1, 101), (2, 202))}
        with mock.patch.object(self.server, "handle_error") as unexpected:
            self.path.chmod(0o640)
            try:
                for route, body in (("sync", None), ("market", None), ("wait", None),
                                    ("heartbeat", {"rssi": -40}),
                                    ("event", {"type": "page_change", "page": "timer"})):
                    with self.subTest(route=route):
                        status, headers, payload = (self.get(route) if body is None
                                                    else self.post(route, body))
                        self.assertEqual(status, 503)
                        self.assertEqual(payload, {"ok": False, "error": "storage unavailable"})
                        self.assertEqual(headers["Cache-Control"], "no-store")
                        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)
            finally:
                self.path.chmod(0o600)
            unexpected.assert_not_called()
        self.assertEqual(self.server.active_waits, 0)
        for owner, device in ((1, 101), (2, 202)):
            self.assertEqual(self.runtime.read_owner(owner, device), before[device])
            self.assertEqual(self.get(device=device)[2]["cmd"], ["PAGE:clock"])

    def test_storage_permission_loss_ends_wait_and_releases_its_slot(self):
        self.runtime.enqueue(2, 202, "PAGE:timer")
        before = {device: self.runtime.read_owner(owner, device)
                  for owner, device in ((1, 101), (2, 202))}
        with mock.patch.object(self.server, "handle_error") as unexpected:
            future = self.start_wait()
            self.wait_until_active()
            self.path.chmod(0o640)
            try:
                status, _, payload = future.result(timeout=2)
                self.assertEqual(status, 503)
                self.assertEqual(payload, {"ok": False, "error": "storage unavailable"})
            finally:
                self.path.chmod(0o600)
            unexpected.assert_not_called()
        self.wait_until_active(0)
        for owner, device in ((1, 101), (2, 202)):
            self.assertEqual(self.runtime.read_owner(owner, device), before[device])

    def test_ambiguous_framing_is_rejected(self):
        before = self.runtime.read_owner(1, 101)
        cases = [
            [("Content-Length", "12"), ("Content-Length", "12")],
            [("Content-Length", "12"), ("Transfer-Encoding", "chunked")],
            [("Content-Length", "-1")],
            [("Content-Length", "abc")],
        ]
        for index, headers in enumerate(cases):
            with self.subTest(case=index):
                status, _, _ = self.request("/api/v1/device/heartbeat", method="POST", raw_body=b'{"rssi":-50}',
                                            headers=[("Content-Type", "application/json"), *headers])
                self.assertEqual(status, 400)
        self.assertEqual(self.runtime.read_owner(1, 101), before)

    def test_routes_methods_and_cache_headers(self):
        self.assertEqual(self.request("/api/v1/admin/state")[0], 404)
        self.assertEqual(self.request("/api/v1/device/provision", method="POST", body={})[0], 404)
        self.assertEqual(self.request("/api/v1/device/sync", method="POST", body={})[0], 405)
        self.assertEqual(self.get("heartbeat")[0], 405)
        for kwargs in ({}, {"auth": False}):
            status, headers, payload = self.get(**kwargs)
            self.assertIn(status, (200, 401))
            headers = {key.lower(): value for key, value in headers.items()}
            self.assertIn("no-store", headers.get("cache-control", ""))
            self.assertTrue(headers.get("content-type", "").startswith("application/json"))
            self.assertNotIn(self.a, json.dumps(payload))
            self.assertNotIn(self.b, json.dumps(payload))

    def test_factory_only_allows_explicit_ipv4_loopback(self):
        for host in ("0.0.0.0", "192.0.2.1", "localhost", "::1"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                make_server(self.runtime, address=(host, 0))

    def test_command_over_wire_budget_is_rejected_before_changing_queue(self):
        self.runtime.enqueue(1, 101, "SELFTEST")
        before = self.runtime.read_owner(1, 101)
        # Its character count fits the owner API, but the encoded bytes plus
        # the required sync snapshot cannot fit in one legacy response.
        with self.assertRaises(ValueError):
            self.runtime.enqueue(1, 101, "測" * 1000)
        self.assertEqual(self.runtime.read_owner(1, 101), before)
        status, _, payload = self.get(query=f"?rev={before['rev']}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["cmd"], ["SELFTEST"])

    def test_legacy_oversize_heads_are_held_once_and_fifo_continues_after_restart(self):
        # Earlier candidates admitted commands by character count alone.
        blocked = ["測" * 1000, "\x01" * 900]
        ready = ["PAGE:clock", "SELFTEST"]
        with self.runtime._tx() as db:
            db.execute("UPDATE device_runtime SET commands=? WHERE device_id=101",
                       (json.dumps(blocked + ready),))
        other = self.runtime.read_owner(2, 202)
        rev = self.current_rev()
        self.assertEqual(self.get(token=self.b)[0], 401)
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], blocked + ready)
        status, headers, payload = self.get(query=f"?rev={rev}")
        self.assertEqual(status, 200)
        self.assertLessEqual(int(headers["Content-Length"]), 4096)
        self.assertEqual(payload["cmd"], ready)
        self.assertNotIn("held_commands", payload)
        reopened = DeviceRuntime(self.path)
        owner = reopened.read_owner(1, 101)
        self.assertEqual([item["command"] for item in owner["held_commands"]], blocked)
        self.assertEqual(owner["commands"], [])
        self.assertEqual(reopened.read_owner(2, 202), other)
        self.assertFalse(self.get(query=f"?rev={rev}")[2]["changed"])
        self.assertEqual(reopened.read_owner(1, 101), owner)

    def test_state_growth_unblocks_wait_without_replaying_held_command_on_shrink(self):
        large = "測" * 550
        self.runtime.enqueue(1, 101, large)
        self.runtime.enqueue(1, 101, "SELFTEST")
        rev = self.runtime.update_state(1, 101, {"agent": {"detail": "測" * 210}})
        status, headers, payload = self.get("wait", f"?rev={rev}&t=0")
        self.assertEqual(status, 200)
        self.assertLessEqual(int(headers["Content-Length"]), 4096)
        self.assertEqual(payload["cmd"], ["SELFTEST"])
        self.assertEqual(payload["agent"]["detail"], "測" * 210)
        self.assertEqual(self.server.active_waits, 0)
        self.runtime.update_state(1, 101, {"agent": {"detail": ""}})
        self.assertEqual(self.get()[2]["cmd"], [])
        self.assertEqual(self.runtime.read_owner(1, 101)["held_commands"][0]["command"], large)

    def test_only_oversize_command_still_returns_state_and_stops_waking_waiters(self):
        self.runtime.enqueue(1, 101, "測" * 550)
        rev = self.runtime.update_state(1, 101, {"agent": {"detail": "測" * 210}})
        status, _, payload = self.get(query=f"?rev={rev}")
        self.assertEqual(status, 200)
        self.assertTrue(payload["changed"])
        self.assertEqual(payload["cmd"], [])
        self.assertEqual(len(self.runtime.read_owner(1, 101)["held_commands"]), 1)
        self.assertFalse(self.get("wait", f"?rev={rev}&t=0")[2]["changed"])

    def test_holding_and_dequeue_roll_back_together_on_storage_failure(self):
        self.runtime.enqueue(1, 101, "測" * 550)
        self.runtime.enqueue(1, 101, "PAGE:clock")
        self.runtime.update_state(1, 101, {"agent": {"detail": "測" * 210}})
        before = self.runtime.read_owner(1, 101)
        with self.runtime._tx() as db:
            db.execute("""CREATE TRIGGER deny_change BEFORE UPDATE OF commands ON device_runtime
                          BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
        status, _, error = self.get()
        self.assertEqual((status, error), (503, {"ok": False, "error": "storage unavailable"}))
        self.assertEqual(self.runtime.read_owner(1, 101), before)
        with self.runtime._tx() as db:
            db.execute("DROP TRIGGER deny_change")
        self.assertEqual(self.get()[2]["cmd"], ["PAGE:clock"])
        self.assertEqual(len(self.runtime.read_owner(1, 101)["held_commands"]), 1)

    def test_large_queue_is_drained_in_bounded_fifo_batches(self):
        expected = [f"PAGE:clock-{i}-" + "x" * 500 for i in range(20)]
        for command in expected:
            self.runtime.enqueue(1, 101, command)
        rev = self.current_rev()
        received = []
        for _ in range(20):
            status, headers, payload = self.get(query=f"?rev={rev}")
            self.assertEqual(status, 200)
            self.assertLessEqual(int(headers["Content-Length"]), 4096)
            if not payload["changed"]:
                break
            self.assertTrue(payload["cmd"])
            self.assertEqual(payload["rev"], rev)
            received.extend(payload["cmd"])
        self.assertEqual(received, expected)
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], [])

    def test_slow_header_has_absolute_deadline_before_authentication(self):
        self._stop_server()
        self._start_server(read_timeout=0.15)
        before = self.runtime.read_owner(1, 101)
        with socket.create_connection(self.server.server_address, timeout=1) as client:
            client.sendall(b"GET /api/v1/device/sync HTTP/1.1\r\nHost: localhost\r\nX-Drip: ")
            client.settimeout(0.04)
            deadline = time.monotonic() + 1
            closed = False
            while time.monotonic() < deadline:
                try:
                    client.sendall(b"a")
                    if client.recv(1) == b"":
                        closed = True
                        break
                except TimeoutError:
                    continue
                except ConnectionError:
                    closed = True
                    break
            self.assertTrue(closed, "dripped header evaded the absolute read deadline")
        self.assertEqual(self.runtime.read_owner(1, 101), before)
        self.assertEqual(self.server.active_waits, 0)


if __name__ == "__main__":
    unittest.main()
