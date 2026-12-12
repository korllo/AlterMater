"""Executable transaction proposal for synthetic fixtures only. No server imports."""
import hashlib
import hmac


def create_schema(cursor):
    cursor.execute("CREATE TABLE owners (id integer PRIMARY KEY, active boolean NOT NULL DEFAULT true)")
    cursor.execute("""CREATE TABLE devices (
        id integer PRIMARY KEY, owner_id integer REFERENCES owners(id),
        generation bigint NOT NULL DEFAULT 1, digest text, rev bigint NOT NULL DEFAULT 0)""")
    cursor.execute("""CREATE TABLE commands (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, device_id integer REFERENCES devices(id),
        body text NOT NULL, offered boolean NOT NULL DEFAULT false)""")
    # Keep the outcome after dequeue, without storing another copy of the body.
    cursor.execute("""CREATE TABLE enqueue_results (
        device_id integer REFERENCES devices(id), generation bigint NOT NULL, request_id uuid NOT NULL,
        body_digest text NOT NULL, command_id bigint NOT NULL,
        PRIMARY KEY (device_id, generation, request_id))""")


def reset(cursor):
    cursor.execute("TRUNCATE enqueue_results, commands, devices, owners")
    cursor.execute("INSERT INTO owners (id) VALUES (1), (2)")


def digest(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def lock_owner(cursor, owner):
    cursor.execute("SELECT active FROM owners WHERE id=%s FOR SHARE", (owner,))
    row = cursor.fetchone()
    if not row or not row[0]:
        raise PermissionError


def enroll(cursor, owner, device, secret):
    lock_owner(cursor, owner)
    cursor.execute("""INSERT INTO devices (id, owner_id, digest) VALUES (%s,%s,%s)
        ON CONFLICT (id) DO UPDATE SET owner_id=excluded.owner_id, digest=excluded.digest,
        generation=devices.generation+1, rev=devices.rev+1
        WHERE devices.owner_id IS NULL RETURNING id""", (device, owner, digest(secret)))
    return cursor.fetchone() is not None


def revision(cursor, scope):
    """Always lock owner first, then recheck the binding under the device lock."""
    owner, device, generation, secret = scope
    lock_owner(cursor, owner)
    cursor.execute("""SELECT rev, digest FROM devices
        WHERE id=%s AND owner_id=%s AND generation=%s FOR UPDATE""", (device, owner, generation))
    row = cursor.fetchone()
    if not row or not hmac.compare_digest(row[1], digest(secret)):
        raise PermissionError
    return row[0]


def changed(cursor, device):
    cursor.execute("UPDATE devices SET rev=rev+1 WHERE id=%s", (device,))
    cursor.execute("NOTIFY device_change")


def revoke(cursor, scope):
    revision(cursor, scope)
    device = scope[1]
    cursor.execute("DELETE FROM commands WHERE device_id=%s", (device,))
    cursor.execute("DELETE FROM enqueue_results WHERE device_id=%s", (device,))
    cursor.execute("UPDATE devices SET owner_id=NULL, digest=NULL WHERE id=%s", (device,))
    changed(cursor, device)


def rotate(cursor, scope, secret):
    revision(cursor, scope)
    cursor.execute("UPDATE devices SET digest=%s WHERE id=%s", (digest(secret), scope[1]))
    changed(cursor, scope[1])


def queue(cursor, scope, body):
    revision(cursor, scope)
    return _insert_command(cursor, scope[1], body)


def queue_once(cursor, scope, request_id, body):
    """Resolve an uncertain write on a fresh connection with the original ID."""
    revision(cursor, scope)
    key = (scope[1], scope[2], request_id)
    cursor.execute("""SELECT body_digest, command_id FROM enqueue_results
        WHERE device_id=%s AND generation=%s AND request_id=%s""", key)
    prior = cursor.fetchone()
    fingerprint = digest(body)
    if prior:
        if not hmac.compare_digest(prior[0], fingerprint):
            raise ValueError("request ID already used for another command")
        return prior[1]
    command_id = _insert_command(cursor, scope[1], body)
    cursor.execute("""INSERT INTO enqueue_results
        (device_id, generation, request_id, body_digest, command_id) VALUES (%s,%s,%s,%s,%s)""",
                   (*key, fingerprint, command_id))
    return command_id


def _insert_command(cursor, device, body):
    cursor.execute("INSERT INTO commands (device_id,body) VALUES (%s,%s) RETURNING id",
                   (device, body))
    command_id = cursor.fetchone()[0]
    changed(cursor, device)
    return command_id


def pending(cursor, device):
    cursor.execute("SELECT count(*) FROM commands WHERE device_id=%s", (device,))
    return cursor.fetchone()[0]


def head(cursor, device):
    cursor.execute("SELECT id, body, offered FROM commands WHERE device_id=%s ORDER BY id LIMIT 1",
                   (device,))
    return cursor.fetchone()


def take(cursor, scope):
    """Legacy dequeue has no receipt."""
    revision(cursor, scope)
    item = head(cursor, scope[1])
    if item:
        cursor.execute("DELETE FROM commands WHERE id=%s", (item[0],))
        changed(cursor, scope[1])
        return item[1]


def offer(cursor, scope, ack=None):
    """Retry the current offer until a matching ACK. No execution claim."""
    revision(cursor, scope)
    device = scope[1]
    item = head(cursor, device)
    if item and item[2] and item[0] == ack:
        cursor.execute("DELETE FROM commands WHERE id=%s", (ack,))
        changed(cursor, device)
        item = head(cursor, device)
    if item:
        if not item[2]:
            cursor.execute("UPDATE commands SET offered=true WHERE id=%s", (item[0],))
        return item[0], item[1]
