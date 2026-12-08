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
    release = dict(ok=True, version="tfx1-0.4.2", sha256="a"*64, size=4000, url="/firmware/"+"a"*64+".bin")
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
        for seconds in (0, 21, 41, 55, 87, 108, 181, 225, 277, 308, 350, 430, 445, 483):
            self.clock.return_value = self.now + seconds
            self.restart()
            payload = store.snapshot(acknowledged=True)
            if payload["cmd"]:
                cmds.append((seconds, payload["cmd_id"]))
            else:
                self.assertFalse(store._sync_pending(self.clock.return_value))
        self.assertEqual(cmds, [(t, ident) for t in (0, 41, 108, 225, 350)])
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

    def old_stranded_job(self):
        ident = self.start()
        store.snapshot(acknowledged=True)
        attempt = self.s["_firmware_update"]
        attempt.pop("offer_limit")
        attempt.update(offers=2, last_offer=self.now+5, deadline=self.now+900)
        self.s["cmd"] = []
        store.bump()
        self.clock.return_value = self.now + 750
        self.restart()
        return ident

    def test_stranded_legacy_delivery_gets_one_verified_offer_across_restart(self):
        ident = self.old_stranded_job()
        now = self.clock.return_value
        self.assertFalse(ota.reconcile(self.s, now, self.release))
        attempt = self.s["_firmware_update"]
        self.assertEqual(attempt["deadline"], self.now+900)
        for reported, release, origin, capable in [
                ("", self.release, self.origin, True), ("tfx1-0.4.2", self.release, self.origin, True),
                ("tfx1-0.4.1", self.release, self.origin, False), ("tfx1-0.4.1", self.release, "http://localhost", True),
                ("tfx1-0.4.1", {**self.release, "sha256": "b"*64}, self.origin, True)]:
            self.assertFalse(ota.recover_old_delivery(self.s, now, release, origin, reported, capable))
        self.assertFalse(self.s["cmd"])
        self.assertTrue(ota.recover_old_delivery(self.s, now, self.release, self.origin, "tfx1-0.4.1", True))
        self.assertEqual(attempt["offer_limit"], 3)
        self.assertEqual(attempt["deadline"], self.now+ota.INSTALL_SECONDS)
        store.bump()
        self.restart()
        wire = store.snapshot(acknowledged=True)
        self.assertEqual((wire["cmd_id"], wire["cmd"]), (ident, [ota.command(self.release, self.origin)]))
        self.assertFalse(self.view()["delivery_confirmed"])
        self.assertIn("尚未收到设备确认", self.view()["message"])
        self.clock.return_value += 90
        self.assertFalse(store.snapshot(acknowledged=True)["cmd"])
        self.restart()
        self.assertFalse(ota.recover_old_delivery(self.s, now+90, self.release, self.origin, "tfx1-0.4.1", True))

    def test_expired_legacy_attempt_does_not_get_new_lifetime(self):
        self.old_stranded_job()
        now = self.now + 901
        self.assertFalse(ota.recover_old_delivery(self.s, now, self.release, self.origin, "tfx1-0.4.1", True))
        self.assertTrue(ota.reconcile(self.s, now, self.release, "tfx1-0.4.1", True))
        self.assertEqual(self.s["_firmware_update"]["status"], "failed")
        self.assertFalse(self.s["cmd"])

    def test_matching_ack_or_progress_suppresses_recovery_after_restart(self):
        for evidence in ("ack", "start", "boot"):
            with self.subTest(evidence=evidence):
                ident = self.old_stranded_job()
                now = self.clock.return_value
                ota.reconcile(self.s, now, self.release)
                if evidence == "ack":
                    store.snapshot(acknowledged=True, ack=ident)
                elif evidence == "start":
                    self.assertTrue(ota.event(self.s, {"type":"ota_start","cmd_id":ident,"fw":"tfx1-0.4.1"}, now))
                else:
                    self.assertTrue(ota.reconcile(self.s, now, self.release, "tfx1-0.4.2", True))
                    self.s["device"]["fw"] = "tfx1-0.4.2"
                store.bump()
                self.restart()
                self.assertFalse(ota.recover_old_delivery(self.s, now, self.release, self.origin, "tfx1-0.4.1", True))
                self.assertFalse(store.snapshot(acknowledged=True)["cmd"])
                self.assertTrue(self.view()["delivery_confirmed"])
                self.s["device"]["fw"] = "tfx1-0.4.1"
                self.clock.return_value = self.now

    def test_041_startup_and_stale_revisions_get_full_config_without_consuming_offer(self):
        ident = self.start()
        texts = {"states": {"idle": "Ready"}}
        for revision in ("-1", "invalid", str(self.s["rev"]-1)):
            snap = store.snapshot(revision, texts, acknowledged=True, reported_firmware="tfx1-0.4.1")
            self.assertTrue(snap["changed"])
            self.assertEqual(snap["i18n"], texts)
            self.assertEqual(snap["cmd"], [])
            self.assertEqual(self.s["_firmware_update"]["offers"], 0)
        snap = store.snapshot(str(self.s["rev"]), texts, acknowledged=True, reported_firmware="tfx1-0.4.1")
        self.assertEqual(snap["cmd_id"], ident)
        self.assertNotIn("i18n", snap)
        self.assertIn("pages", snap)
        self.assertEqual(self.s["_firmware_update"]["offers"], 1)

    def test_enrolled_device_ota_reuses_only_an_applied_dictionary(self):
        self.s["device"]["fw"] = "tfx1-0.4.3"
        self.release = dict(self.release, version="tfx1-0.4.4")
        ident = self.start()
        snap = store.snapshot(str(self.s["rev"]), {"labels": {"x": "example"}},
                              acknowledged=True, reported_firmware="tfx1-0.4.3")
        self.assertNotIn("i18n", snap)
        self.assertEqual(snap["cmd_id"], ident)
        for field in ("settings", "local_reminders", "alert", "pages", "face"):
            self.assertIn(field, snap)

    def test_enrolled_source_can_retry_when_it_continues_polling_past_final_offer(self):
        self.s["device"]["fw"] = "tfx1-0.4.3"
        self.release = dict(self.release, version="tfx1-0.4.4")
        self.start()
        store.snapshot(acknowledged=True, reported_firmware="tfx1-0.4.3")
        attempt = self.s["_firmware_update"]
        attempt["offer_limit"] = 1
        rev = str(self.s["rev"])
        def observe(seconds):
            return ota.observe_legacy_sync(self.s, self.now+seconds, "tfx1-0.4.3", True, rev)
        self.assertFalse(observe(119))
        self.assertTrue(observe(120))
        self.assertFalse(observe(125))
        self.assertTrue(observe(151))
        self.assertEqual(attempt["status"], "failed")
        self.assertTrue(attempt["unconfirmed"])

    def test_only_spaced_applied_revision_polls_prove_unconfirmed_delivery(self):
        ident = self.start()
        store.snapshot(acknowledged=True)
        attempt = self.s["_firmware_update"]
        attempt["offer_limit"] = 1
        rev = str(self.s["rev"])
        def poll(t, revision=rev, fw="tfx1-0.4.1"):
            return ota.observe_legacy_sync(self.s, self.now+t, fw, True, revision)
        self.assertFalse(poll(119))
        self.assertFalse(poll(120, None))
        self.assertFalse(poll(120, rev, "tfx1-0.4.2"))
        self.assertTrue(poll(120))
        self.assertFalse(poll(130))
        self.assertTrue(poll(133, "-1"))
        self.assertTrue(poll(140))
        self.assertTrue(poll(300))  # An intervening offline interval restarts the evidence window.
        self.assertFalse(poll(329))
        self.assertEqual(attempt["status"], "installing")
        self.assertTrue(poll(330))
        self.assertEqual(attempt["status"], "failed")
        self.assertFalse(self.s["cmd"])
        self.s["device"]["last_seen"] = self.clock.return_value = self.now+330
        self.assertTrue(self.view()["can_update"])
        store.bump()
        self.restart()
        self.assertTrue(ota.event(self.s, {"type": "ota_ok", "fw": "tfx1-0.4.2", "cmd_id": ident}, self.now+331))
        self.assertEqual(self.view()["status"], "succeeded")

    def test_late_ack_cancels_unconfirmed_retry_without_sending_another_command(self):
        ident = self.start()
        store.snapshot(acknowledged=True)
        attempt = self.s["_firmware_update"]
        attempt["offer_limit"] = 1
        for seconds in (120, 150):
            self.assertTrue(ota.observe_legacy_sync(self.s, self.now+seconds, "tfx1-0.4.1", True, self.s["rev"]))
        self.assertTrue(ota.acknowledge(self.s, ident, self.now+151))
        self.assertEqual(attempt["status"], "installing")
        self.assertTrue(self.view()["delivery_confirmed"])
        self.assertFalse(ota.observe_legacy_sync(self.s, self.now+200, "tfx1-0.4.1", True, self.s["rev"]))
        self.assertFalse(self.s["cmd"])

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

    def boot_attempt(self, target="tfx1-0.4.6"):
        self.s["device"]["fw"] = "tfx1-0.4.5"
        self.release = dict(self.release, version=target)
        ident = self.start()
        store.snapshot(acknowledged=True, reported_firmware="tfx1-0.4.5")
        return {"type": "ota_ok", "cmd_id": ident, "target_version": target, "fw": target,
                "partition": "app1", "boot_validated": True, "code": 0}

    def test_target_needs_its_own_validated_boot_receipt(self):
        receipt = self.boot_attempt()
        target = receipt["target_version"]
        progress = {**receipt, "type": "ota_start", "fw": "tfx1-0.4.5", "partition": "app0"}
        self.assertTrue(ota.event(self.s, progress, self.now))
        self.s["device"]["fw"] = target
        self.assertTrue(ota.reconcile(self.s, self.now+1, self.release, target, True))
        self.assertTrue(ota.acknowledge(self.s, receipt["cmd_id"], self.now+1))
        store.save()
        self.restart()
        self.assertEqual(self.view()["status"], "installing")
        self.assertIn("自检", self.view()["message"])
        self.assertFalse(self.s["cmd"])
        for key in ("cmd_id", "target_version", "partition", "boot_validated", "fw"):
            with self.subTest(missing=key):
                incomplete = dict(receipt)
                del incomplete[key]
                self.assertFalse(ota.event(self.s, incomplete, self.now+2))
        for wrong in ({"cmd_id": "other-job"}, {"target_version": "tfx1-0.4.7"}, {"fw": "v0.4.6"},
                      {"boot_validated": False}, {"boot_validated": 1}, {"boot_validated": "true"},
                      {"partition": "factory"}, {"partition": "app0"}, {"code": 9}):
            with self.subTest(wrong=wrong):
                self.assertFalse(ota.event(self.s, {**receipt, **wrong}, self.now+2))
        self.assertTrue(ota.event(self.s, receipt, self.now+3))
        self.assertFalse(ota.event(self.s, receipt, self.now+4))
        self.assertEqual(self.s["_firmware_update"]["validated_partition"], "app1")
        self.assertEqual(self.view()["status"], "succeeded")

    def test_timeout_can_receive_late_confirmed_boot_but_not_a_heartbeat(self):
        receipt = self.boot_attempt("tfx1-1.0.0")
        target = receipt["fw"]
        self.s["device"]["fw"] = target
        self.assertTrue(ota.reconcile(self.s, self.now+ota.INSTALL_SECONDS, self.release, target, True))
        self.assertEqual(self.view()["status"], "failed")
        self.assertFalse(ota.reconcile(self.s, self.now+ota.INSTALL_SECONDS+1, self.release, target, True))
        self.assertFalse(ota.event(self.s, {**receipt, "boot_validated": False}, self.now+ota.INSTALL_SECONDS+2))
        self.assertTrue(ota.event(self.s, receipt, self.now+ota.INSTALL_SECONDS+3))
        self.assertEqual(self.view()["status"], "succeeded")

    def test_old_partition_rollback_preserves_terminal_failure(self):
        receipt = self.boot_attempt()
        target = receipt["fw"]
        self.s["device"]["fw"] = target
        ota.reconcile(self.s, self.now+1, self.release, target, True)
        ota.reconcile(self.s, self.now+ota.INSTALL_SECONDS, self.release)
        failed = {**receipt, "type": "ota_fail_9", "code": 9, "fw": "tfx1-0.4.5", "partition": "app0"}
        del failed["boot_validated"]
        self.assertFalse(ota.event(self.s, {**failed, "cmd_id": "previous-job"}, self.now+ota.INSTALL_SECONDS+1))
        self.assertTrue(ota.event(self.s, failed, self.now+ota.INSTALL_SECONDS+1))
        self.assertEqual(self.view()["current"], "tfx1-0.4.5")
        self.assertEqual(self.view()["error_code"], 9)
        self.assertFalse(ota.reconcile(self.s, self.now+ota.INSTALL_SECONDS+2, self.release, target, True))
        self.assertFalse(ota.event(self.s, receipt, self.now+ota.INSTALL_SECONDS+2))
        self.assertEqual(self.view()["status"], "failed")

    def test_old_server_success_without_health_evidence_is_repaired(self):
        receipt = self.boot_attempt()
        self.s["device"]["fw"] = receipt["fw"]
        self.s["_firmware_update"].update(status="succeeded", progress=100)
        self.assertEqual(self.view()["status"], "installing")
        self.assertTrue(ota.reconcile(self.s, self.now+1, self.release))
        self.assertFalse(ota.reconcile(self.s, self.now+2, self.release, receipt["fw"], True))
        self.assertTrue(ota.event(self.s, receipt, self.now+3))
        self.assertEqual(self.view()["status"], "succeeded")

    def test_late_rollback_after_success_requires_the_source_slot(self):
        receipt = self.boot_attempt()
        self.assertTrue(ota.event(self.s, receipt, self.now+1))
        failure = {**receipt, "type": "ota_fail_9", "code": 9, "fw": "tfx1-0.4.5"}
        self.assertFalse(ota.event(self.s, failure, self.now+2))
        self.assertTrue(ota.event(self.s, {**failure, "partition": "app0"}, self.now+3))
        self.assertFalse(ota.event(self.s, receipt, self.now+4))
        self.assertEqual(self.view()["status"], "failed")

    def test_last_legacy_target_still_accepts_version_heartbeat(self):
        self.s["device"]["fw"] = "tfx1-0.4.4"
        self.release = dict(self.release, version="tfx1-0.4.5")
        self.start()
        store.snapshot(acknowledged=True, reported_firmware="tfx1-0.4.4")
        self.s["device"]["fw"] = self.release["version"]
        self.assertTrue(ota.reconcile(self.s, self.now+1, self.release, self.release["version"], True))
        self.assertEqual(self.view()["status"], "succeeded")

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
