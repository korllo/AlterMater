# -*- coding: utf-8 -*-
"""买家后台接口（/api/v1/portal/*）

正式环境从会话取 account_id。仅隔离的演示库接受身份选择。
"""

import app_db as D
from core import agent_hooks, desktop_relay, store


def _acc(qs=None, body=None):
    if qs is not None:
        v = (qs.get("account") or [""])[0]
    else:
        v = str((body or {}).get("account") or "")
    return int(v) if v.isdigit() else None


def handle_get(path, qs, acct=None):
    p = path.rstrip("/")

    if not acct and not D.DEMO:
        return {"ok": False, "error": "Please sign in."}, 401

    if p == "/api/v1/portal/me":
        me = D.portal_me(acct["id"] if acct else _acc(qs), acct.get("sid") if acct else None)
        return (me, 200) if me else ({"ok": False, "error": "not found"}, 404)

    if p == "/api/v1/portal/agent-link" and acct:
        return agent_hooks.link(acct["id"], (qs.get("mac") or [""])[0])
    if p == "/api/v1/portal/desktop-agent" and acct:
        return desktop_relay.portal(acct["id"], (qs.get("request") or [""])[0])

    if p == "/api/v1/portal/accounts":
        if not D.DEMO:
            return {"ok": False, "error": "The demo endpoint is disabled."}, 403
        return {"ok": True, "items": D.q("SELECT id,email,name,company FROM accounts ORDER BY id")}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404


def handle_post(path, body, acct=None, qs=None):
    p = path.rstrip("/")
    if not acct and not D.DEMO:
        return {"ok": False, "error": "Please sign in."}, 401
    if not isinstance(body, dict):
        return {"ok": False, "error": "Send a JSON object."}, 400
    aid = acct["id"] if acct else _acc(body=body)
    if not aid:
        return {"ok": False, "error": "missing account"}, 400

    if p == "/api/v1/portal/devices/placement":
        return D.save_device_placement(body, aid)
    if p == "/api/v1/portal/devices/name" and acct:
        with store.LOCK:
            result, code = D.save_device_name(body, aid)
            if code == 200:
                store.select_device(result["mac"])
                store.set_device_name(result["name"])
            return result, code
    if p == "/api/v1/portal/agent-link" and acct:
        return agent_hooks.link(aid, ((qs or {}).get("mac") or [""])[0], body)
    if p == "/api/v1/portal/desktop-agent" and acct:
        return desktop_relay.portal(aid, body.get("request"), body)

    if p == "/api/v1/portal/profile":
        if any(k in body and not isinstance(body[k], str) for k in ("email", "name", "company")):
            return {"ok": False, "error": "One or more profile fields are invalid."}, 400
        if "email" in body:
            account = acct or D.one("SELECT email FROM accounts WHERE id=?", (aid,))
            if not account or body["email"].strip().lower() != account["email"].lower():
                return {"ok": False, "error": "Your sign-in email cannot be changed here."}, 400
        return {"ok": True, "me": D.portal_update(aid, body, acct.get("sid") if acct else None)}, 200

    if p == "/api/v1/portal/feedback":
        if any(k in body and not isinstance(body[k], str) for k in ("title", "body", "kind")):
            return {"ok": False, "error": "Check the feedback fields and try again."}, 400
        title = (body.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "title required"}, 400
        device_id = body.get("device_id")
        if isinstance(device_id, str) and len(device_id) <= 10 and device_id.isascii() and device_id.isdigit():
            device_id = int(device_id)
        if device_id is not None and (type(device_id) is not int or not 0 < device_id < 2**31):
            return {"ok": False, "error": "Select a device linked to your account."}, 400
        f = D.portal_feedback_create(aid, body.get("kind"), title,
                                     (body.get("body") or "").strip(), device_id)
        if not f:
            return {"ok": False, "error": "Select a device linked to your account."}, 400
        return {"ok": True, "feedback": f}, 200

    if p == "/api/v1/portal/sessions/revoke":
        sid = body.get("session_id")
        if not str(sid or "").isdigit():
            return {"ok": False, "error": "missing session_id"}, 400
        if not D.portal_session_revoke(int(sid), aid):
            return {"ok": False, "error": "Session not found."}, 404
        return {"ok": True, "me": D.portal_me(aid, acct.get("sid") if acct else None)}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404
