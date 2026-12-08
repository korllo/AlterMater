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
    if not isinstance(body, dict):
        return {"ok": False, "error": "需要 JSON 对象"}, 400
    aid = acct["id"] if acct else _acc(body=body)
    if not aid:
        return {"ok": False, "error": "missing account"}, 400

    if p == "/api/v1/portal/devices/placement":
        return D.save_device_placement(body, aid)

    if p == "/api/v1/portal/profile":
        if any(k in body and not isinstance(body[k], str) for k in ("email", "name", "company")):
            return {"ok": False, "error": "无效的资料字段"}, 400
        if "email" in body:
            account = acct or D.one("SELECT email FROM accounts WHERE id=?", (aid,))
            if not account or body["email"].strip().lower() != account["email"].lower():
                return {"ok": False, "error": "登录邮箱不能通过资料表修改"}, 400
        return {"ok": True, "me": D.portal_update(aid, body, acct.get("sid") if acct else None)}, 200

    if p == "/api/v1/portal/feedback":
        if any(k in body and not isinstance(body[k], str) for k in ("title", "body", "kind")):
            return {"ok": False, "error": "无效的反馈内容"}, 400
        title = (body.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "title required"}, 400
        device_id = body.get("device_id")
        if isinstance(device_id, str) and len(device_id) <= 10 and device_id.isascii() and device_id.isdigit():
            device_id = int(device_id)
        if device_id is not None and (type(device_id) is not int or not 0 < device_id < 2**31):
            return {"ok": False, "error": "请选择已绑定的设备"}, 400
        f = D.portal_feedback_create(aid, body.get("kind"), title,
                                     (body.get("body") or "").strip(), device_id)
        if not f:
            return {"ok": False, "error": "请选择已绑定的设备"}, 400
        return {"ok": True, "feedback": f}, 200

    if p == "/api/v1/portal/sessions/revoke":
        sid = body.get("session_id")
        if not str(sid or "").isdigit():
            return {"ok": False, "error": "missing session_id"}, 400
        if not D.portal_session_revoke(int(sid), aid):
            return {"ok": False, "error": "找不到该会话"}, 404
        return {"ok": True, "me": D.portal_me(aid, acct.get("sid") if acct else None)}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404
