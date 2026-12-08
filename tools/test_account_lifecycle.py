"""Account lifecycle invariants exercised with synthetic records in private SQLite databases."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


class AccountLifecycleTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(folder)
        self.enterContext(patch.dict(os.environ, ALTERMATER_DB="sqlite", ALTERMATER_DATA=folder,
                                    ALTERMATER_STATE_DIR=str(root / "runtime")))
        import app_db, api_auth, api_portal, api_mch, verify, auth
        self.db, self.api, self.portal, self.mch = app_db, api_auth, api_portal, api_mch
        self.verify, self.auth = verify, auth
        self.enterContext(patch.multiple(app_db, DATA_DIR=folder, DB_APP=str(root / "fixture.db"),
                                        DB_PATH=str(root / "fixture.db"), DB_DEMO=str(root / "demo.db"),
                                        BACKEND="sqlite", IS_PG=False, DEMO=False, _LOCAL=None))
        self.addCleanup(app_db.set_demo, False)

    def concurrently(self, left, right):
        barrier = threading.Barrier(2)
        def call(fn):
            barrier.wait(3)
            return fn()
        with ThreadPoolExecutor(max_workers=2) as worker:
            return list(worker.map(call, (left, right)))

    def test_first_owner_is_local_and_atomic(self):
        def setup(suffix, local):
            body = {"email": suffix + "@example.invalid", "password": "fixture-pass-001"}
            return self.api.handle_post("/api/v1/auth/setup-admin", body, {}, bootstrap_local=local)[1]
        self.assertEqual(setup("remote", False), 403)
        self.db.create_account("support@example.invalid", "", "售后", role="support")
        self.assertFalse(self.db.has_admin())
        self.assertEqual(sorted(self.concurrently(lambda: setup("first", True), lambda: setup("second", True))), [200, 400])
        self.assertEqual(self.db.one("SELECT count(*) n FROM accounts WHERE role='owner'")["n"], 1)

    def test_validation_and_code_consumption_are_serialized(self):
        email = "code@example.invalid"
        code = self.verify.issue(email, "register")
        with self.assertRaises(ValueError):
            self.verify.issue(email, "register")
        def submit():
            return self.verify.check(email, "register", code)[0]
        self.assertEqual(sorted(self.concurrently(submit, submit)), [False, True])
        self.assertFalse(self.verify.check(email, "register", code)[0])
        self.db.set_demo(True)
        self.assertFalse(self.verify.check(email, "register", code)[0])
        self.assertEqual(len(self.verify.issue(email, "reset")), 6)
        self.db.set_demo(False)
        self.assertEqual(self.db.one("SELECT count(*) n FROM email_codes WHERE purpose='reset'")["n"], 0)

    def test_smtp_failure_allows_fresh_request_without_claiming_delivery(self):
        email = "delivery@example.invalid"
        send = lambda: self.api.handle_post("/api/v1/auth/send-code", {"email": email}, {}, client_ip="fixture")
        with patch.object(self.api.mailer, "configured", return_value=True):
            with patch.object(self.api.mailer, "send", side_effect=OSError("fixture unavailable")):
                self.assertEqual(send()[1], 503)
            self.assertEqual(self.db.one("SELECT count(*) n FROM email_codes")["n"], 0)
            with patch.object(self.api.mailer, "send") as smtp:
                self.assertEqual(send()[1], 200)
                smtp.assert_called_once()
                self.assertEqual(send()[1], 429)

    def test_repeat_registration_and_binding_choose_exactly_one_owner(self):
        def register():
            try:
                return self.db.create_account("Buyer@EXAMPLE.invalid", "", "Buyer")["id"]
            except ValueError:
                return None
        ids = self.concurrently(register, register)
        buyer, = [a for a in ids if a is not None]
        other = self.db.create_account("other@example.invalid", "", "Other")["id"]
        mac = "02:00:00:00:09:01"
        self.assertEqual(len(set(self.concurrently(lambda: self.db.touch_device(mac, "fixture"),
                                                   lambda: self.db.touch_device(mac, "fixture")))), 1)
        code = self.db.ensure_bind_code(mac)["code"]
        claims = self.concurrently(lambda: self.db.bind_by_code(code, buyer), lambda: self.db.bind_by_code(code, other))
        self.assertEqual(sum(dev is not None for dev, err in claims), 1)
        self.assertEqual(self.db.one("SELECT count(*) n FROM audit WHERE action='device.bind'")["n"], 1)
        self.assertTrue(self.db.ensure_bind_code(mac)["bound"])

    def test_password_change_session_revocation_and_old_login_check(self):
        account = self.db.create_account("login@example.invalid", self.auth.hash_password("fixture-pass-001"), "Buyer")
        first, second = self.auth.new_token(), self.auth.new_token()
        self.db.create_session(account["id"], first, expected_hash=account["password_hash"])
        self.db.create_session(account["id"], second, expected_hash=account["password_hash"])
        headers = {"Cookie": self.auth.COOKIE + "=" + first}
        changed = self.api.handle_post("/api/v1/auth/password", {"current": "fixture-pass-001", "password": "fixture-pass-002"}, headers)
        self.assertEqual(changed[1], 200)
        self.assertIsNone(self.db.account_by_token(second))
        self.assertIsNotNone(self.db.account_by_token(first))
        self.assertIsNone(self.db.create_session(account["id"], self.auth.new_token(), expected_hash=account["password_hash"]))
        self.db.update_account(account["id"], {"status": "suspended"})
        self.db.update_account(account["id"], {"status": "active"})
        self.assertIsNone(self.db.account_by_token(first))
        self.assertIn("; Secure", self.auth.set_cookie_header("fixture", secure=True))

    def test_session_digest_migration_is_atomic_and_existing_cookies_work(self):
        import sqlite3
        account = self.db.create_account("migrate@example.invalid", "", "Migrate")
        tokens = [self.auth.new_token() for _ in range(2)]
        for token in tokens:
            self.db.ex("INSERT INTO sessions(account_id,started_at,last_active,current,token) VALUES(?,?,?,1,?)",
                       (account["id"], self.db.now(), self.db.now(), token))
        self.db.ex("CREATE TRIGGER test_stop BEFORE UPDATE OF token ON sessions WHEN NEW.id=2 "
                   "BEGIN SELECT RAISE(ABORT,'simulated migration interruption'); END")
        self.db.set_demo(False)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.db()
        from contextlib import closing
        with closing(sqlite3.connect(self.db.DB_PATH)) as conn:
            self.assertEqual([r[0] for r in conn.execute("SELECT token FROM sessions ORDER BY id")], tokens)
            conn.execute("DROP TRIGGER test_stop")
            conn.commit()
        for token in tokens:
            self.assertEqual(self.db.account_by_token(token)["id"], account["id"])
        stored = self.db.one("SELECT token FROM sessions ORDER BY id")["token"]
        self.assertTrue(stored.startswith("sha256:"))
        self.assertIsNone(self.db.account_by_token(stored))
        self.db.set_demo(False)
        self.assertEqual(self.db.account_by_token(tokens[0])["id"], account["id"])
        self.db.revoke_token(tokens[0])
        self.assertIsNone(self.db.account_by_token(tokens[0]))

    def test_profile_keeps_login_identity_and_feedback_is_scoped(self):
        buyer = self.db.create_account("profile@example.invalid", "", "Buyer")
        other = self.db.create_account("desk@example.invalid", "", "Other")
        mac = "02:00:00:00:09:02"
        self.db.touch_device(mac, "fixture")
        device, _ = self.db.bind_by_code(self.db.ensure_bind_code(mac)["code"], buyer["id"])
        profile = "/api/v1/portal/profile"
        self.assertEqual(self.portal.handle_post(profile, {"email": buyer["email"].upper(), "company": "A"}, buyer)[1], 200)
        self.assertEqual(self.portal.handle_post(profile, {"email": other["email"]}, buyer)[1], 400)
        self.assertEqual(self.db.by_email(buyer["email"])["id"], buyer["id"])
        body = {"title": "Fixture", "device_id": str(device["id"])}
        self.assertEqual(self.portal.handle_post("/api/v1/portal/feedback", body, other)[1], 400)
        ticket, status = self.portal.handle_post("/api/v1/portal/feedback", body, buyer)
        self.assertEqual(status, 200)
        self.assertEqual(self.db.portal_me(other["id"])["feedback"], [])
        self.assertEqual(self.mch.handle_post("/api/v1/mch/feedback/update", {"id": ticket["feedback"]["id"], "reply": "Received"})[1], 200)
        self.assertEqual(self.mch.handle_post("/api/v1/mch/feedback/update", {"id": 9999, "reply": "Received"})[1], 404)
        self.assertEqual(self.db.one("SELECT count(*) n FROM audit WHERE action='feedback.update'")["n"], 1)


if __name__ == "__main__":
    unittest.main()
