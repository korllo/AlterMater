"""Verify database TLS on a temporary loopback server, never an external DSN."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
import socket
import ssl
import unittest

import pg8000.dbapi
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from cluster import cluster


def configure_tls(data):
    """Create a short-lived fixture CA and a server certificate for 127.0.0.1."""
    now = datetime.now(timezone.utc)
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Local test CA")])
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def certificate(subject, public_key):
        return (x509.CertificateBuilder()
                .subject_name(subject).issuer_name(issuer).public_key(public_key)
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(hours=1)))

    ca = (certificate(issuer, ca_key.public_key())
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .sign(ca_key, hashes.SHA256()))
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Database fixture")])
    leaf = (certificate(subject, key.public_key())
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),
                           critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    root = data / "root.crt"
    root.write_bytes(ca.public_bytes(pem))
    (data / "server.crt").write_bytes(leaf.public_bytes(pem))
    private = data / "server.key"
    private.touch(mode=0o600, exist_ok=False)
    private.write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    with (data / "postgresql.conf").open("a", encoding="ascii") as conf:
        conf.write("\nssl = on\nssl_min_protocol_version = 'TLSv1.2'\n")
    rules = data / "pg_hba.conf"
    rules.write_bytes(b"hostnossl all all 127.0.0.1/32 reject\n" + rules.read_bytes())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cafile=str(root))
    return context


class TransportTests(unittest.TestCase):
    def test_server_identity_and_encrypted_session(self):
        context = connect.keywords["ssl_context"]
        self.assertIsInstance(context, ssl.SSLContext)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        with closing(connect()) as db:
            cursor = db.cursor()
            cursor.execute("SELECT ssl, version FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
            enabled, version = cursor.fetchone()
            self.assertTrue(enabled)
            self.assertIn(version, ("TLSv1.2", "TLSv1.3"))

    def test_untrusted_issuer(self):
        untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with self.assertRaises(ssl.SSLCertVerificationError):
            with closing(connect(ssl_context=untrusted)):
                self.fail("untrusted server accepted")

    def test_wrong_hostname(self):
        # Connect only to the fixture. The invalid name is used for TLS identity.
        endpoint = (connect.keywords["host"], connect.keywords["port"])
        with socket.create_connection(endpoint, timeout=10) as sock:
            with self.assertRaises(ssl.SSLCertVerificationError) as error:
                with closing(connect(host="different.invalid", sock=sock)):
                    self.fail("hostname mismatch accepted")
            self.assertEqual(error.exception.verify_code, 62)

    def test_plaintext_rejected_by_fixture(self):
        with self.assertRaises(pg8000.dbapi.DatabaseError) as error:
            with closing(connect(ssl_context=False)):
                self.fail("plaintext session accepted")
        self.assertEqual(error.exception.args[0]["C"], "28000")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", required=True)
    args = parser.parse_args()
    with cluster(args.bin_dir, tls_setup=configure_tls) as (connect, _):
        print(ssl.OPENSSL_VERSION, "pg8000", pg8000.__version__, flush=True)
        unittest.main(argv=["transport"], verbosity=2)
