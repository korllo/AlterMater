"""Authorize a Windows relay in the browser and project its status onto nearby displays."""
import hashlib
import hmac
import re
import secrets
import time

import app_db
import ratelimit
from . import agent_hooks, store

PAIR_TTL = 300
VISIBLE_TTL = 50
MAX_DEVICES = 32
_requests = {}
_presence = {}
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
MAC = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")


def fail(message, code):
    return {"ok": False, "error": message}, code


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def credential(header):
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", header or "")
    return digest(match[1]) if match else ""


def prune():
    expired = [key for key, item in _requests.items() if item["expires"] <= time.monotonic()]
    for key in expired:
        del _requests[key]


def start(header, body, peer):
    proof = credential(header)
    if not proof or body:
        return fail("Invalid pairing request.", 400)
    if not ratelimit.hit("desktop-pair:" + peer, 16, 60, 20)[0]:
        return fail("Too many pairing requests. Try again shortly.", 429)
    with store.LOCK:
        prune()
        if len(_requests) >= 512:
            return fail("Pairing is busy. Try again shortly.", 503)
        request = secrets.token_urlsafe(32)
        _requests[request] = {"proof": proof, "account": None, "claimed": False,
                              "expires": time.monotonic() + PAIR_TTL}
        return {"ok": True, "request": request, "expires_in": PAIR_TTL}, 201


def exchange(header, body, peer):
    proof = credential(header)
    request = body.get("request")
    if not proof or not isinstance(request, str) or not TOKEN.fullmatch(request):
        return fail("Invalid pairing request.", 400)
    if not ratelimit.hit("desktop-exchange:" + peer, 180, 60, 10)[0]:
        return fail("Pairing is busy. Try again shortly.", 429)
    with store.LOCK:
        prune()
        pending = _requests.get(request)
        if pending is None or not hmac.compare_digest(pending["proof"], proof):
            return fail("The pairing request expired.", 404)
        account = pending["account"]
        if account is None:
            return {"ok": True, "paired": False}, 200
        current = app_db.one("SELECT digest FROM agent_desktop_relays WHERE account_id=?", (account,))
        if pending["claimed"]:
            if not current or not hmac.compare_digest(current["digest"], proof):
                return fail("A newer desktop relay replaced this pairing.", 403)
            return {"ok": True, "paired": True}, 200
        if not app_db.one("SELECT id FROM accounts WHERE id=? AND status<>'suspended'", (account,)):
            return fail("This account cannot pair a relay.", 403)
        # Only this request's proof can become the account credential.
        if app_db.one("SELECT account_id FROM agent_desktop_relays WHERE digest=? AND account_id<>?", (proof, account)):
            return fail("Start a fresh pairing from the desktop relay.", 409)
        app_db.ex("INSERT INTO agent_desktop_relays(account_id,digest) VALUES(?,?) "
                  "ON CONFLICT(account_id) DO UPDATE SET digest=excluded.digest", (account, proof))
        pending["claimed"] = True
        _presence.pop(account, None)
        agent_hooks.publish_desktop(account, (), "idle")
        return {"ok": True, "paired": True}, 200


def report(header, body):
    proof = credential(header)
    if not proof:
        return fail("The desktop relay is disconnected.", 401)
    status, nearby = body.get("state"), body.get("nearby")
    recent_events = body.get("has_recent_events")
    if (not isinstance(status, str) or status not in agent_hooks.STATES
            or (recent_events is not None and type(recent_events) is not bool)
            or not isinstance(nearby, list) or len(nearby) > MAX_DEVICES
            or any(not isinstance(mac, str) or not MAC.fullmatch(mac) for mac in nearby)):
        return fail("Invalid desktop status.", 400)
    with store.LOCK:
        row = app_db.one("SELECT r.account_id FROM agent_desktop_relays r JOIN accounts a ON r.account_id=a.id "
                         "WHERE r.digest=? AND a.status<>'suspended'", (proof,))
        if not row:
            return fail("The desktop relay is disconnected.", 401)
        account = row["account_id"]
        if not ratelimit.hit("desktop-report:" + str(account), 90, 60, 10)[0]:
            return fail("Status updates are arriving too quickly.", 429)
        owned = {row["mac"] for row in app_db.control_devices(account)}
        visible = set(nearby) & set(store.device_ids())
        agent_hooks.publish_desktop(account, visible & owned, status)
        _presence[account] = (time.monotonic(), visible, status, recent_events)
        return {"ok": True}, 200


def portal(account, request=None, body=None):
    with store.LOCK:
        prune()
        if body == {"action": "disconnect"}:
            app_db.ex("DELETE FROM agent_desktop_relays WHERE account_id=?", (account,))
            for key in [key for key, item in _requests.items() if item["account"] == account]:
                del _requests[key]
            _presence.pop(account, None)
            agent_hooks.publish_desktop(account, (), "idle")
        elif body is not None and (set(body) != {"action", "request"} or body.get("action") != "approve"):
            return fail("Choose an available pairing action.", 400)

        if request:
            pending = _requests.get(request) if isinstance(request, str) and TOKEN.fullmatch(request) else None
            if pending is None or pending["account"] not in (None, account):
                return fail("This pairing request is unavailable or expired.", 404)
            if body is not None:
                for key in [key for key, item in _requests.items()
                            if key != request and item["account"] == account and not item["claimed"]]:
                    del _requests[key]
                pending["account"] = account
            phase = "paired" if pending["claimed"] else "approved" if pending["account"] else "pending"
            return {"ok": True, "request_state": phase}, 200
        if body is not None and body.get("action") == "approve":
            return fail("Open a pairing request from the desktop relay first.", 400)

        linked = app_db.one("SELECT 1 FROM agent_desktop_relays WHERE account_id=?", (account,)) is not None
        # Remove disconnected relays from the in-process presence cache.
        fresh = time.monotonic() - VISIBLE_TTL
        for ident in [key for key, value in _presence.items() if value[0] <= fresh]:
            del _presence[ident]
        presence = _presence.get(account) if linked else None
        visible, status, recent_events = presence[1:] if presence else (set(), "idle", None)
        owned = app_db.control_devices(account)
        if visible:
            marks = ",".join("?" for _ in visible)
            unclaimed = app_db.q("SELECT mac FROM devices WHERE COALESCE(account_id,0)=0 "
                                 f"AND mac IN ({marks}) ORDER BY mac", tuple(visible))
        else:
            unclaimed = []
        displays = [{"name": row["name"], "mac": row["mac"], "nearby": row["mac"] in visible}
                    for row in owned]
        return {"ok": True, "linked": linked, "online": bool(presence), "state": status,
                "has_recent_events": recent_events,
                "displays": displays, "unbound": unclaimed}, 200
