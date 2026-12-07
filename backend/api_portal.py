# -*- coding: utf-8 -*-
"""买家后台接口（/api/v1/portal/*）

正式环境从会话取 account_id。仅隔离的演示库接受身份选择。
"""

import app_db as D


def _acc(qs=None, body=None):
    if qs is not None:
        v = (qs.get("account") or [""])[0]
    else:
        v = str((body or {}).get("account") or "")
    return int(v) if v.isdigit() else None


def handle_get(path, qs, acct=None):
    p = path.rstrip("/")

    if not acct and not D.DEMO:
        return {"ok": False, "error": "请先登录"}, 401

    if p == "/api/v1/portal/me":
        me = D.portal_me(acct["id"] if acct else _acc(qs), acct.get("sid") if acct else None)
        return (me, 200) if me else ({"ok": False, "error": "not found"}, 404)

    if p == "/api/v1/portal/accounts":
        if not D.DEMO:
            return {"ok": False, "error": "演示接口已关闭"}, 403
        return {"ok": True, "items": D.q("SELECT id,email,name,company FROM accounts ORDER BY id")}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404


def handle_post(path, body, acct=None):
    p = path.rstrip("/")
    if not acct and not D.DEMO:
        return {"ok": False, "error": "请先登录"}, 401
    aid = acct["id"] if acct else _acc(body=body)
    if not aid:
        return {"ok": False, "error": "missing account"}, 400

    if p == "/api/v1/portal/profile":
        return {"ok": True, "me": D.portal_update(aid, body, acct.get("sid") if acct else None)}, 200

    if p == "/api/v1/portal/feedback":
        title = (body.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "title required"}, 400
        device_id = body.get("device_id")
        if device_id and not D.one("SELECT id FROM devices WHERE id=? AND account_id=?", (device_id, aid)):
            return {"ok": False, "error": "请选择已绑定的设备"}, 400
        f = D.portal_feedback_create(aid, body.get("kind"), title,
                                     (body.get("body") or "").strip(), device_id)
        return {"ok": True, "feedback": f}, 200

    if p == "/api/v1/portal/sessions/revoke":
        sid = body.get("session_id")
        if not str(sid or "").isdigit():
            return {"ok": False, "error": "missing session_id"}, 400
        if not D.portal_session_revoke(int(sid), aid):
            return {"ok": False, "error": "找不到该会话"}, 404
        return {"ok": True, "me": D.portal_me(aid, acct.get("sid") if acct else None)}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404
