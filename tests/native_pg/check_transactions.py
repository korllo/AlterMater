"""Run explicitly with Python, pg8000 and a directory of local PostgreSQL binaries."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from queue import Queue
import select
import socket
import ssl
from threading import Barrier
import time
import unittest
from uuid import uuid4

import pg8000.dbapi

from cluster import cluster
from check_recovery import CommitRecoveryTests
import contract as tx


A = (1, 101, 1, "first")
SIBLING = (1, 102, 1, "second")
B = (2, 202, 1, "third")


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.call(tx.reset)
        for owner, device, _, secret in (A, SIBLING, B):
            self.assertTrue(self.call(tx.enroll, owner, device, secret))

    @contextmanager
    def request(self):
        with closing(connect()) as db:
            try:
                yield db.cursor()
                db.commit()
            except Exception:
                db.rollback()
                raise

    def call(self, operation, *args):
        with self.request() as cursor:
            return operation(cursor, *args)

    def race(self, *requests):
        barrier = Barrier(len(requests), timeout=8)

        def worker(args):
            with self.request() as cursor:
                barrier.wait()
                operation, *rest = args
                return operation(cursor, *rest)

        with ThreadPoolExecutor(len(requests)) as pool:
            return list(pool.map(worker, requests))

    def test_single_winner_when_two_owners_enroll_one_device(self):
        wins = self.race((tx.enroll, 1, 303, "one"), (tx.enroll, 2, 303, "two"))
        self.assertCountEqual(wins, [True, False])
        for won, scope in zip(wins, [(1, 303, 1, "one"), (2, 303, 1, "two")]):
            if won:
                self.assertIsNone(self.call(tx.take, scope))
            else:
                with self.assertRaises(PermissionError):
                    self.call(tx.take, scope)

    def test_owner_device_and_credential_are_all_required(self):
        for scope in (A, B, SIBLING):
            self.call(tx.queue, scope, str(scope[1]))
        for bad in [(2, *A[1:]), (1, 102, 1, A[3]), (1, 101, 2, A[3]), (*A[:3], B[3])]:
            with self.assertRaises(PermissionError):
                self.call(tx.take, bad)
        for scope in (A, B, SIBLING):
            self.assertEqual(self.call(tx.take, scope), str(scope[1]))

    def test_concurrent_legacy_dequeue_once(self):
        self.call(tx.queue, A, "only")
        self.assertCountEqual(self.race(*[(tx.take, A)] * 4), ["only", None, None, None])

    def ordered(self, first, second, independent=SIBLING):
        # Confirm a real lock wait on the first backend before committing.
        pid = Queue()

        def contender():
            try:
                with self.request() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    pid.put(cursor.fetchone()[0])
                    return second[0](cursor, *second[1:])
            except PermissionError:
                return "denied"

        with ThreadPoolExecutor(1) as pool:
            with self.request() as cursor:
                value = first[0](cursor, *first[1:])
                other = pool.submit(contender)
                waiting = pid.get(timeout=5)
                deadline = time.monotonic() + 5
                while True:
                    cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (waiting,))
                    if cursor.fetchone()[0]:
                        break
                    if other.done() or time.monotonic() > deadline:
                        self.fail("no database lock contention observed")
                    time.sleep(0.01)
                self.assertIsNone(self.call(tx.take, independent))
            return value, other.result(timeout=5)

    def test_owner_suspension_blocks_both_devices_but_not_another_account(self):
        def suspend(cursor):
            cursor.execute("UPDATE owners SET active=false WHERE id=1")

        self.call(tx.queue, A, "private")
        self.assertEqual(self.ordered((suspend,), (tx.take, A), independent=B), (None, "denied"))
        with self.assertRaises(PermissionError):
            self.call(tx.revision, SIBLING)
        self.assertEqual(self.call(tx.pending, A[1]), 1)

    def test_revoke_first_denies_blocked_dequeue(self):
        self.call(tx.queue, A, "private")
        self.assertEqual(self.ordered((tx.revoke, A), (tx.take, A)), (None, "denied"))
        self.assertEqual(self.call(tx.pending, A[1]), 0)

    def test_dequeue_first_completes_before_revoke(self):
        self.call(tx.queue, A, "first")
        self.assertEqual(self.ordered((tx.take, A), (tx.revoke, A)), ("first", None))
        with self.assertRaises(PermissionError):
            self.call(tx.take, A)

    def test_ack_retries_and_stale_ack_cannot_advance_next_head(self):
        first = self.call(tx.queue, A, "one")
        second = self.call(tx.queue, A, "two")
        # A guessed ID must not acknowledge a command never offered.
        self.assertEqual(self.call(tx.offer, A, first), (first, "one"))
        self.assertEqual(self.call(tx.offer, A, second), (first, "one"))
        self.assertEqual(self.race((tx.offer, A, first), (tx.offer, A, first)),
                         [(second, "two"), (second, "two")])
        self.assertIsNone(self.call(tx.offer, A, second))

    def test_rebind_invalidates_waiter_and_old_receipt(self):
        old = self.call(tx.queue, A, "old")
        self.assertEqual(self.call(tx.offer, A), (old, "old"))
        self.call(tx.revoke, A)
        self.assertTrue(self.call(tx.enroll, 2, A[1], "new"))
        new = (2, A[1], 2, "new")
        current = self.call(tx.queue, new, "new")
        self.assertNotEqual(current, old)
        with self.assertRaises(PermissionError):
            self.call(tx.offer, A, old)
        self.assertEqual(self.call(tx.offer, new, old), (current, "new"))
        self.assertEqual(self.call(tx.offer, new, old), (current, "new"))

    def test_sql_error_rolls_back_dequeue_and_revision(self):
        self.call(tx.queue, A, "retained")
        before = self.call(tx.revision, A)
        with self.assertRaises(pg8000.dbapi.DatabaseError) as err:
            with self.request() as cursor:
                self.assertEqual(tx.take(cursor, A), "retained")
                cursor.execute("SELECT 1 / 0")
        self.assertEqual(err.exception.args[0]["C"], "22012")
        self.assertEqual(self.call(tx.revision, A), before)
        self.assertEqual(self.call(tx.take, A), "retained")

    def test_disconnect_before_commit_rolls_back(self):
        self.call(tx.queue, A, "retry")
        with closing(connect()) as db:
            self.assertEqual(tx.take(db.cursor(), A), "retry")
        self.assertEqual(self.call(tx.take, A), "retry")

    def test_explicit_tls_client_refuses_plain_server(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with self.assertRaisesRegex(pg8000.dbapi.InterfaceError, "Server refuses SSL"):
            with closing(connect(ssl_context=context)):
                self.fail("client fell back to plaintext")

    def test_rolled_back_ack_neither_retires_head_nor_wakes_listener(self):
        first = self.call(tx.queue, A, "old")
        second = self.call(tx.queue, A, "next")
        self.assertEqual(self.call(tx.offer, A), (first, "old"))
        with closing(connect()) as db:
            db.autocommit = True
            cursor = db.cursor()
            cursor.execute("LISTEN device_change")
            with self.assertRaisesRegex(RuntimeError, "abort ack"):
                with self.request() as writer:
                    self.assertEqual(tx.offer(writer, A, first), (second, "next"))
                    raise RuntimeError("abort ack")
            cursor.execute("SELECT 1")
            self.assertFalse(db.notifications)
            self.assertEqual(self.call(tx.offer, A), (first, "old"))

    def test_restore_keeps_offer_id_and_binding_generation(self):
        self.call(tx.revoke, A)
        self.assertTrue(self.call(tx.enroll, 2, A[1], "next"))
        new = (2, A[1], 2, "next")
        request_id = uuid4()
        first = self.call(tx.queue_once, new, request_id, "pending")
        self.assertEqual(self.call(tx.offer, new), (first, "pending"))
        with closing(connect()) as db:
            db.autocommit = True
            db.cursor().execute("CREATE DATABASE restore_fixture TEMPLATE template0")
        restore_backup()
        with closing(connect(database="restore_fixture")) as restored:
            cursor = restored.cursor()
            with self.assertRaises(PermissionError):
                tx.take(cursor, A)
            self.assertEqual(tx.offer(cursor, new), (first, "pending"))
            second = tx.queue(cursor, new, "next")
            self.assertGreater(second, first)
            self.assertEqual(tx.offer(cursor, new, first), (second, "next"))
            self.assertEqual(tx.queue_once(cursor, new, request_id, "pending"), first)
            self.assertEqual(tx.pending(cursor, new[1]), 1)
            restored.commit()
        self.assertEqual(self.call(tx.offer, new), (first, "pending"))

    def test_listen_registration_gap_and_reconnect_recheck(self):
        before = self.call(tx.revision, A)
        with closing(connect()) as db:
            db.cursor().execute("LISTEN device_change")
            self.call(tx.queue, A, "gap")
            db.commit()
            self.assertFalse(db.notifications)
            self.assertGreater(self.call(tx.revision, A), before)
        self.call(tx.queue, A, "offline")
        with closing(connect()) as db:
            db.cursor().execute("LISTEN device_change")
            db.commit()
            self.assertFalse(db.notifications)
            self.assertEqual(self.call(tx.take, A), "gap")
            self.assertEqual(self.call(tx.take, A), "offline")

    def test_rotation_after_listen_denies_old_request_on_wake_and_timeout(self):
        self.call(tx.queue, A, "preserved")
        endpoint = (connect.keywords["host"], connect.keywords["port"])
        with socket.create_connection(endpoint, timeout=15) as sock, closing(connect(sock=sock)) as db:
            db.autocommit = True
            cursor = db.cursor()
            cursor.execute("LISTEN device_change")
            self.call(tx.revision, A)
            with self.request() as writer:
                tx.rotate(writer, A, "replacement")
                writer.execute("NOTIFY device_change")
                cursor.execute("SELECT 1")
                self.assertFalse(db.notifications)
            self.assertTrue(select.select([sock], [], [], 3)[0])
            cursor.execute("SELECT 1")
            self.assertEqual([item[1:] for item in db.notifications], [("device_change", "")])
            db.notifications.clear()
            with self.assertRaises(PermissionError):
                self.call(tx.take, A)
            # No additional notification. The timeout path must also recheck.
            self.assertFalse(select.select([sock], [], [], 0.05)[0])
            self.assertFalse(db.notifications)
            with self.assertRaises(PermissionError):
                self.call(tx.take, A)
            self.assertEqual(self.call(tx.take, (*A[:3], "replacement")), "preserved")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", required=True)
    args = parser.parse_args()
    with cluster(args.bin_dir) as (connect, restore_backup):
        CommitRecoveryTests.connect = staticmethod(connect)
        with closing(connect()) as db:
            cursor = db.cursor()
            cursor.execute("SHOW server_version")
            print("PostgreSQL", cursor.fetchone()[0], "pg8000", pg8000.__version__, flush=True)
            tx.create_schema(cursor)
            db.commit()
        unittest.main(argv=["native"], verbosity=2)
