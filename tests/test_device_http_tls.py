"""Host TLS handshake tests, not ESP32/OTA certificate verification evidence.

openssl generates an ephemeral local CA and leaf certificates in a temporary
directory. No private key, certificate, token, or fixture database is committed.
"""
import concurrent.futures
import datetime
import http.client
import json
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core.device_runtime import DeviceRuntime
from device_http_candidate import make_server


@unittest.skipUnless(shutil.which("openssl"), "openssl executable required for ephemeral certificates")
class DeviceHTTPSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.certs = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.certs.cleanup)
        cls.directory = Path(cls.certs.name)

        def openssl(*args):
            subprocess.run(["openssl", *args], cwd=cls.directory, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)

        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "7",
                "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=Local test CA",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", "leaf.key",
                "-out", "leaf.csr", "-subj", "/CN=localhost")
        (cls.directory / "index.txt").write_text("")
        (cls.directory / "serial").write_text("1000\n")
        (cls.directory / "issued").mkdir()
        now = datetime.datetime.now(datetime.timezone.utc)
        for name, start_days, end_days, san in (
                ("valid", -1, 1, "DNS:localhost,IP:127.0.0.1"),
                ("wrong_host", -1, 1, "DNS:wrong.example.invalid"),
                ("expired", -3, -2, "DNS:localhost,IP:127.0.0.1"),
                ("future", 2, 3, "DNS:localhost,IP:127.0.0.1")):
            config = f"""[ca]
default_ca = local
[local]
database = index.txt
new_certs_dir = issued
serial = serial
certificate = ca.pem
private_key = ca.key
default_md = sha256
policy = policy
unique_subject = no
[policy]
commonName = supplied
[leaf]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = {san}
"""
            (cls.directory / "ca.cnf").write_text(config)
            start = (now + datetime.timedelta(days=start_days)).strftime("%Y%m%d%H%M%SZ")
            end = (now + datetime.timedelta(days=end_days)).strftime("%Y%m%d%H%M%SZ")
            openssl("ca", "-batch", "-notext", "-config", "ca.cnf", "-extensions", "leaf",
                    "-in", "leaf.csr", "-out", name + ".pem", "-startdate", start, "-enddate", end)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runtime = DeviceRuntime(Path(self.tmp.name) / "runtime.sqlite3")
        self.token = self.runtime.provision(1, 101)
        self.runtime.enqueue(1, 101, "SELFTEST")

    def start(self, certificate="valid"):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.directory / (certificate + ".pem"), self.directory / "leaf.key")
        server = make_server(self.runtime, ssl_context=context, poll_interval=0.01)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(2)
            self.assertFalse(thread.is_alive())

        self.addCleanup(stop)
        return server

    def trusted_context(self):
        context = ssl.create_default_context(cafile=str(self.directory / "ca.pem"))
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        return context

    def request(self, server, *, context=None, authenticate=True, path="/api/v1/device/sync"):
        if context is None:
            context = self.trusted_context()
        connection = http.client.HTTPSConnection(*server.server_address, context=context, timeout=2)
        headers = {"Authorization": "Bearer " + self.token, "X-Device-ID": "101"} if authenticate else {}
        try:
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def assert_pending(self):
        self.assertEqual(self.runtime.read_owner(1, 101)["commands"], ["SELFTEST"])

    def test_verified_https_requires_device_credential_and_dequeues_once(self):
        server = self.start()
        self.assertEqual(self.request(server, authenticate=False),
                         (401, {"ok": False, "error": "device access denied"}))
        self.assert_pending()
        status, payload = self.request(server)
        self.assertEqual(status, 200)
        self.assertEqual(payload["cmd"], ["SELFTEST"])
        self.assertEqual(self.request(server)[1]["cmd"], [])

    def test_untrusted_ca_refused_and_queue_retained(self):
        server = self.start()
        with self.assertRaises(ssl.SSLCertVerificationError) as error:
            self.request(server, context=ssl.create_default_context())
        self.assertIn(error.exception.verify_code, (18, 19, 20, 21))
        self.assert_pending()

    def test_wrong_hostname_refused_and_queue_retained(self):
        server = self.start("wrong_host")
        with self.assertRaises(ssl.SSLCertVerificationError) as error:
            self.request(server)
        self.assertIn(error.exception.verify_code, (62, 64))
        self.assert_pending()

    def test_expired_certificate_refused_and_queue_retained(self):
        server = self.start("expired")
        with self.assertRaises(ssl.SSLCertVerificationError) as error:
            self.request(server)
        self.assertEqual(error.exception.verify_code, 10)  # certificate expired
        self.assert_pending()

    def test_future_certificate_refused_and_queue_retained(self):
        server = self.start("future")
        with self.assertRaises(ssl.SSLCertVerificationError) as error:
            self.request(server)
        self.assertEqual(error.exception.verify_code, 9)  # certificate not yet valid
        self.assert_pending()

    def test_missing_ca_file_fails_closed(self):
        with self.assertRaises(FileNotFoundError):
            ssl.create_default_context(cafile=str(self.directory / "missing.pem"))
        self.assert_pending()

    def test_tls_listener_does_not_accept_plaintext_request(self):
        server = self.start()
        connection = http.client.HTTPConnection(*server.server_address, timeout=2)
        try:
            with self.assertRaises((ConnectionError, http.client.HTTPException)):
                connection.request("GET", "/api/v1/device/sync")
                connection.getresponse()
        finally:
            connection.close()
        self.assert_pending()

    def test_stalled_handshake_does_not_block_another_client(self):
        server = self.start()
        with socket.create_connection(server.server_address, timeout=2) as stalled:
            stalled.sendall(b"\x16")  # An incomplete TLS record in one bounded worker.
            self.assertEqual(self.request(server)[0], 200)

    def test_wait_over_https_reauthenticates_after_revocation(self):
        server = self.start()
        self.request(server)  # Consume initial synthetic command before waiting.
        rev = self.runtime.read_owner(1, 101)["rev"]
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.request, server, path=f"/api/v1/device/wait?rev={rev}&t=1")
            deadline = time.monotonic() + 1
            while server.active_waits != 1 and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertEqual(server.active_waits, 1)
            self.runtime.revoke(1, 101)
            self.assertEqual(future.result(timeout=1),
                             (401, {"ok": False, "error": "device access denied"}))


if __name__ == "__main__":
    unittest.main()
