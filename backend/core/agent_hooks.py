"""Pair a desktop status relay to one buyer-owned display."""
import hashlib
import hmac
import re
import secrets
import time

import app_db
import ratelimit
from . import store

STATES = {"working": "thinking", "waiting": "confirm", "done": "done", "idle": "idle"}
LEASE = 50
_leases = {}


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _publish(state, status, *, replace_legacy=False):
    agent = state["agent"]
    if status == "idle" and agent.get("slot") != "Hook" and not replace_legacy:
        return
    projected = {"state": STATES[status], "title": "" if status == "idle" else "Local Agent",
                 "detail": "", "slot": "" if status == "idle" else "Hook", "elapsed_sec": 0}
    if agent != projected:
        state["agent"] = projected
        store.bump("agent:hook")


def expire():
    state = store.current()
    mac = state["device"]["mac"]
    deadline, account = _leases.get(mac, (0, None))
    if deadline <= time.monotonic() or (account is not None and not app_db.control_devices(account, mac)):
        _leases.pop(mac, None)
        _publish(state, "idle")


def publish_desktop(account, devices, status):
    """Called with the store lock. Drop the signal when a display leaves the LAN."""
    stale = [mac for mac, (_, owner) in _leases.items() if owner == account and mac not in devices]
    for mac in stale:
        store.select_device(mac)
        _leases.pop(mac, None)
        _publish(store.current(), "idle")
    for mac in devices:
        store.select_device(mac)
        _leases[mac] = (time.monotonic() + LEASE, account)
        _publish(store.current(), status, replace_legacy=True)


def link(account, mac, body=None):
    if not mac or not app_db.control_devices(account, mac):
        return {"ok": False, "error": "Select a display linked to your account."}, 403
    with store.LOCK:
        store.select_device(mac)
        state = store.current()
        if body is None:
            return {"ok": True, "linked": state.get("_agent_link", {}).get("account") == account}, 200
        if body not in ({"action": "create"}, {"action": "revoke"}):
            return {"ok": False, "error": "Choose whether to pair or disconnect the relay."}, 400
        token = secrets.token_urlsafe(32) if body["action"] == "create" else ""
        if token:
            state["_agent_link"] = {"account": account, "digest": _digest(token)}
        else:
            state.pop("_agent_link", None)
        _leases.pop(state["device"]["mac"], None)
        if state["agent"].get("slot") == "Hook":
            _publish(state, "idle")
        else:
            store.save()
        return {"ok": True, "linked": bool(token), **({"token": token} if token else {})}, 200


def report(header, body):
    unauthorized = {"ok": False, "error": "The relay is not paired to this device."}
    if not isinstance(header, str) or not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", header):
        return unauthorized, 401
    if not isinstance(body, dict) or set(body) != {"mac", "state"} or not isinstance(body["state"], str) or body["state"] not in STATES:
        return {"ok": False, "error": "Invalid status event."}, 400
    try:
        mac = store.normalize_mac(body["mac"])
    except ValueError:
        return unauthorized, 401
    with store.LOCK:
        if mac not in store.device_ids():
            return unauthorized, 401
        state = store.for_device(mac)
        link = state.get("_agent_link", {})
        if not hmac.compare_digest(link.get("digest", ""), _digest(header[7:])):
            return unauthorized, 401
        if len(app_db.control_devices(link["account"], mac)) != 1:
            return unauthorized, 401
        ok, wait = ratelimit.hit("agent-relay:" + mac, 75, 60, 15)
        if not ok:
            return {"ok": False, "error": "Status updates are arriving too quickly.", "retry_after": wait}, 429
        store.select_device(mac)
        _leases[mac] = (time.monotonic() + LEASE, None)
        _publish(state, body["state"])
        return {"ok": True}, 200
