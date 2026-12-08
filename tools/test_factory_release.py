"""Factory commissioning, authenticated device selection and backup round trip."""
import contextlib
from email.message import Message
import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "deploy")]
import altermater_backup
import provision_device
import server
from core import device_access, store

MAC = "02:00:00:00:0A:01"


class FactoryReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.registry = self.root / "device-keys"

    def test_legacy_is_explicit_and_cannot_replace_a_key(self):
        key = "ba" * 32
        allowed = lambda candidate: device_access.authorized(self.registry, MAC, candidate)
        self.assertFalse(allowed(None))
        device_access.register(self.registry, MAC)
        self.assertTrue(allowed(None))
        self.assertFalse(allowed(key))
        for _ in range(2):
            device_access.register(self.registry, MAC, device_access.digest(key))
        self.assertTrue(allowed(key))
        self.assertFalse(allowed(None))
        with self.assertRaises(ValueError):
            device_access.register(self.registry, MAC)
        with self.assertRaises(ValueError):
            device_access.register(self.registry, MAC, device_access.digest("ce" * 32))
        self.assertTrue(allowed(key))

    def test_device_selection_checks_credentials_before_creating_state(self):
        handler = object.__new__(server.Handler)
        handler._client_ip = Mock(return_value="127.0.0.1")
        handler._json = Mock()
        key = "af" * 32
        device_access.register(self.registry, MAC, device_access.digest(key))
        with patch.object(store, "STATE_FILE", str(self.root / "state.json")), \
                patch.object(server.app_db, "DEMO", False), patch.object(store, "select_device") as select:
            for values in ([], ["invalid"], [key, key]):
                handler.headers = Message()
                for value in values:
                    handler.headers["X-TFX-Device-Key"] = value
                self.assertFalse(handler._select_hardware(MAC))
                self.assertEqual(handler._json.call_args.args[1], 401)
                select.assert_not_called()
            handler.headers = Message()
            handler.headers["X-TFX-Device-Key"] = key
            self.assertTrue(handler._select_hardware(MAC))
            select.assert_called_once_with(MAC)

    def test_usb_enrollment_verifies_board_before_creating_or_transmitting_key(self):
        port = Mock()
        file = self.root / "commission.json"
        with patch.object(provision_device, "exchange", return_value="PROVISION:ID=02:00:00:00:00:FE") as io_call:
            with self.assertRaises(ValueError):
                provision_device.enroll(port, MAC, file)
            self.assertFalse(file.exists())
            self.assertEqual(io_call.call_count, 1)
        replies = [TimeoutError(), "PROVISION:ID=" + MAC, "PROVISION:OK"]
        with patch.object(provision_device, "exchange", side_effect=replies):
            digest = provision_device.enroll(port, MAC, file)
        with patch.object(provision_device, "exchange", side_effect=["PROVISION:ID=" + MAC, "PROVISION:OK"]):
            self.assertEqual(provision_device.enroll(port, MAC, file), digest)

    def test_external_device_registry_survives_backup_restore(self):
        app, data, runtime = (self.root / name for name in ("app", "data", "runtime"))
        for path in (app, data, runtime):
            path.mkdir()
        (app / "server.py").touch()
        with contextlib.closing(sqlite3.connect(data / "app.db")) as db:
            db.execute("CREATE TABLE inventory (id INTEGER PRIMARY KEY)")
        dest = self.root / "archives"
        device_access.register(runtime / "device-keys", MAC, device_access.digest("af" * 32))
        with patch.dict(os.environ, ALTERMATER_DB="sqlite", ALTERMATER_DATA=str(data),
                        ALTERMATER_STATE_DIR=str(runtime)), contextlib.redirect_stdout(io.StringIO()):
            altermater_backup.backup(SimpleNamespace(service_pid=None, app=app, destination=dest))
            restored = self.root / "restored"
            altermater_backup.restore(SimpleNamespace(app=restored, archive=next(dest.glob("*.tgz")),
                                                      pg_database=None))
        self.assertTrue(device_access.authorized(restored / "device-keys", MAC, "af" * 32))
