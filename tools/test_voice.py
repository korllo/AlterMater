"""Run with python tools/test_voice.py. The native test also verifies the host's English voice."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import ctypes
import hashlib
import os
import subprocess
import tarfile
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import store, voice


ITEM = {"event": "Wind Advisory", "area": "Example County; Sample County",
        "ends": "2026-12-07T12:20:00-06:00"}


class VoiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        state = patch.object(store, "STATE_FILE", str(self.folder / "state.json"))
        state.start()
        self.addCleanup(state.stop)

    def test_template(self):
        text = voice._announcement(ITEM, True)
        self.assertEqual(text, "Alert preview. Wind Advisory. Affected area, Example County, "
                               "Sample County. In effect until December 7, 6:20 PM UTC.")
        self.assertNotIn("Alert preview", voice._announcement(ITEM, False))
        with self.assertRaises(ValueError):
            voice.prepare_alert({"event": ""})

    def test_concurrent_cache_and_chunk_contract(self):
        pcm = bytes(range(256)) * 200
        with patch.object(voice, "_synthesize", return_value=pcm) as synth:
            with ThreadPoolExecutor(max_workers=5) as pool:
                hashes = list(pool.map(voice.prepare_alert, [ITEM] * 8))
        self.assertEqual(hashes, [hashlib.sha256(pcm).hexdigest()] * 8)
        synth.assert_called_once()
        digest = hashes[0]
        with patch.object(voice, "_synthesize", side_effect=AssertionError("cache miss")):
            self.assertEqual(voice.prepare_alert(dict(ITEM, id="updated-id")), digest)
        self.assertEqual(b"".join(voice.read_chunk(digest, i)[0]
                                  for i in range(0, len(pcm), voice.CHUNK)), pcm)
        self.assertEqual(voice.read_chunk(digest, 1), (pcm[1:voice.CHUNK+1], len(pcm)))
        for bad in (-1, True, len(pcm), 3.14, voice.MAX_BYTES+1):
            with self.assertRaises(ValueError):
                voice.read_chunk(digest, bad)
        with self.assertRaises(ValueError):
            voice.read_chunk("../bad", 0)
        with self.assertRaises(FileNotFoundError):
            voice.read_chunk("0" * 64, 0)

    def test_bounded_cache_preserves_unexpired_commands(self):
        with patch.object(voice, "MAX_CLIPS", 1), patch.object(
                voice, "_synthesize", side_effect=lambda s, **_: s.encode()), patch.object(voice.time, "time") as now:
            now.return_value = 1000
            old = voice.prepare_alert(ITEM)
            now.return_value += 30
            self.assertEqual(voice.prepare_alert(ITEM), old)
            now.return_value = 1000 + voice.KEEP_SECONDS
            with self.assertRaises(RuntimeError):
                voice.prepare_alert(ITEM, preview=True)
            self.assertTrue(voice.read_chunk(old, 0)[0])
            now.return_value += 31
            new = voice.prepare_alert(ITEM, preview=True)
            self.assertNotEqual(old, new)
            with self.assertRaises(FileNotFoundError):
                voice.read_chunk(old, 0)
        with closing(sqlite3.connect(voice._cache_path())) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM clips").fetchone()[0], 1)

    def test_hot_backup_restores_pending_speech_and_older_archives(self):
        # The runtime path can differ from the installed code and account database.
        app = self.folder / "app"
        data = app / "data"
        data.mkdir(parents=True)
        (app / "server.py").write_text("# synthetic fixture")
        with closing(sqlite3.connect(data / "app.db")) as accounts:
            accounts.execute("CREATE TABLE fixture(id INTEGER)")
        runtime = self.folder / "runtime"
        runtime.mkdir()
        tool = Path(__file__).resolve().parents[1] / "deploy" / "altermater_backup.py"
        env = {**os.environ, "ALTERMATER_DB": "sqlite", "ALTERMATER_DATA": str(data),
               "ALTERMATER_STATE_DIR": str(runtime)}
        def run(*args):
            return subprocess.check_output([sys.executable, str(tool), *map(str, args)],
                                           env=env, text=True).strip()

        def backup():
            return run("backup", "--app", app, "--destination", self.folder / "archives")

        older = backup()
        run("restore", older, "--app", self.folder / "older")
        self.assertFalse((self.folder / "older" / "voice-cache").exists())

        digest_by_dir = {}
        with patch.object(voice, "_synthesize", side_effect=lambda text, **_: text.encode()):
            for mode in (".", "demo-state"):
                with patch.object(store, "STATE_FILE", str(runtime / mode / "state.json")):
                    digest_by_dir[mode] = voice.prepare_alert(ITEM, preview=(mode == "demo-state"))
            with patch.object(store, "STATE_FILE", str(runtime / "state.json")):
                # Hold the WAL open across backup; this phrase only exists in that WAL.
                with closing(sqlite3.connect(voice._cache_path())) as live:
                    self.assertEqual(live.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                    live.execute("PRAGMA wal_autocheckpoint=0")
                    live.execute("BEGIN")
                    live.execute("SELECT count(*) FROM clips").fetchone()
                    digest_by_dir["."] = voice.prepare_alert(dict(ITEM, area="WAL County"))
                    self.assertGreater(Path(str(voice._cache_path()) + "-wal").stat().st_size, 0)
                    archive = backup()
        with tarfile.open(archive) as tar:
            self.assertFalse(any(name.endswith(("-wal", "-shm", "-journal")) for name in tar.getnames()))
        recovered = self.folder / "recovered"
        run("restore", archive, "--app", recovered)
        for mode, digest in digest_by_dir.items():
            with patch.object(store, "STATE_FILE", str(recovered / mode / "state.json")):
                data, total = voice.read_chunk(digest, 0)
                self.assertEqual(len(data), total)
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)

    def test_restarted_process_uses_disk_cache(self):
        with patch.object(voice, "_synthesize", return_value=b"cached"):
            digest = voice.prepare_alert(ITEM)
        script = """import json, sys
