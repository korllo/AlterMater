"""Controlled loss of a COMMIT response on a disposable loopback PostgreSQL cluster."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import socket
from threading import Barrier
import time
import unittest
from uuid import uuid4

import pg8000.dbapi

import contract as tx


def commit_without_reply(client):
    # Handle the expected I/O error in the worker. Saving the exception on
    # the Future would keep its traceback and the socket reader alive.
    try:
        client.commit()
    except pg8000.dbapi.InterfaceError as error:
        if "network error" not in str(error):
            raise
    else:
        raise AssertionError("expected an ambiguous COMMIT result")


def interrupt_commit(connect, operation, *, abort):
    """Block a deferred FK check until the client has lost its connection."""
    with closing(connect()) as gate:
        control = gate.cursor()
        control.execute("CREATE TABLE IF NOT EXISTS commit_gate (id serial PRIMARY KEY)")
        control.execute("""CREATE TABLE IF NOT EXISTS commit_probe (
            gate_id integer REFERENCES commit_gate DEFERRABLE INITIALLY DEFERRED)""")
        control.execute("INSERT INTO commit_gate DEFAULT VALUES RETURNING id")
        key = control.fetchone()[0]
        gate.commit()
        if abort:
            control.execute("DELETE FROM commit_gate WHERE id=%s", (key,))
        else:
            control.execute("SELECT id FROM commit_gate WHERE id=%s FOR UPDATE", (key,))

        endpoint = (connect.keywords["host"], connect.keywords["port"])
        with socket.create_connection(endpoint, timeout=15) as sock, closing(connect(sock=sock)) as client:
            cursor = client.cursor()
            cursor.execute("SELECT pg_backend_pid()")
            pid = cursor.fetchone()[0]
            operation(cursor)
            cursor.execute("INSERT INTO commit_probe VALUES (%s)", (key,))
            # Windows recv can outlive shutdown. Keep the deadline shorter
            # than the server timeout and close before releasing the gate.
            sock.settimeout(1.5)
            with ThreadPoolExecutor(1) as pool:
                result = pool.submit(commit_without_reply, client)
                deadline = time.monotonic() + 5
                while True:
                    control.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (pid,))
                    if control.fetchone()[0]:
                        break
                    if result.done() or time.monotonic() > deadline:
                        raise AssertionError("COMMIT did not reach the deferred check")
                    time.sleep(0.01)
                # Lose the reply but let pg8000 close its write stream cleanly.
                sock.shutdown(socket.SHUT_RD)
                result.result(timeout=5)
        if sock.fileno() != -1:
            raise AssertionError("the interrupted connection still owns its socket")
        # The server can now finish or fail its deferred check. The next
        # request must wait on the device row before consulting the result.
        gate.commit()


class CommitRecoveryTests(unittest.TestCase):
    scope = (1, 101, 1, "first")

    def setUp(self):
        self.call(tx.reset)
        self.call(tx.enroll, 1, 101, "first")

    def call(self, operation, *args):
        with closing(self.connect()) as db:
            cursor = db.cursor()
            value = operation(cursor, *args)
            db.commit()
            return value

    def test_retry_after_commit_response_loss(self):
        self.check_queue_recovery(abort=False)

    def test_retry_after_deferred_rollback(self):
        self.check_queue_recovery(abort=True)

    def check_queue_recovery(self, *, abort):
        scope = self.scope
        request_id = uuid4()
        interrupt_commit(self.connect, lambda c: tx.queue_once(c, scope, request_id, "one"), abort=abort)
        # A new locked read observes the outcome even if the backend is
        # still resolving the interrupted COMMIT.
        self.assertEqual(self.call(tx.revision, scope), 0 if abort else 1)
        recovered = self.call(tx.queue_once, scope, request_id, "one")
        self.assertEqual(self.call(tx.pending, scope[1]), 1)
        self.assertEqual(self.call(tx.offer, scope), (recovered, "one"))
        self.assertEqual(self.call(tx.revision, scope), 1)

    def test_simultaneous_retries_share_one_command(self):
        request_id = uuid4()
        barrier = Barrier(4, timeout=8)

        def retry(_):
            barrier.wait()
            return self.call(tx.queue_once, self.scope, request_id, "one")

        with ThreadPoolExecutor(4) as pool:
            ids = list(pool.map(retry, range(4)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(self.call(tx.pending, self.scope[1]), 1)
        self.assertEqual(self.call(tx.revision, self.scope), 1)

    def test_consumed_command_cannot_be_recreated_by_retry(self):
        request_id = uuid4()
        first = self.call(tx.queue_once, self.scope, request_id, "one")
        self.assertEqual(self.call(tx.take, self.scope), "one")
        self.assertEqual(self.call(tx.queue_once, self.scope, request_id, "one"), first)
        with self.assertRaises(ValueError):
            self.call(tx.queue_once, self.scope, request_id, "two")
        self.assertIsNone(self.call(tx.take, self.scope))

    def test_recovery_rechecks_identity_and_binding_generation(self):
        request_id = uuid4()
        first = self.call(tx.queue_once, self.scope, request_id, "one")
        self.call(tx.rotate, self.scope, "current")
        current = (*self.scope[:3], "current")
        with self.assertRaises(PermissionError):
            self.call(tx.queue_once, self.scope, request_id, "one")
        self.assertEqual(self.call(tx.queue_once, current, request_id, "one"), first)
        self.call(tx.revoke, current)
        self.assertTrue(self.call(tx.enroll, 2, 101, "new"))
        with self.assertRaises(PermissionError):
            self.call(tx.queue_once, current, request_id, "one")
        new = (2, 101, 2, "new")
        self.assertNotEqual(self.call(tx.queue_once, new, request_id, "two"), first)
        self.assertEqual(self.call(tx.take, new), "two")

    def test_ack_retry_after_commit_response_loss(self):
        self.check_ack_recovery(abort=False)

    def test_ack_retry_after_deferred_rollback(self):
        self.check_ack_recovery(abort=True)

    def check_ack_recovery(self, *, abort):
        scope = self.scope
        first = self.call(tx.queue, scope, "first")
        second = self.call(tx.queue, scope, "second")
        self.assertEqual(self.call(tx.offer, scope), (first, "first"))
        interrupt_commit(self.connect, lambda c: tx.offer(c, scope, first), abort=abort)
        self.assertEqual(self.call(tx.revision, scope), 2 if abort else 3)
        self.assertEqual(self.call(tx.offer, scope, first), (second, "second"))
        self.assertEqual(self.call(tx.revision, scope), 3)
        self.assertEqual(self.call(tx.pending, scope[1]), 1)
