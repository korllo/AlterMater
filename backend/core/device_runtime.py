"""Offline candidate for device-scoped runtime; not wired to HTTP or app_db.

Account IDs must come from a trusted, authenticated control-plane context.
Provisioning must follow verified device ownership, never a MAC-only request.
"""
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class AccessDenied(PermissionError):
    """Unknown device, wrong owner, or invalid/revoked device credential."""


class DeviceRuntime:
    STATE_FIELDS = frozenset({"locale", "time_format", "face", "location", "agent",
                              "pages", "settings", "weather", "todos", "timers",
                              "alarm", "alert", "chime", "market_range"})
    MARKET_FIELDS = frozenset({"range", "updated", "symbols"})

    def __init__(self, path):
        # Explicit, separate local database; no production schema migration.
        self.path = str(Path(path).resolve())
        with self._tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS device_runtime (
                device_id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL,
                token_digest TEXT, rev INTEGER NOT NULL DEFAULT 1,
                market_rev INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL DEFAULT '{}', market TEXT NOT NULL DEFAULT '{}',
                commands TEXT NOT NULL DEFAULT '[]', telemetry TEXT NOT NULL DEFAULT '{}'
            )""")

    @contextmanager
    def _tx(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _id(value):
        if type(value) is not int or not 0 < value <= 2**63 - 1:
            raise AccessDenied("invalid identity")
        return value

    @staticmethod
    def _digest(token):
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _json(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)

    @classmethod
    def _row(cls, db, device_id):
        row = db.execute("SELECT * FROM device_runtime WHERE device_id=?",
                         (cls._id(device_id),)).fetchone()
        if row is None:
            raise AccessDenied("device access denied")
        return row

    @classmethod
    def _owner(cls, db, owner_id, device_id):
        row = cls._row(db, device_id)
        if row["owner_id"] != cls._id(owner_id):
            raise AccessDenied("device access denied")
        return row

    @classmethod
    def _device(cls, db, device_id, token):
        row = cls._row(db, device_id)
        if (not isinstance(token, str) or not token.isascii() or len(token) != 43
                or not row["token_digest"] or not hmac.compare_digest(
                    row["token_digest"], cls._digest(token))):
            raise AccessDenied("device access denied")
        return row

    def provision(self, owner_id, device_id):
        """Trusted enrollment only; never replace a previously bound device."""
        owner_id, device_id = self._id(owner_id), self._id(device_id)
        token = secrets.token_urlsafe(32)
        with self._tx() as db:
            if db.execute("SELECT 1 FROM device_runtime WHERE device_id=?",
                          (device_id,)).fetchone():
                raise AccessDenied("device already enrolled")
            db.execute("INSERT INTO device_runtime(device_id,owner_id,token_digest) VALUES(?,?,?)",
                       (device_id, owner_id, self._digest(token)))
        return token

    def rotate(self, owner_id, device_id):
        token = secrets.token_urlsafe(32)
        with self._tx() as db:
            self._owner(db, owner_id, device_id)
            db.execute("UPDATE device_runtime SET token_digest=? WHERE device_id=?",
                       (self._digest(token), device_id))
        return token

    def revoke(self, owner_id, device_id):
        with self._tx() as db:
            self._owner(db, owner_id, device_id)
            db.execute("UPDATE device_runtime SET token_digest=NULL, commands='[]', rev=rev+1 WHERE device_id=?",
                       (device_id,))

    def _update(self, owner_id, device_id, patch, *, market=False):
        allowed = self.MARKET_FIELDS if market else self.STATE_FIELDS
        if not isinstance(patch, dict) or not set(patch) <= allowed:
            raise ValueError("unsupported runtime fields")
        field, revision = ("market", "market_rev") if market else ("state", "rev")
        with self._tx() as db:
            row = self._owner(db, owner_id, device_id)
            value = json.loads(row[field])
            value.update(patch)  # explicit top-level replacement
            encoded = self._json(value)
            if encoded != self._json(json.loads(row[field])):
                db.execute(f"UPDATE device_runtime SET {field}=?, {revision}={revision}+1 WHERE device_id=?",
                           (encoded, device_id))
                return row[revision] + 1
            return row[revision]

    def update_state(self, owner_id, device_id, patch):
        return self._update(owner_id, device_id, patch)

    def update_market(self, owner_id, device_id, patch):
        return self._update(owner_id, device_id, patch, market=True)

    def read_owner(self, owner_id, device_id):
        with self._tx() as db:
            row = self._owner(db, owner_id, device_id)
            return {"rev": row["rev"], "market_rev": row["market_rev"],
                    **{key: json.loads(row[key]) for key in
                       ("state", "market", "commands", "telemetry")}}

    def enqueue(self, owner_id, device_id, command):
        if not isinstance(command, str) or not 0 < len(command) <= 1024:
            raise ValueError("invalid command")
        with self._tx() as db:
            row = self._owner(db, owner_id, device_id)
            if not row["token_digest"]:
                raise AccessDenied("device access denied")
            pending = json.loads(row["commands"])
            if len(pending) >= 64:
                raise ValueError("command queue full")
            pending.append(command)
            db.execute("UPDATE device_runtime SET commands=?, rev=rev+1 WHERE device_id=?",
                       (self._json(pending), device_id))

    def sync(self, device_id, token, rev=None):
        with self._tx() as db:
            row = self._device(db, device_id, token)
            pending = json.loads(row["commands"])
            changed = str(rev) != str(row["rev"]) or bool(pending)
            result = {"rev": row["rev"], "changed": changed, "server_time": int(time.time())}
            if changed:
                result.update(json.loads(row["state"]))
                result.update(market_rev=row["market_rev"], cmd=pending)
            if pending:
                # Legacy at-most-once dequeue, not proof of delivery/execution.
                db.execute("UPDATE device_runtime SET commands='[]' WHERE device_id=?", (device_id,))
            return result

    def market(self, device_id, token, rev=None):
        with self._tx() as db:
            row = self._device(db, device_id, token)
            changed = str(rev) != str(row["market_rev"])
            result = {"rev": row["market_rev"], "changed": changed}
            if changed:
                result.update(json.loads(row["market"]))
            return result

    def heartbeat(self, device_id, token, rssi):
        if type(rssi) is not int or not -127 <= rssi <= 0:
            raise ValueError("invalid RSSI")
        with self._tx() as db:
            self._device(db, device_id, token)
            db.execute("UPDATE device_runtime SET telemetry=? WHERE device_id=?",
                       (self._json({"rssi": rssi, "last_seen": int(time.time())}), device_id))

    def page_event(self, device_id, token, page):
        if not isinstance(page, str) or not 0 < len(page) <= 64:
            raise ValueError("invalid page")
        with self._tx() as db:
            row = self._device(db, device_id, token)
            state = json.loads(row["state"])
            pages = state.get("pages", {}).copy()
            if pages.get("current") != page:
                pages["current"] = page
                state["pages"] = pages
                db.execute("UPDATE device_runtime SET state=?, rev=rev+1 WHERE device_id=?",
                           (self._json(state), device_id))