sys.path.insert(0, sys.argv[1])
from core import store, voice
store.STATE_FILE = sys.argv[2]
def forbid(text):
    raise AssertionError('cache miss in restarted process')
voice._synthesize = forbid
print(voice.prepare_alert(json.loads(sys.argv[3])))
"""
        import json
        backend = Path(__file__).resolve().parents[1] / "backend"
        output = subprocess.check_output([sys.executable, "-c", script, str(backend),
                                          store.STATE_FILE, json.dumps(ITEM)], text=True)
        self.assertEqual(output.strip(), digest)

    def test_wideband_digest_and_g711(self):
        linear = [-32768, -16384, -1000, -1, 0, 1, 1000, 16384, 32767]
        self.assertEqual(list(map(voice._ulaw, linear)), [0, 15, 78, 126, 255, 255, 206, 143, 128])
        narrow = b"\x80" * 400000
        wide = b"\xff" * 800000
        with patch.object(voice, "_synthesize", side_effect=lambda text, wideband: wide if wideband else narrow):
            old = voice.prepare_alert(ITEM)
            new = voice.prepare_alert(ITEM, wideband=True)
            self.assertNotEqual(old, new)
            self.assertEqual(new, hashlib.sha256(wide).hexdigest())
            self.assertEqual(voice.read_chunk(new, 799999), (b"\xff", 800000))
            with self.assertRaises(ValueError):
                voice.read_chunk(old, 799999)
        self.assertIn("Travis County, Texas", voice._announcement(dict(ITEM, area="Travis County, TX"), False))

    @unittest.skipUnless(os.environ.get("ALTERMATER_PIPER_DIR"), "neural voice not configured")
    def test_piper_wideband_native(self):
        text = voice._announcement(ITEM, True)
        digest = voice.prepare_alert(ITEM, True, wideband=True)
        first, total = voice.read_chunk(digest, 0)
        self.assertTrue(16000 < total <= voice.MAX_WIDE_BYTES)
        pcm = b"".join(voice.read_chunk(digest, pos)[0] for pos in range(0, total, voice.CHUNK))
        self.assertEqual(voice._synthesize(text, wideband=True), pcm)
        self.assertEqual(hashlib.sha256(pcm).hexdigest(), digest)
        self.assertGreater(len(set(first)), 120)
        print(f"Piper wideband: {total} bytes, {total/16000:.2f} s, sha256={digest}")

    def test_host_native_worker(self):
        try:
            ctypes.CDLL("libespeak-ng.so.1")
        except OSError:
            self.skipTest("eSpeak NG shared library absent")
        digest = voice.prepare_alert(ITEM, preview=True)
        chunks, offset = [], 0
        while True:
            data, total = voice.read_chunk(digest, offset)
            chunks.append(data)
            offset += len(data)
            if offset == total:
                break
        pcm = b"".join(chunks)
        self.assertLessEqual(len(pcm), voice.MAX_BYTES)
        self.assertGreater(len(pcm), voice.RATE)
        self.assertEqual(hashlib.sha256(pcm).hexdigest(), digest)
        self.assertLess(min(pcm), 112)
        self.assertGreater(max(pcm), 144)
        self.assertEqual(voice._synthesize(voice._announcement(ITEM, True)), pcm)
        print(f"native preview: {len(pcm)} bytes, {len(pcm)/voice.RATE:.2f} s, sha256={digest}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
